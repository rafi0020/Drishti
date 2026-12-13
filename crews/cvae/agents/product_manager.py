"""
agents/product_manager.py — the only user-facing agent.

Owns the PRD and success metrics. Behaviour:

  1. On first contact (pm_intake): send the raw problem statement to the LLM.
     The LLM drafts the PRD, states its assumptions, and asks the minimal set
     of questions it genuinely cannot answer alone.

  2. On each subsequent gate (pm_gate): feed the user's reply, the running PRD
     state, and any specialist escalations back to the LLM. The LLM decides
     whether it has enough information to proceed or must ask again. It never
     asks a question it already knows the answer to.

  3. Confidence gating: proceed to the next specialist only when the LLM
     reports confidence >= PRD_CONFIDENCE_FLOOR. Otherwise loop back to human.
"""

from __future__ import annotations

import json
import textwrap

import config
import router
from agents.base import decision
from state import PRD, ProjectState

AGENT = "product_manager"


# ------------------------------------------------------------------ INTAKE -- #

def pm_intake(state: ProjectState) -> dict:
    problem = state["prd"]["problem_statement"]
    sys_prompt = textwrap.dedent("""\
        You are a senior Product Manager specialising in computer-vision deployment.
        A user has just given you a problem statement. Your job:

        1. Draft a full PRD in JSON with these keys:
           - success_metrics: {mAP50, latency_ms, fps, false_alarm_rate, ...}
           - constraints: {deploy_target, camera_count, hardware, data_residency, ...}
           - assumptions: list of {field, value, rationale}  — things you assumed because
             the user didn't specify them. Be honest about what you inferred.
           - open_questions: list of strings — ONLY questions you cannot answer from
             the problem statement that materially change the system design. Sharp,
             specific, professional. Maximum 4. Zero is fine if you have enough.
           - confidence: a float 0.0–1.0 representing how confident you are the PRD
             is complete enough to hand to an architect today.

        2. Rules:
           - Never ask about something you can infer from context.
           - Always state your assumption rather than asking when both paths lead to
             the same design (e.g. "I'm assuming on-prem due to camera data sensitivity").
           - The success_metrics must be concrete numbers, not ranges or TBD.

        Respond with ONLY the JSON object. No prose before or after.
    """)
    user_msg = (
        f"Problem statement: {problem}\n\n"
        f"Reference defaults (override if the problem implies something better):\n"
        f"  mAP50: {config.DEFAULT_SUCCESS_METRICS['mAP50']}\n"
        f"  latency_ms: {config.DEFAULT_SUCCESS_METRICS['latency_ms']}\n"
        f"  fps: {config.DEFAULT_SUCCESS_METRICS['fps']}\n"
        f"  false_alarm_rate: {config.DEFAULT_SUCCESS_METRICS['false_alarm_rate']}\n"
        f"  deploy_target: {config.DEFAULT_DEPLOY_TARGET}"
    )
    raw = router.complete(
        "reasoning",
        [{"role": "system", "content": sys_prompt},
         {"role": "user", "content": user_msg}],
        response_is_json=True,
    )
    d = _parse_or_default(raw, problem)
    prd = PRD(
        problem_statement=problem,
        success_metrics=d["success_metrics"],
        constraints=d["constraints"],
        assumptions=[{**a, "confirmed": False} for a in d.get("assumptions", [])],
        open_questions=d.get("open_questions", [])[: config.MAX_QUESTIONS_PER_GATE],
        confidence=_parse_confidence(d.get("confidence", 0.4)),
    )
    questions = _render_questions(prd)
    return {
        "prd": prd,
        "decisions_log": [decision(AGENT, "intake", "Drafted PRD",
                                   f"confidence={prd['confidence']:.2f}")],
        "pending_user_questions": questions,
    }


# ------------------------------------------------------------------- GATE --- #

def pm_gate(state: ProjectState) -> dict:
    prd = dict(state["prd"])
    phase = state["phase"]
    reply = (state.get("user_input") or "").strip()
    escalations = state.get("escalations", [])
    log = []

    # Bundle any specialist escalations into context for the LLM.
    escalation_text = ""
    if escalations:
        lines = [f"- [{e['from_agent']}] {e['question']}"
                 + (f" (affects: {e['affects_metric']})" if e.get("affects_metric") else "")
                 for e in escalations]
        escalation_text = "Specialist escalations to resolve:\n" + "\n".join(lines)

    # If the user replied with substantive content, re-reason the PRD with LLM.
    if reply and reply.lower() not in {"approve", "ok", "yes", ""}:
        prd, follow_ups, new_confidence = _reason_over_reply(prd, reply, escalation_text)
        log.append(decision(AGENT, phase, "Re-evaluated PRD against user reply",
                            f"new confidence={new_confidence:.2f}"))
    else:
        # approve / empty / first pass through gate with escalations only
        if reply.lower() in {"approve", "ok", "yes"}:
            prd["confidence"] = min(1.0, prd["confidence"] + 0.25)
            log.append(decision(AGENT, phase, "User approved gate", "confidence boosted"))
        follow_ups = []
        # Still surface escalations as questions if any.
        for e in escalations:
            if e["kind"] in {"ambiguity", "metric_tradeoff"}:
                q = f"[{e['from_agent']}] {e['question']}"
                if e.get("affects_metric"):
                    q += f"  (affects: {e['affects_metric']})"
                follow_ups.append(q)
            else:  # conflict: resolve silently
                log.append(decision(AGENT, phase,
                                    f"Resolved conflict from {e['from_agent']}",
                                    e["question"]))

    needs_more = bool(follow_ups) or prd["confidence"] < config.PRD_CONFIDENCE_FLOOR
    # Sign-off prompt is appended by graph.gate_node — don't duplicate here.
    return {
        "prd": prd,
        "decisions_log": log,
        "pending_user_questions": follow_ups[: config.MAX_QUESTIONS_PER_GATE] if needs_more else [],
        "escalations": [],
    }


