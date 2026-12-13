"""
config.py — the single control surface for the whole ecosystem.

Everything tunable lives here: model routing, the data-residency wall, the
phase order, gate behaviour, metric defaults, and — new in the complete
system — the granular EXECUTION gates that decide which real actions the
agents may perform versus only plan.
"""

from __future__ import annotations

import os

# --------------------------------------------------------------------------- #
# Run mode
# --------------------------------------------------------------------------- #
# DRY_RUN=True: agent LLM calls return deterministic stubs (no API keys needed).
# File GENERATION is template-driven and runs regardless of DRY_RUN, so the
# emitted CV project is always real and runnable.
# Default OFF: agents reason for real through the routes below.
DRY_RUN = os.getenv("CVAE_DRY_RUN", "0") == "1"

# Granular execution gates. "Complete from scratch to production" means the
# system generates everything and can run the SAFE steps; it never autonomously
# fires expensive or destructive ones.
EXECUTION = {
    "generate_files": True,    # write the generated CV project to disk (core deliverable)
    "quality_checks": True,    # run ruff/mypy/bandit on generated code if available
    "benchmark":      True,    # run a synthetic latency micro-benchmark (no GPU/data)
    "train":          False,   # NEVER auto: needs real data + GPU; emit command instead
    "deploy":         False,   # NEVER auto: kubectl/docker push side effects; emit manifests
    "live_monitor":   False,   # NEVER auto: needs live Prometheus/Evidently endpoints
}

# Where generated CV projects are written.
WORKSPACE_ROOT = os.getenv("CVAE_WORKSPACE", os.path.abspath("./workspace"))


# --------------------------------------------------------------------------- #
# Model routing.
#
# Every model call goes through router.complete()/embed(). A route names a
# PROVIDER, so the crew can run on what you already have, with no API key:
#
#   cli      one-shot call to an agent CLI you are logged into (Claude Code,
#            Gemini CLI, Codex). Command templates live in CLI_COMMANDS and are
#            supplied by Drishti's config.yaml when the crew runs inside Drishti.
#   ollama   a local open-weights model via Ollama. Never leaves the machine.
#   gateway  any OpenAI-compatible endpoint. Base URL and key come from the
#            environment ONLY (CVAE_GATEWAY_BASE / CVAE_GATEWAY_KEY).
#
# The data-residency wall is real again: a call marked sensitive=True (code
# generation / test refinement / embeddings of client code) can never use an
# external provider (cli, gateway) unless ALLOW_SENSITIVE_EXTERNAL is set. It is
# rerouted to SENSITIVE_ROUTE, which defaults to a local Ollama model.
# --------------------------------------------------------------------------- #
GATEWAY_API_BASE = os.getenv("CVAE_GATEWAY_BASE", "")
GATEWAY_API_KEY = os.getenv("CVAE_GATEWAY_KEY", "")
OLLAMA_URL = os.getenv("CVAE_OLLAMA_URL", "http://127.0.0.1:11434")
CLI_TIMEOUT_S = int(os.getenv("CVAE_CLI_TIMEOUT", "420"))

EXTERNAL_PROVIDERS = {"cli", "gateway"}

MODEL_ROUTES = {
    "reasoning": {"provider": "cli", "agent": "claude", "model": ""},
    "drafting":  {"provider": "cli", "agent": "claude", "model": ""},
    "code":      {"provider": "cli", "agent": "claude", "model": ""},
    "vision":    {"provider": "cli", "agent": "claude", "model": ""},
    "embedding": {"provider": "ollama", "model": "nomic-embed-text"},
}
SENSITIVE_ROUTE = {"provider": "ollama", "model": "gemma3:12b"}
ALLOW_SENSITIVE_EXTERNAL = False
# Backwards-compatible name used by older tests.
LOCAL_FALLBACK_FOR_SENSITIVE = SENSITIVE_ROUTE

