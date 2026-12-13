"""agents/code_generation.py — owns the application code. Writes train.py,
infer.py (TrackAlertVoter + per-camera SQLite WAL + atomic state), export.py,
drift_check.py, Dockerfile, params.yaml, requirements. Uses the LOCAL code
model for any LLM refinement so proprietary pipeline code never leaves."""

from __future__ import annotations

import config
import router
import templates
import tools
from agents.base import decision, read_prd
from state import ProjectState

AGENT = "code_generation"


def code_generation(state: ProjectState) -> dict:
    prd = read_prd(state)
    spec = state["artifacts"].get("architecture_spec", {})
    files = templates.for_owner(spec, prd, state["project_slug"], "codegen")

    written = []
    for rel, content in files.items():
        if rel.endswith(".py") and not config.DRY_RUN:
            content = _refine(content, rel, spec)   # local model only (sensitive)
        if tools.write_file(state["workspace"], rel, content):
            written.append(rel)

    artifacts = dict(state["artifacts"])
    artifacts["generated_code"] = {"files": written, "workspace": state["workspace"]}
    return {"phase": "codegen", "artifacts": artifacts, "generated_files": written,
            "decisions_log": [decision(AGENT, "codegen",
                f"Generated application code ({len(written)} files)",
                "Templates rendered; local code model used for refinement (sensitive=True).")]}


def _strip_code_fences(text: str) -> str:
    import re
    text = re.sub(r"```(?:python)?\s*\n?", "", text)
    text = re.sub(r"\n?```", "", text)
    return text.strip()


def _refine(content: str, rel: str, spec: dict) -> str:
    """Ask the code model to tighten the template. sensitive=True keeps it
    on the trusted gateway. Falls back to the template if the model returns
    nothing usable or wraps its output in code fences."""
    sys = ("You are a senior CV engineer. Improve this file for production "
           "without changing its public interface or removing the in-house "
           "conventions (TrackAlertVoter, per-camera SQLite WAL, atomic "
           "os.replace state). Return ONLY the file content — no markdown "
           "code fences, no explanation, just the raw code.")
    out = router.complete("code",
                          [{"role": "system", "content": sys},
                           {"role": "user", "content": f"# {rel}\n{content}"}],
                          sensitive=True)
    # Strip markdown code fences if the model wrapped the output.
    out = _strip_code_fences(out)
    return out if out and "def " in out else content