# ------------------------------------------------------------ LLM helpers --- #

def _reason_over_reply(prd: dict, reply: str, escalation_text: str) -> tuple[dict, list[str], float]:
    """Feed user reply + current PRD to the LLM; get back updated PRD fields
    and any follow-up questions the LLM still has."""
    sys_prompt = textwrap.dedent("""\
        You are the PM for a computer-vision project. You have a draft PRD and the
        user has just answered your questions (or given new information).

        Update the PRD accordingly and decide if you have enough information to
        proceed, or if you still need clarification on something critical.

        Output ONLY JSON with keys:
          - updates: {field: new_value, ...}  — PRD fields to update (use dot notation
            for nested: "success_metrics.mAP50" = 0.9)
          - open_questions: list of strings — follow-up questions you still need answered
            before handing off to the architect. Zero if you're satisfied.
          - confidence: float 0.0–1.0
          - reasoning: one sentence explaining your confidence level.
    """)
    user_msg = (
        f"Current PRD:\n{json.dumps(prd, indent=2)}\n\n"
        f"User reply: {reply}\n\n"
        + (escalation_text + "\n\n" if escalation_text else "")
        + "Update the PRD and tell me if you need more info."
    )
    raw = router.complete(
        "reasoning",
        [{"role": "system", "content": sys_prompt},
         {"role": "user", "content": user_msg}],
        response_is_json=True,
    )
    d = router.parse_json(raw) or {}
    # Apply dot-notation updates to PRD.
    for k, v in d.get("updates", {}).items():
        parts = k.split(".", 1)
        if len(parts) == 2 and parts[0] in prd and isinstance(prd[parts[0]], dict):
            prd[parts[0]][parts[1]] = v
        else:
            prd[k] = v
    new_confidence = _parse_confidence(d.get("confidence", prd.get("confidence", 0.4)))
    prd["confidence"] = new_confidence
    follow_ups = d.get("open_questions", [])[: config.MAX_QUESTIONS_PER_GATE]
    return prd, follow_ups, new_confidence


# ---------------------------------------------------------- render / parse -- #

def _render_questions(prd: PRD) -> list[str]:
    """Format the LLM's questions for the human node."""
    lines = []
    if prd["assumptions"]:
        lines.append("I've made these assumptions — correct any that are wrong:")
        for a in prd["assumptions"]:
            lines.append(f"  • {a['field']} = {a['value']}  ({a['rationale']})")
    if prd["open_questions"]:
        lines.append("")
        lines.append("I need your input on these before I can design the system:")
        for q in prd["open_questions"]:
            lines.append(f"  ? {q}")
    return lines if lines else []


def _parse_confidence(raw) -> float:
    if isinstance(raw, (int, float)):
        return float(max(0.0, min(1.0, raw)))
    # LLM sometimes returns "low-medium" or "0.6 (medium)" etc.
    import re
    m = re.search(r"(\d+(?:\.\d+)?)", str(raw))
    if m:
        v = float(m.group(1))
        return v / 100 if v > 1.0 else v
    # Qualitative fallback
    s = str(raw).lower()
    if "high" in s: return 0.85
    if "medium" in s or "moderate" in s: return 0.65
    if "low" in s: return 0.35
    return 0.5


def _parse_or_default(raw: str, problem: str) -> dict:
    d = router.parse_json(raw)
    if d and not d.get("_stub") and d.get("success_metrics"):
        return d
    # If the LLM failed or returned a stub, fall back to sensible defaults and
    # flag confidence as low so the gate loops back to ask the user.
    return {
        "success_metrics": dict(config.DEFAULT_SUCCESS_METRICS),
        "constraints": {"deploy_target": config.DEFAULT_DEPLOY_TARGET,
                        "data_residency": "on-premise"},
        "assumptions": [
            {"field": "deploy_target", "value": config.DEFAULT_DEPLOY_TARGET,
             "rationale": "edge-first is the common case"},
            {"field": "data_residency", "value": "on-premise",
             "rationale": "camera imagery assumed sensitive by default"},
        ],
        "open_questions": [
            "What is your deployment target (edge device, on-prem GPU server, or cloud)?",
            "How many concurrent streams and at what resolution/FPS?",
            "Do you have labelled training data, or does it need to be collected?",
            "What false-alarm rate is acceptable per camera per day?",
        ],
        "confidence": 0.25,
    }
