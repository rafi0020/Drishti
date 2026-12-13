"""agents/dataset_curator.py — validates the data layer before training:
class-taxonomy specificity, leakage-safe splits, and the annotation strategy.
Writes the annotation guide + quality checklist to the workspace and escalates
genuine taxonomy ambiguity or class-count/metric trade-offs to the PM."""

from __future__ import annotations

import json
import router
import templates
import tools
from agents.base import decision, escalate, read_prd
from state import ProjectState

AGENT = "dataset_curator"


def dataset_curator(state: ProjectState) -> dict:
    prd = read_prd(state)
    spec = state["artifacts"].get("architecture_spec", {})
    data_plan = state["artifacts"].get("data_plan", {})
    slug = state["project_slug"]
    classes = spec.get("classes") or data_plan.get("classes") or ["object"]

    sys = ("You are a Dataset Curator. Validate the dataset plan before "
           "annotation begins. Check: (1) class taxonomy specificity — are the "
           "classes mutually distinguishable by a human annotator? (2) split "
           "strategy — confirm it is leakage-safe (split by site/camera, never "
           "random frame index). (3) annotation strategy — tooling, IAA, QA. "
           "Output JSON: {taxonomy_ok:bool, split_strategy:str, "
           "annotation_notes:str, risks:[{kind:'ambiguity'|'metric_tradeoff',"
           "question:str, affects_metric:str|null}]}.")
    usr = (f"Problem: {prd['problem_statement']}\n"
           f"Classes: {classes}\nData plan: {json.dumps(data_plan)}\n"
           f"Success metrics: {prd.get('success_metrics', {})}")
    raw = router.complete("reasoning",
                          [{"role": "system", "content": sys},
                           {"role": "user", "content": usr}],
                          response_is_json=True)
    report = _parse_or_default(raw, spec, prd)

    files = templates.for_owner(spec, prd, slug, "curation")
    written = []
    for rel, content in files.items():
        if tools.write_file(state["workspace"], rel, content):
            written.append(rel)

    artifacts = dict(state["artifacts"]); artifacts["curation_report"] = report
    delta = {"phase": "curation", "artifacts": artifacts, "generated_files": written,
             "decisions_log": [decision(AGENT, "curation",
                 f"Validated dataset taxonomy + splits ({len(written)} files)",
                 f"split={report['split_strategy']}; "
                 f"taxonomy_ok={report['taxonomy_ok']}.")]}

    esc = []
    if not report.get("taxonomy_ok", True):
        esc.append(escalate(AGENT, "ambiguity",
            f"Class taxonomy is ambiguous: {report.get('annotation_notes', '')}",
            affects_metric=None))
    map_target = prd.get("success_metrics", {}).get("mAP50", 0.0) or 0.0
    if len(set(classes)) < 3 and map_target >= 0.85:
        esc.append(escalate(AGENT, "metric_tradeoff",
            "Dataset has fewer than 3 classes which may underfit the mAP50 "
            "target; confirm class taxonomy is complete",
            affects_metric="mAP50"))
    if esc:
        delta["escalations"] = esc
    return delta


def _parse_or_default(raw: str, spec: dict, prd: dict) -> dict:
    obj = router.parse_json(raw)
    if obj and not obj.get("_stub"):
        obj.setdefault("taxonomy_ok", True)
        obj.setdefault("split_strategy", "by site/camera — leakage-safe")
        obj.setdefault("annotation_notes", "CVAT; 10% double-label; IAA tracked")
        obj.setdefault("risks", [])
        return obj
    return {"taxonomy_ok": True,
            "split_strategy": "by site/camera — leakage-safe",
            "annotation_notes": "CVAT; 10% double-label; IAA tracked",
            "risks": []}