# One-shot command templates per agent CLI. {prompt} and {model} are filled per call.
CLI_COMMANDS = {
    "claude": ["claude", "-p", "{prompt}", "--output-format", "json",
               "--disallowedTools", "Bash", "Edit", "Write", "NotebookEdit"],
    "gemini": ["gemini", "-p", "{prompt}"],
    "codex":  ["codex", "exec", "--skip-git-repo-check", "--sandbox", "read-only", "{prompt}"],
}


def apply_overrides(o: dict) -> None:
    """Called by Drishti with the `crew:` section of its config.yaml, so that
    file stays the single control surface. Unknown keys are ignored."""
    g = globals()
    if "dry_run" in o:
        g["DRY_RUN"] = bool(o["dry_run"])
    if o.get("execution"):
        EXECUTION.update({k: bool(v) for k, v in o["execution"].items() if k in EXECUTION})
    if o.get("workspace"):
        g["WORKSPACE_ROOT"] = os.path.abspath(os.path.expanduser(o["workspace"]))
    if o.get("routes"):
        for k, v in o["routes"].items():
            MODEL_ROUTES[k] = {"model": "", **v}
    if o.get("sensitive"):
        SENSITIVE_ROUTE.clear(); SENSITIVE_ROUTE.update({"model": "", **o["sensitive"]})
    if "allow_sensitive_external" in o:
        g["ALLOW_SENSITIVE_EXTERNAL"] = bool(o["allow_sensitive_external"])
    if o.get("cli_commands"):
        CLI_COMMANDS.update(o["cli_commands"])
    if o.get("ollama_url"):
        g["OLLAMA_URL"] = o["ollama_url"]
    if o.get("cli_timeout_s"):
        g["CLI_TIMEOUT_S"] = int(o["cli_timeout_s"])
    gw = o.get("gateway") or {}
    if gw.get("base"):
        g["GATEWAY_API_BASE"] = gw["base"]
    if gw.get("key_env"):
        g["GATEWAY_API_KEY"] = os.getenv(gw["key_env"], "")
    pm = o.get("pm") or {}
    if "max_questions" in pm:
        g["MAX_QUESTIONS_PER_GATE"] = int(pm["max_questions"])
    if "confidence_floor" in pm:
        g["PRD_CONFIDENCE_FLOOR"] = float(pm["confidence_floor"])
    if "auto_approve" in o:
        g["AUTO_APPROVE"] = bool(o["auto_approve"])
    d = dict(o.get("defaults") or {})
    if "deploy_target" in d:
        g["DEFAULT_DEPLOY_TARGET"] = d.pop("deploy_target")
    DEFAULT_SUCCESS_METRICS.update(d)


# --------------------------------------------------------------------------- #
# Knowledge layer
# --------------------------------------------------------------------------- #
# Use a real vector store (Chroma) if available + configured; else keyword index.
USE_VECTOR_STORE = os.getenv("CVAE_VECTOR", "0") == "1"
CHROMA_PATH = os.getenv("CVAE_CHROMA", os.path.abspath("./.chroma"))


# --------------------------------------------------------------------------- #
# Lifecycle phases
# --------------------------------------------------------------------------- #
PHASE_ORDER = [
    "intake", "architecture", "data", "curation",
    "mlops", "codegen", "optimize", "review",
    "testing", "deploy", "documentation", "monitor",
]
SIGN_OFF_GATES = {"intake", "architecture", "review"}


# --------------------------------------------------------------------------- #
# PM clarification behaviour
# --------------------------------------------------------------------------- #
MAX_QUESTIONS_PER_GATE = 4
PRD_CONFIDENCE_FLOOR = 0.6
AUTO_APPROVE = os.getenv("CVAE_AUTO_APPROVE", "0") == "1"  # non-interactive runs


# --------------------------------------------------------------------------- #
# Defaults the PM assumes when the user is silent
# --------------------------------------------------------------------------- #
DEFAULT_SUCCESS_METRICS = {
    "mAP50": 0.85,
    "latency_ms": 33,
    "fps": 30,
    "false_alarm_rate": 0.02,
}
DEFAULT_DEPLOY_TARGET = "jetson-orin-nano"
