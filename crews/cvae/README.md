> **Running inside Drishti.** This copy is driven by Drishti (`/crew`, the dashboard's cv crew tab) and configured from Drishti's `config.yaml → crew:`. Changes from the standalone version: no hardcoded gateway key; providers `cli` / `ollama` / `gateway` (no litellm); sensitive calls rerouted to a local model; observer hook in `graph.build_graph(observer=…)`; runner with live per-agent status, cancel, auto-approve and persisted runs. The data-residency section below is accurate again.

# CV Agent Ecosystem — complete system

A multi-agent system that **plans, generates, and self-checks** computer-vision
solutions end to end, then hands you a runnable project plus a runbook for the
steps that must stay human-controlled.

Built on **LangGraph**: typed shared state, explicit happy-path edges, PM as
supervisor for **gates and escalations only** (not a round-trip chokepoint),
and human-in-the-loop sign-off via `interrupt()`.

## What "complete from scratch to production" means here

The system runs the **safe** steps autonomously and emits the **expensive /
destructive** ones as commands for you to run. This boundary is enforced in
`config.EXECUTION`:

| Capability | Default | Why |
|---|---|---|
| `generate_files` | **on** | Writing the project is the core deliverable |
| `quality_checks` | **on** | ruff/mypy/bandit on generated code (if installed) |
| `benchmark` | **on** | synthetic latency probe — no GPU/data needed |
| `train` | off | needs real data + GPU; emits `python train.py` / `dvc repro` |
| `deploy` | off | `kubectl apply` / `docker push` have side effects |
| `live_monitor` | off | needs live Prometheus/Evidently endpoints |

So it builds the whole solution and verifies what it safely can; it never fires
a training run, a cluster deploy, or a retrain on its own.

## The agents

| Agent | Phase | Produces |
|---|---|---|
| Product Manager | `intake` | PRD + success metrics. Only user-facing agent. Defaults-then-confirm clarification, capped/batched questions at gates. |
| CV Architect | `architecture` | task/model/strategy/export choice, inferred class taxonomy, reused in-house patterns. Escalates metric trade-offs. |
| Data Engineer | `data` | `data.yaml`, data card (leakage-safe splits, CVAT, DVC). |
| MLOps Engineer | `mlops` | CI, DVC pipeline, ZenML, Prometheus/Grafana, K8s, compose. |
| Code Generation | `codegen` | `train.py`, `infer.py` (TrackAlertVoter + per-camera SQLite WAL + atomic state), `export.py`, `drift_check.py`, Dockerfile, params. Uses the **local** code model. |
| Reviewer | `review` | runs ruff/mypy/bandit + synthetic benchmark; hard-gates on security + presence of code, lint advisory. |
| SRE | `monitor` | `RUNBOOK.md`, monitoring plan; drift escalates retraining to the PM (never auto). |

## Coordination (the important part)

- The **PRD is shared state, not a conversation** — specialists read it; that's not a round-trip.
- Agents **escalate, they don't ask by default** — only on (1) PRD ambiguity, (2) a trade-off against a PM-owned metric, (3) a conflict with another agent.
- The PM **batches** questions, assumes defensible defaults, and states them for you to correct.

## The data-residency wall

`router.py` is the single chokepoint for model calls. `sensitive=True` can
**never** route to a paid tier (it downgrades to a local model or refuses).
Code generation and embeddings are sensitive; abstract PRD/architecture
reasoning may use a paid model. State separates `artifacts` (shareable design)
from `sensitive_artifacts` (client-touching). Configure in `config.MODEL_ROUTES`.

## Run

```bash
pip install -r requirements.txt
# demo (no API keys; CVAE_DRY_RUN defaults on):
CVAE_AUTO_APPROVE=1 python main.py "Detect ATM vandalism across 344 cameras on 2x RTX 5000 Ada"
# interactive:
python main.py "Inspect oil containers: detect product name, grade, size, barcode"
```

The generated CV project lands in `./workspace/<slug>/` — a real, runnable
Ultralytics project (`dvc pull` → `train.py` → `export.py` → `infer.py` →
`drift_check.py`).

### Tests
```bash
CVAE_AUTO_APPROVE=1 python tests/test_system.py   # data-wall + full-run + file checks
```

## Going live

1. Set `CVAE_DRY_RUN=0`. Stand up an OpenAI-compatible local endpoint (vLLM/Ollama) at `CVAE_LOCAL_BASE`; pull the models in `MODEL_ROUTES`. Set paid creds in env (LiteLLM reads them).
2. `CVAE_VECTOR=1` + `pip install chromadb` to switch the knowledge layer to real embeddings; index your repos into `PATTERN_LIBRARY`.
3. Flip `config.EXECUTION["train"]`/`["deploy"]` on **only** on a host with data/GPU/cluster, and only when you want the agents to actually run those steps.

## Files

```
config.py        control surface (routing, wall, phases, gates, EXECUTION)
state.py         typed shared state — the source of truth
router.py        model router + data-residency wall + embeddings
knowledge.py     in-house pattern retrieval (keyword | Chroma)
tools.py         execution layer (file write, shell, quality, benchmark) — all gated
templates.py     renders the runnable CV project + per-agent file ownership
graph.py         orchestration graph (gates, edges, interrupts, checkpointer)
main.py          CLI runner with human-in-the-loop
agents/          one module per agent (PM, architect, data, mlops, codegen, reviewer, sre)
tests/           data-wall + end-to-end generation tests
```
