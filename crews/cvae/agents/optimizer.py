"""agents/optimizer.py — decides quantization precision + export format for the
target hardware and EMITS optimize.sh (a command-emission artifact) plus an
optimization spec. It NEVER executes optimize.sh; the human runs it on the
target machine. Escalates an INT8 mAP50 trade-off when it exceeds budget."""

from __future__ import annotations

import router
import templates
import tools
from agents.base import decision, escalate, read_prd
from state import ProjectState

AGENT = "optimizer"


def optimizer(state: ProjectState) -> dict:
    prd = read_prd(state)
    spec = state["artifacts"].get("architecture_spec", {})
    slug = state["project_slug"]
    target = str(prd.get("constraints", {}).get("deploy_target", "edge"))

    sys = ("You are an Inference Optimizer. Decide quantization precision "
           "(INT8 or FP16) and export format (TensorRT 'engine' for "
           "Jetson/edge, 'onnx' for Triton servers, 'openvino' for Intel). "
           "INT8 maximizes edge throughput but risks mAP50 loss; weigh it. "
           "Output JSON: {precision:'INT8'|'FP16', "
           "export_format:'engine'|'onnx'|'openvino', calibration_batches:int, "
           "map50_drop_estimate:float, rationale:str}.")
    usr = (f"Deploy target: {target}\nModel: {spec.get('model_family', 'YOLO26')}\n"
           f"Export path: {spec.get('export_path', '')}\n"
           f"Success metrics: {prd.get('success_metrics', {})}")
    raw = router.complete("reasoning",
                          [{"role": "system", "content": sys},
                           {"role": "user", "content": usr}],
                          response_is_json=True)
    opt_spec = _parse_or_default(raw, spec, prd)

    # optimize.sh is a command-emission artifact only: written to disk, never run.
    files = templates.for_owner(spec, prd, slug, "optimizer")
    written = []
    for rel, content in files.items():
        if tools.write_file(state["workspace"], rel, content):
            written.append(rel)

    artifacts = dict(state["artifacts"]); artifacts["optimization_spec"] = opt_spec
    delta = {"phase": "optimize", "artifacts": artifacts, "generated_files": written,
             "decisions_log": [decision(AGENT, "optimize",
                 f"Selected {opt_spec['precision']} / {opt_spec['export_format']} "
                 f"({len(written)} files)",
                 opt_spec.get("rationale", ""))]}

    map_target = prd.get("success_metrics", {}).get("mAP50", 0.85) or 0.85
    drop = float(opt_spec.get("map50_drop_estimate", 0.0) or 0.0)
    if drop > map_target * 0.02:
        delta["escalations"] = [escalate(AGENT, "metric_tradeoff",
            f"INT8 quantization estimated to drop mAP50 by {drop:.3f}; "
            f"approve or switch to FP16?",
            affects_metric="mAP50")]
    return delta


def _parse_or_default(raw: str, spec: dict, prd: dict) -> dict:
    target = str(prd.get("constraints", {}).get("deploy_target", "edge")).lower()
    edge = "jetson" in target or "esp" in target

    def _fallback() -> dict:
        if edge:
            return {"precision": "INT8", "export_format": "engine",
                    "calibration_batches": 100, "map50_drop_estimate": 0.01,
                    "rationale": "Edge target — TensorRT INT8"}
        return {"precision": "FP16", "export_format": "onnx",
                "calibration_batches": 0, "map50_drop_estimate": 0.005,
                "rationale": "Server target — ONNX FP16"}

    obj = router.parse_json(raw)
    if obj and not obj.get("_stub"):
        fb = _fallback()
        for key, default in fb.items():
            obj.setdefault(key, default)
        return obj
    return _fallback()
