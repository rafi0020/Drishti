"""agents/base.py — helpers every specialist uses. The escalation contract is
enforced here so specialists cannot spam the PM."""

from __future__ import annotations

from state import Decision, Escalation, ProjectState


def read_prd(state: ProjectState) -> dict:
    return state["prd"]


def decision(by_agent: str, phase: str, what: str, why: str) -> Decision:
    return Decision(by_agent=by_agent, phase=phase, decision=what, rationale=why)


def escalate(from_agent: str, kind: str, question: str,
             affects_metric: str | None = None) -> Escalation:
    assert kind in {"ambiguity", "metric_tradeoff", "conflict"}, kind
    if kind == "metric_tradeoff":
        assert affects_metric, "metric_tradeoff must name affects_metric"
    else:
        affects_metric = None
    return Escalation(from_agent=from_agent, kind=kind, question=question,
                      affects_metric=affects_metric, resolved=False)


def add_artifact(state: ProjectState, key: str, value, *, sensitive: bool = False) -> dict:
    bucket = "sensitive_artifacts" if sensitive else "artifacts"
    merged = dict(state[bucket]); merged[key] = value
    return {bucket: merged}
