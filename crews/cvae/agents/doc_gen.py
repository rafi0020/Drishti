"""agents/doc_gen.py — owns the documentation set: architecture ADRs, a
deployment guide, and an API reference. Files are template-driven (DRY_RUN
safe); in live mode the paid drafting model optionally enriches them. Docs are
shareable design content, so calls are NOT sensitive."""

from __future__ import annotations

import json

import config
import router
import templates
import tools
from agents.base import decision, read_prd
from state import ProjectState

AGENT = "doc_gen"


def doc_gen(state: ProjectState) -> dict:
    prd = read_prd(state)
    arts = state["artifacts"]
    spec = arts.get("architecture_spec", {})
    slug = state["project_slug"]

    context_blob = json.dumps({
        "problem_statement": prd.get("problem_statement", ""),
        "architecture_spec": spec,
        "data_plan": arts.get("data_plan", {}),
        "mlops_plan": arts.get("mlops_plan", {}),
        "review_report": arts.get("review_report", {}),
        "monitoring_plan": arts.get("monitoring_plan", {}),
        "optimization_spec": arts.get("optimization_spec", {}),
    })

    files = templates.for_owner(spec, prd, slug, "docgen")
    written = []
    for rel, content in files.items():
        if rel.endswith(".md") and not config.DRY_RUN:
            content = _enrich_if_live(content, rel, context_blob)
        if tools.write_file(state["workspace"], rel, content):
            written.append(rel)

    artifacts = dict(state["artifacts"])
    artifacts["documentation"] = {"files": written}
    return {"phase": "documentation", "artifacts": artifacts, "generated_files": written,
            "decisions_log": [decision(AGENT, "documentation",
                f"Generated documentation ({len(written)} files)",
                "Template-driven docs; paid drafting model used for enrichment "
                "(not sensitive — shareable design content).")]}


def _enrich_if_live(content: str, rel: str, context_blob: str) -> str:
    """Ask the paid drafting model to enrich a doc. In DRY_RUN (detected by the
    [DRY_RUN prefix in the response), returns the template unchanged. Falls back
    to the template if the model returns nothing usable."""
    sys = ("You are a senior technical writer. Enrich this Markdown document "
           "using the provided project context without removing any existing "
           "headings or factual claims. Return only the Markdown content.")
    usr = f"# {rel}\n\nProject context:\n{context_blob}\n\nCurrent draft:\n{content}"
    out = router.complete("drafting",
                          [{"role": "system", "content": sys},
                           {"role": "user", "content": usr}])
    if not out or out.startswith("[DRY_RUN"):
        return content
    return out if "#" in out else content
