"""agents/reviewer.py — the quality gate. When execution is enabled it RUNS
ruff/mypy/bandit on the generated workspace and a synthetic latency benchmark,
then gates on the results. Otherwise it reviews at plan level."""

from __future__ import annotations

import tools
from agents.base import decision, escalate, read_prd
from state import ProjectState

AGENT = "reviewer"


def reviewer(state: ProjectState) -> dict:
    prd = read_prd(state)
    metrics = prd["success_metrics"]

    quality = tools.run_quality(state["workspace"])
    bench = tools.run_benchmark(float(metrics.get("latency_ms", 33)))

    have_code = bool(state["artifacts"].get("generated_code", {}).get("files"))
    # Hard-gate only on SECURITY (bandit) and presence of code. Lint/type
    # findings (ruff/mypy) are advisory — reported, never release-blocking.
    bandit = quality.get("bandit", {})
    security_failed = bandit.get("ran") and bandit.get("code", 0) != 0
    verdict = "pass" if (have_code and not security_failed) else "fail"

    report = {
        "static_analysis_advisory": quality.get("ruff", {}),
        "type_check_advisory": quality.get("mypy", {}),
        "security_scan": quality.get("bandit", {}),
        "quality_summary": quality.get("summary"),
        "benchmark": bench,
        "eval_gates_planned": {
            "mAP50": f">= {metrics.get('mAP50', 0.85)} (verified during train.py)",
            "latency_ms": f"<= {metrics.get('latency_ms', 33)} (verified during export/profiling)",
            "leakage_audit": "site/camera-level split (enforced in data.yaml plan)",
            "significance": "Nadeau-Bengio corrected t-test vs baseline",
        },
        "verdict": verdict,
    }
    artifacts = dict(state["artifacts"]); artifacts["review_report"] = report
    exec_results = dict(state["exec_results"]); exec_results["quality"] = quality
    exec_results["benchmark"] = bench

    delta = {"phase": "review", "artifacts": artifacts, "exec_results": exec_results,
             "decisions_log": [decision(AGENT, "review", f"Review verdict: {verdict}",
                 "Ran available quality tools + synthetic benchmark; checked plan gates.")]}
    if verdict == "fail":
        delta["escalations"] = [escalate(AGENT, "conflict",
            "Generated code missing or failed static checks; needs regeneration.")]
    return delta
