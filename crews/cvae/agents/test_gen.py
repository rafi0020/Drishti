"""agents/test_gen.py — owns the test suite. Writes unit tests for
TrackAlertVoter, a mocked integration stub for worker(), and a CI-safe latency
benchmark. Files are template-driven (DRY_RUN safe); in live mode the LOCAL
code model optionally refines them. sensitive=True keeps test code (which
references the proprietary pipeline) on-prem."""

from __future__ import annotations

import config
import router
import templates
import tools
from agents.base import decision, read_prd
from state import ProjectState

AGENT = "test_gen"


def test_gen(state: ProjectState) -> dict:
    prd = read_prd(state)
    spec = state["artifacts"].get("architecture_spec", {})
    slug = state["project_slug"]
    files = templates.for_owner(spec, prd, slug, "testgen")

    written = []
    for rel, content in files.items():
        if rel.endswith(".py") and not config.DRY_RUN:
            content = _refine_if_live(content, rel, spec)   # local model only (sensitive)
        if tools.write_file(state["workspace"], rel, content):
            written.append(rel)

    artifacts = dict(state["artifacts"])
    artifacts["test_suite"] = {"files": written, "workspace": state["workspace"]}
    return {"phase": "testing", "artifacts": artifacts, "generated_files": written,
            "decisions_log": [decision(AGENT, "testing",
                f"Generated test suite ({len(written)} files)",
                "Template-driven tests; local code model used for refinement "
                "(sensitive=True).")]}


def _strip_code_fences(text: str) -> str:
    import re
    text = re.sub(r"```(?:python)?\s*\n?", "", text)
    text = re.sub(r"\n?```", "", text)
    return text.strip()


def _refine_if_live(content: str, rel: str, spec: dict) -> str:
    """Ask the code model to tighten a test file. Falls back to the template
    if the model returns nothing usable or wraps output in code fences."""
    if config.DRY_RUN:
        return content
    sys = ("You are a senior test engineer. Improve this pytest file for "
           "production without changing what it asserts or its public test "
           "function names. Keep it runnable with no GPU. Return ONLY the "
           "file content — no markdown code fences, no explanation.")
    out = router.complete("code",
                          [{"role": "system", "content": sys},
                           {"role": "user", "content": f"# {rel}\n{content}"}],
                          sensitive=True)
    out = _strip_code_fences(out)
    return out if out and "def test_" in out else content
