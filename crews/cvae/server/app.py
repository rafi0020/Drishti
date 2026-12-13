"""
server/app.py — FastAPI backend for the CV Agent Ecosystem dashboard.

Exposes the full system over a REST API:

  GET  /api/system            system metadata: agents, phases, config, knowledge
  GET  /api/config            current config (execution gates, model routes, ...)
  POST /api/config            update execution gates / dry-run / vector store
  GET  /api/runs              list runs
  POST /api/runs              start a run from a brief
  GET  /api/runs/{id}         full run snapshot (state, events, artifacts)
  POST /api/runs/{id}/reply   answer a PM gate
  DELETE /api/runs/{id}       remove a run
  GET  /api/runs/{id}/files   list generated workspace files
  GET  /api/runs/{id}/file    read one generated file
  POST /api/runs/{id}/quality run ruff/mypy/bandit on the workspace
  POST /api/runs/{id}/benchmark  run the synthetic latency benchmark
  GET  /api/knowledge         query the in-house pattern knowledge layer
  GET  /api/workspaces        list all generated project folders on disk

The SPA is served from /  (server/static/index.html).
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any, Optional

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

import config
import tools
from server.runner import AGENTS, PHASE_LABELS, REGISTRY

ROOT = Path(__file__).resolve().parent.parent
STATIC_DIR = Path(__file__).resolve().parent / "static"
WORKSPACE_ROOT = Path(config.WORKSPACE_ROOT)

app = FastAPI(title="CV Agent Ecosystem", version="2.0.0")


# --------------------------------------------------------------------------- #
# Models
# --------------------------------------------------------------------------- #
class StartRunBody(BaseModel):
    brief: str
    auto_approve: bool = False


class ReplyBody(BaseModel):
    text: str = "approve"


class ConfigBody(BaseModel):
    dry_run: Optional[bool] = None
    execution: Optional[dict[str, bool]] = None
    use_vector_store: Optional[bool] = None


# --------------------------------------------------------------------------- #
# System + config
# --------------------------------------------------------------------------- #
def _knowledge_corpus_size() -> int:
    try:
        import knowledge
        lib = getattr(knowledge, "PATTERN_LIBRARY", [])
        return len(lib)
    except Exception:
        return 0


@app.get("/api/system")
def system() -> dict[str, Any]:
    return {
        "name": "CV Agent Ecosystem",
        "version": "2.0.0",
        "agents": AGENTS,
        "phase_order": config.PHASE_ORDER,
        "phase_labels": PHASE_LABELS,
        "sign_off_gates": sorted(config.SIGN_OFF_GATES),
        "knowledge_patterns": _knowledge_corpus_size(),
        "config": _config_dict(),
    }


def _config_dict() -> dict[str, Any]:
    return {
        "dry_run": config.DRY_RUN,
        "execution": dict(config.EXECUTION),
        "model_routes": config.MODEL_ROUTES,
        "ollama_url": config.OLLAMA_URL, "sensitive_route": config.SENSITIVE_ROUTE,
        "use_vector_store": config.USE_VECTOR_STORE,
        "chroma_path": config.CHROMA_PATH,
        "workspace_root": config.WORKSPACE_ROOT,
        "default_success_metrics": config.DEFAULT_SUCCESS_METRICS,
        "default_deploy_target": config.DEFAULT_DEPLOY_TARGET,
        "max_questions_per_gate": config.MAX_QUESTIONS_PER_GATE,
        "prd_confidence_floor": config.PRD_CONFIDENCE_FLOOR,
    }


@app.get("/api/config")
def get_config() -> dict[str, Any]:
    return _config_dict()


@app.post("/api/config")
def set_config(body: ConfigBody) -> dict[str, Any]:
    if body.dry_run is not None:
        config.DRY_RUN = bool(body.dry_run)
    if body.use_vector_store is not None:
        config.USE_VECTOR_STORE = bool(body.use_vector_store)
    if body.execution:
        for k, v in body.execution.items():
            if k in config.EXECUTION:
                config.EXECUTION[k] = bool(v)
    return _config_dict()


# --------------------------------------------------------------------------- #
# Runs
# --------------------------------------------------------------------------- #
@app.get("/api/runs")
def list_runs() -> dict[str, Any]:
    return {"runs": REGISTRY.list()}


@app.post("/api/runs")
def start_run(body: StartRunBody) -> dict[str, Any]:
    brief = body.brief.strip()
    if not brief:
        raise HTTPException(400, "brief is required")
    run = REGISTRY.create(brief)
    return {"id": run.id, "status": run.status}


@app.get("/api/runs/{run_id}")
def get_run(run_id: str) -> dict[str, Any]:
    run = REGISTRY.get(run_id)
    if not run:
        raise HTTPException(404, "run not found")
    return run.snapshot()


@app.post("/api/runs/{run_id}/reply")
def reply_run(run_id: str, body: ReplyBody) -> dict[str, Any]:
    run = REGISTRY.get(run_id)
    if not run:
        raise HTTPException(404, "run not found")
    ok = run.submit_reply(body.text.strip() or "approve")
    if not ok:
        raise HTTPException(409, f"run is not awaiting input (status={run.status})")
    return {"ok": True, "status": run.status}


@app.delete("/api/runs/{run_id}")
def delete_run(run_id: str) -> dict[str, Any]:
    if not REGISTRY.delete(run_id):
        raise HTTPException(404, "run not found")
    return {"ok": True}


# --------------------------------------------------------------------------- #
# Workspace files
# --------------------------------------------------------------------------- #
def _safe_workspace(run) -> Optional[Path]:
    ws = (run.state or {}).get("workspace")
    if not ws:
        return None
    p = Path(ws).resolve()
    return p if p.exists() else None


def _list_files(base: Path) -> list[dict]:
    out = []
    for p in sorted(base.rglob("*")):
        if p.is_file() and ".ruff_cache" not in p.parts and not p.name.endswith(".tmp"):
            out.append({
                "path": str(p.relative_to(base)),
                "size": p.stat().st_size,
                "ext": p.suffix.lstrip(".") or "txt",
            })
    return out


@app.get("/api/runs/{run_id}/files")
def run_files(run_id: str) -> dict[str, Any]:
    run = REGISTRY.get(run_id)
    if not run:
        raise HTTPException(404, "run not found")
    base = _safe_workspace(run)
    if not base:
        return {"workspace": None, "files": []}
    return {"workspace": str(base), "files": _list_files(base)}


@app.get("/api/runs/{run_id}/file")
def run_file(run_id: str, path: str) -> dict[str, Any]:
    run = REGISTRY.get(run_id)
    if not run:
        raise HTTPException(404, "run not found")
    base = _safe_workspace(run)
    if not base:
        raise HTTPException(404, "no workspace")
    target = (base / path).resolve()
    if not str(target).startswith(str(base)) or not target.is_file():
        raise HTTPException(400, "invalid path")
    try:
        content = target.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        raise HTTPException(415, "binary file")
    return {"path": path, "ext": target.suffix.lstrip(".") or "txt",
            "size": target.stat().st_size, "content": content[:200000]}


# --------------------------------------------------------------------------- #
# Actions: quality + benchmark (real, gated through tools.py)
# --------------------------------------------------------------------------- #
@app.post("/api/runs/{run_id}/quality")
def run_quality(run_id: str) -> dict[str, Any]:
    run = REGISTRY.get(run_id)
    if not run:
        raise HTTPException(404, "run not found")
    base = _safe_workspace(run)
    if not base:
        raise HTTPException(404, "no workspace")
    return tools.run_quality(str(base))


@app.post("/api/runs/{run_id}/benchmark")
def run_benchmark(run_id: str) -> dict[str, Any]:
    run = REGISTRY.get(run_id)
    if not run:
        raise HTTPException(404, "run not found")
    metrics = (run.state or {}).get("prd", {}).get("success_metrics", {})
    target = metrics.get("latency_ms", config.DEFAULT_SUCCESS_METRICS["latency_ms"])
    return tools.run_benchmark(float(target))


# --------------------------------------------------------------------------- #
# Knowledge layer
# --------------------------------------------------------------------------- #
@app.get("/api/knowledge")
def knowledge_query(q: str = "", k: int = 5) -> dict[str, Any]:
    try:
        import knowledge
        if q.strip():
            results = knowledge.retrieve(q, k=k)
        else:
            results = getattr(knowledge, "PATTERN_LIBRARY", [])[:k]
        return {"query": q, "results": results,
                "backend": "vector" if config.USE_VECTOR_STORE else "keyword"}
    except Exception as exc:
        return {"query": q, "results": [], "error": str(exc)}


# --------------------------------------------------------------------------- #
# Workspaces on disk
# --------------------------------------------------------------------------- #
@app.get("/api/workspaces")
def workspaces() -> dict[str, Any]:
    if not WORKSPACE_ROOT.exists():
        return {"workspaces": []}
    out = []
    for d in sorted(WORKSPACE_ROOT.iterdir()):
        if d.is_dir():
            files = [p for p in d.rglob("*") if p.is_file() and ".ruff_cache" not in p.parts]
            out.append({"slug": d.name, "path": str(d), "file_count": len(files)})
    return {"workspaces": out}


# --------------------------------------------------------------------------- #
# Static SPA
# --------------------------------------------------------------------------- #
if STATIC_DIR.exists():
    app.mount("/assets", StaticFiles(directory=str(STATIC_DIR)), name="assets")


@app.get("/")
def index() -> Any:
    html = STATIC_DIR / "index.html"
    if html.exists():
        return FileResponse(str(html))
    return JSONResponse({"message": "CV Agent Ecosystem API. SPA not found."})


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}
