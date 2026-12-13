"""agents/sre.py — owns monitoring + the drift->retrain loop. Writes a RUNBOOK
with the exact deploy/monitor commands to run (never fires them), and escalates
retraining to the PM as a DECISION."""

from __future__ import annotations

import tools
from agents.base import decision, escalate, read_prd
from state import ProjectState

AGENT = "sre"


def sre(state: ProjectState) -> dict:
    prd = read_prd(state)
    slug = state["project_slug"]
    fps_floor = prd["success_metrics"].get("fps", 30)

    runbook = f"""# RUNBOOK — {slug}

## Deploy (run on the GPU host / cluster — NOT auto-fired)
    docker compose up -d --build
    # or, on Kubernetes:
    kubectl apply -f k8s/deployment.yaml

## Monitor
    # Prometheus scrapes inference metrics (monitoring/prometheus.yml)
    # Import monitoring/grafana_dashboard.json into Grafana
    python drift_check.py reference.csv current.csv

## Drift response
    # On dataset_drift=True, drift_check.py prints 'ESCALATE retraining'.
    # Retraining is a DECISION (cost vs. accuracy upkeep) — approve, then:
    dvc repro            # re-runs train -> export with the new dataset version

## SLOs
    - fps_floor: {fps_floor}
    - input_drift_psi alert threshold: 0.2
"""
    written = []
    if tools.write_file(state["workspace"], "RUNBOOK.md", runbook):
        written.append("RUNBOOK.md")

    plan = {"metrics_watched": ["input_drift", "prediction_drift", "fps",
                                "latency_ms", "false_alarm_rate"],
            "drift_detector": "Evidently (PSI/KS)",
            "thresholds": {"input_drift_psi": 0.2, "fps_floor": fps_floor},
            "on_drift": "escalate to PM; never auto-retrain",
            "dashboards": "Grafana per-camera health + drift timeline"}
    artifacts = dict(state["artifacts"]); artifacts["monitoring_plan"] = plan

    delta = {"phase": "monitor", "artifacts": artifacts, "generated_files": written,
             "decisions_log": [decision(AGENT, "monitor", "Wrote runbook + monitoring plan",
                 "Drift watch with human-gated retraining; deploy commands emitted, not fired.")]}
    if state["artifacts"].get("review_report", {}).get("verdict") == "pass":
        delta["escalations"] = [escalate(AGENT, "metric_tradeoff",
            "On detected drift, retrain on fresh data? (cost vs. accuracy upkeep)",
            affects_metric="mAP50")]
    return delta
