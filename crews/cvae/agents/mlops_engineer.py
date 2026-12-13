"""agents/mlops_engineer.py — owns CI/CD, tracking, registry, serving, monitoring
config. Writes those files to the workspace and records the backbone plan."""

from __future__ import annotations

import templates
import tools
from agents.base import decision, read_prd
from state import ProjectState

AGENT = "mlops_engineer"


def mlops_engineer(state: ProjectState) -> dict:
    prd = read_prd(state)
    spec = state["artifacts"].get("architecture_spec", {})
    files = templates.for_owner(spec, prd, state["project_slug"], "mlops")

    written = []
    for rel, content in files.items():
        if tools.write_file(state["workspace"], rel, content):
            written.append(rel)

    target = str(prd["constraints"].get("deploy_target", "edge")).lower()
    edge = "jetson" in target or "esp" in target
    plan = {"tracking": "MLflow", "registry": "MLflow Registry (staging->prod gate)",
            "orchestrator": "ZenML", "ci_cd": "GitHub Actions (ruff + model-test gate)",
            "serving": "TensorRT per-camera workers" if edge else "Triton Inference Server",
            "monitoring": "Evidently drift + Prometheus/Grafana",
            "data_residency": "all training + serving on-prem"}
    artifacts = dict(state["artifacts"]); artifacts["mlops_plan"] = plan
    return {"phase": "mlops", "artifacts": artifacts, "generated_files": written,
            "decisions_log": [decision(AGENT, "mlops",
                f"Wrote MLOps backbone ({len(written)} files)",
                "CI/DVC/ZenML/monitoring/K8s; on-prem to honour data residency.")]}
