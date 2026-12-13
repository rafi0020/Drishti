"""agents/data_engineer.py — owns the data layer. Writes data.yaml + data card
to the workspace and records the collection/annotation/versioning plan."""

from __future__ import annotations

import templates
import tools
from agents.base import decision, read_prd
from state import ProjectState

AGENT = "data_engineer"


def data_engineer(state: ProjectState) -> dict:
    read_prd(state)
    spec = state["artifacts"].get("architecture_spec", {})
    files = templates.for_owner(spec, state["prd"], state["project_slug"], "data")

    written = []
    for rel, content in files.items():
        if tools.write_file(state["workspace"], rel, content):
            written.append(rel)

    plan = {"classes": spec.get("classes"),
            "annotation": "CVAT; 10% double-label; IAA tracked",
            "splits": "by site/camera — leakage-safe",
            "augmentation": ["mosaic", "HSV jitter", "motion blur", "occlusion"],
            "versioning": "DVC tagged to MLflow runs"}
    artifacts = dict(state["artifacts"]); artifacts["data_plan"] = plan
    return {"phase": "data", "artifacts": artifacts, "generated_files": written,
            "decisions_log": [decision(AGENT, "data",
                f"Wrote data layer ({len(written)} files)",
                "data.yaml + data card with leakage-safe splits and DVC versioning.")]}
