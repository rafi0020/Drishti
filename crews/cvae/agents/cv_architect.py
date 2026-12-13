"""agents/cv_architect.py — selects task/model/strategy/export, infers classes,
reuses in-house patterns, escalates only genuine metric trade-offs."""

from __future__ import annotations

import json
import router
from agents.base import decision, escalate, read_prd
from knowledge import as_context, retrieve
from state import ProjectState

AGENT = "cv_architect"


def cv_architect(state: ProjectState) -> dict:
    prd = read_prd(state)
    metrics, constraints = prd["success_metrics"], prd["constraints"]
    patterns = retrieve(prd["problem_statement"] + " " + json.dumps(constraints), k=4)

    sys = ("You are a CV Architect. Choose task_type, model_family "
           "{YOLO26,RT-DETR,DETR,SAM3,VLM,custom}, strategy "
           "{zero-shot,fine-tune,pre-train}, export_path, and a class list. "
           "Prefer NMS-free YOLO26 for real-time edge; SAM3 text-to-mask to "
           "avoid bespoke detectors. Reuse provided in-house patterns. Output "
           "JSON: {task_type,model_family,strategy,export_path,classes,"
           "reused_patterns,chunks,metric_risks:[{metric,risk,proposed_tradeoff}]}.")
    usr = (f"Problem: {prd['problem_statement']}\nMetrics: {metrics}\n"
           f"Constraints: {constraints}\nIn-house patterns:\n{as_context(patterns)}")
    raw = router.complete("reasoning",
                          [{"role": "system", "content": sys},
                           {"role": "user", "content": usr}],
                          response_is_json=True)
    spec = _parse_or_default(raw, prd, patterns)

    artifacts = dict(state["artifacts"]); artifacts["architecture_spec"] = spec
    delta = {"phase": "architecture", "artifacts": artifacts,
             "decisions_log": [decision(AGENT, "architecture",
                 f"Selected {spec['model_family']} ({spec['strategy']}) for {spec['task_type']}",
                 f"Fits metrics {metrics} on {constraints.get('deploy_target')}; "
                 f"reused {spec.get('reused_patterns')}.")]}
    esc = [escalate(AGENT, "metric_tradeoff",
                    f"{r['risk']} — proposed: {r['proposed_tradeoff']}. Accept?",
                    affects_metric=r["metric"]) for r in spec.get("metric_risks", [])]
    if esc:
        delta["escalations"] = esc
    return delta


def _infer_classes(problem: str) -> list[str]:
    p = problem.lower()
    if "vandal" in p: return ["panel_displaced", "tool", "weapon", "person"]
    if "container" in p: return ["container", "barcode", "label"]
    if "leaf" in p or "tobacco" in p: return ["leaf", "defect"]
    if "intrusion" in p or "suspicious" in p: return ["person", "vehicle"]
    return ["object"]


def _parse_or_default(raw: str, prd: dict, patterns: list[dict]) -> dict:
    obj = router.parse_json(raw)
    if obj and not obj.get("_stub"):
        obj.setdefault("classes", _infer_classes(prd["problem_statement"]))
        return obj
    target = str(prd["constraints"].get("deploy_target", "edge")).lower()
    edge = "jetson" in target or "esp" in target
    return {"task_type": "detection", "model_family": "YOLO26",
            "strategy": "fine-tune",
            "export_path": "ONNX -> TensorRT (NMS-free)" if edge else "ONNX -> Triton",
            "classes": _infer_classes(prd["problem_statement"]),
            "reused_patterns": [p["id"] for p in patterns][:3],
            "chunks": ["Define class taxonomy + label schema",
                       "Leakage-safe train/val/test split",
                       "Baseline fine-tune; export; latency-profile on target",
                       "Add tracking + TrackAlertVoter debounce if streaming"],
            "metric_risks": ([{"metric": "mAP50",
                "risk": "Target FPS on edge may force a smaller backbone (~2 pt mAP)",
                "proposed_tradeoff": "Accept mAP50 0.83 to hold 30 FPS"}] if edge else [])}
