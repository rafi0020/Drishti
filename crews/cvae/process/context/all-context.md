# CV Agent Ecosystem — Repository Context

## Project Description

A multi-agent system that lets a **single senior CV engineer** plan, generate, and self-check complete, production-grade computer-vision solutions end-to-end — replacing what would otherwise require an entire team.

Built on **LangGraph** with typed shared state, an explicit phase pipeline, a data-residency wall, and human-in-the-loop sign-off via `interrupt()`. The output is a directly deployable, runnable Ultralytics project written to `workspace/<slug>/`.

**Target user:** CV engineers / ML engineers who want 100x productivity.
**Status:** Personal/experimental — moving toward client shipping.

---

## Quick Start — Context Routing

| I need to… | Read |
|---|---|
| Understand overall architecture, stack, or patterns | This file (scroll down) |
| Run or write tests | `process/context/tests/all-tests.md` |
| Understand planning conventions | `process/context/planning/all-planning.md` |
| Work on agent modules | `process/features/agents/_GUIDE.md` |
| Work on LangGraph orchestration | `process/features/graph/_GUIDE.md` |
| Work on output generation (templates/tools) | `process/features/generated-output/_GUIDE.md` |
| Understand knowledge/RAG layer | `process/context/knowledge/all-knowledge.md` |

---

## Current Root Entry Points

| File | Scope |
|---|---|
| `process/context/all-context.md` | This file — root router + architecture |
| `process/context/tests/all-tests.md` | Test runner, commands, debugging |
| `process/context/planning/all-planning.md` | Planning conventions and templates |
| `process/context/knowledge/all-knowledge.md` | Knowledge/RAG layer internals |

---

## Current Context Groups

| Group | Entrypoint | Scope |
|---|---|---|
| `tests/` | `all-tests.md` | Test runner setup, commands, known quirks |
| `planning/` | `all-planning.md` | Planning conventions for this project |
| `knowledge/` | `all-knowledge.md` | Pattern library, vector store, retrieval |

---

## Task Routing

| Task type | Route to |
|---|---|
| Add/modify a specialist agent | `process/features/agents/` |
| Change phase ordering or graph edges | `process/features/graph/` |
| Change generated output (templates, file structure) | `process/features/generated-output/` |
| Add new in-house patterns to knowledge library | `process/context/knowledge/all-knowledge.md` |
| Test strategy / CI | `process/context/tests/all-tests.md` |
| Cross-cutting changes (config, state, router) | `process/general-plans/` |

---

## Repository Structure

```
cv-agent-ecosystem/
├── config.py           # Control surface: routing, wall, phases, gates, EXECUTION
├── state.py            # Typed shared state (ProjectState TypedDict) — source of truth
├── router.py           # Model router + data-residency wall + embeddings
├── knowledge.py        # Pattern retrieval (keyword | ChromaDB)
├── knowledge_index.py  # Pattern extraction and corpus indexing
├── tools.py            # Execution layer (write_file, run_quality, run_benchmark) — all gated
├── templates.py        # Renders runnable CV project + per-agent file ownership
├── graph.py            # LangGraph orchestration (gates, edges, interrupts, checkpointer)
├── main.py             # CLI runner with human-in-the-loop
├── requirements.txt    # langgraph>=0.2.0, litellm>=1.40.0 (optional: chromadb, ruff, mypy, bandit)
├── agents/
│   ├── base.py             # Shared helpers: read_prd, escalate, decision, add_artifact
│   ├── product_manager.py  # PM intake + gate supervisor
│   ├── cv_architect.py     # Task/model/strategy/export decisions
│   ├── data_engineer.py    # data.yaml, data card, DVC splits
│   ├── dataset_curator.py  # annotation_guide.md, quality_checklist.md; class taxonomy validation
│   ├── mlops_engineer.py   # CI, DVC pipeline, ZenML, Prometheus, K8s, compose
│   ├── code_generation.py  # train.py, infer.py, export.py, drift_check.py, Dockerfile
│   ├── optimizer.py        # optimize.sh, optimization_spec.yaml; INT8/FP16/TensorRT decisions
│   ├── reviewer.py         # ruff/mypy/bandit + synthetic benchmark; hard-gates
│   ├── test_gen.py         # tests/test_tracker.py, tests/test_inference.py, tests/benchmark.py
│   ├── doc_gen.py          # docs/architecture.md, docs/deployment_guide.md, docs/api.md
│   ├── sre.py              # RUNBOOK.md, monitoring plan, drift escalation
│   └── __init__.py
├── tests/
│   └── test_system.py  # data-wall + full end-to-end run + file existence checks
└── workspace/          # Generated CV projects (output — never commit)
    └── <slug>/         # One directory per run (Ultralytics project)
```

---

## Technology Stack

| Layer | Technology | Version / Notes |
|---|---|---|
| Orchestration | LangGraph | ≥0.2.0; StateGraph + MemorySaver checkpoint |
| Model routing | LiteLLM | ≥1.40.0; single `router.complete()` / `router.embed()` chokepoint |
| Reasoning model | Claude Opus | `claude-opus-4-8` (paid tier) |
| Drafting model | Claude Sonnet | `claude-sonnet-4-6` (paid tier) |
| Code generation model | qwen2.5-coder:14b | local via Ollama at `CVAE_LOCAL_BASE` |
| Vision model | qwen2-vl:7b | local via Ollama |
| Embedding model | bge-m3 | local via Ollama; always sensitive |
| Knowledge / vector store | ChromaDB | optional (`CVAE_VECTOR=1` + `pip install chromadb`); falls back to keyword index |
| Generated project framework | Ultralytics | latest (used inside generated `workspace/<slug>/`) |
| Quality tools | ruff, mypy, bandit | optional; run via `tools.run_quality()` if installed |
| Language | Python | 3.x (no version pin detected) |

---

## Agent Pipeline

### Phase Order

```
intake → architecture → data → curation → mlops → codegen → optimize → review → testing → deploy → documentation → monitor
```

Note: `deploy` has no `NODE_FOR_PHASE` entry — `_next_specialist` skips it automatically and advances to the next mapped phase.

### Current Agents (11)

| Agent | Phase | Key output |
|---|---|---|
| ProductManager | `intake` | PRD + success metrics. Only user-facing agent. Defaults-then-confirm, batched questions. |
| CVArchitect | `architecture` | Task/model/strategy/export choice, class taxonomy, in-house patterns. |
| DataEngineer | `data` | `data.yaml`, data card (leakage-safe splits, CVAT, DVC). |
| DatasetCurator | `curation` | `annotation_guide.md`, `quality_checklist.md`. Class taxonomy validation, CVAT setup, IAA tracking. Uses `reasoning` model (paid, not sensitive). |
| MLOpsEngineer | `mlops` | CI, DVC pipeline, ZenML, Prometheus/Grafana, K8s, docker-compose. |
| CodeGeneration | `codegen` | `train.py`, `infer.py`, `export.py`, `drift_check.py`, Dockerfile, params. Uses local code model (sensitive). |
| Optimizer | `optimize` | `optimize.sh`, `optimization_spec.yaml`. INT8/FP16 quantization, TensorRT/ONNX export decisions. Uses `reasoning` model (paid, not sensitive). |
| Reviewer | `review` | ruff/mypy/bandit + synthetic benchmark. Hard-gates on security + code presence, lint advisory. |
| TestGen | `testing` | `tests/test_tracker.py`, `tests/test_inference.py`, `tests/benchmark.py`. Template-driven, optionally LLM-refined. Uses local code model (sensitive). |
| DocGen | `documentation` | `docs/architecture.md`, `docs/deployment_guide.md`, `docs/api.md`. Uses `drafting` model (paid, not sensitive). |
| SRE | `monitor` | `RUNBOOK.md`, monitoring plan. Drift escalates retraining to PM (never auto). |

### Sign-off Gates (human `interrupt()`)

`intake`, `architecture`, `review`

---

## Key Patterns and Conventions

### Data-Residency Wall

`router.py` is the **single chokepoint** for all model calls. `sensitive=True` can **never** route to a paid tier — it downgrades to `LOCAL_FALLBACK_FOR_SENSITIVE` or raises `DataResidencyViolation`. Code generation and embeddings are always sensitive. Abstract reasoning/architecture may use paid models.

```python
# Always route through these — never call LiteLLM directly from agent code
router.complete(task_class, messages, sensitive=False)
router.embed(texts, sensitive=True)  # embeddings always local
```

### Execution Gates

All real-world side effects are gated by `config.EXECUTION`. Agents never call tools directly — they call gated wrappers:

```python
# Safe to run automatically:
EXECUTION["generate_files"] = True   # write workspace files
EXECUTION["quality_checks"] = True   # ruff/mypy/bandit
EXECUTION["benchmark"]      = True   # synthetic latency probe

# Human runs these — agents emit commands only:
EXECUTION["train"]          = False  # emits: python train.py / dvc repro
EXECUTION["deploy"]         = False  # emits: kubectl apply / docker push
EXECUTION["live_monitor"]   = False  # needs live Prometheus/Evidently
```

### Escalation Contract

Agents **escalate, they don't ask by default**. Three valid escalation kinds:
1. `ambiguity` — PRD field is unclear and a wrong assumption blocks work
2. `metric_tradeoff` — a decision trades off against a PM-owned success metric
3. `conflict` — conflict with another agent's output

The PM **batches** escalations and assumes defensible defaults. Agents use `base.escalate()` — never prompt the user directly.

### State Buckets

`ProjectState` has two artifact buckets:
- `artifacts` — shareable design (architecture, data config, CI manifests)
- `sensitive_artifacts` — client-touching content (generated code, model weights path). Never routes to paid tier.

### Atomic File Writes

`tools.write_file()` always writes to a `.tmp` file then `os.replace()` → final path. Never observe a half-written file in the workspace.

### PM is Supervisor Only

The PM node handles gates and escalations. It does **not** appear on happy-path edges between specialists — specialists sequence directly to the gate node, not through the PM.

---

## Environment and Configuration

All configuration lives in `config.py`. Agents read from config — no hardcoded values in agent code.

| Variable | Default | Purpose |
|---|---|---|
| `CVAE_DRY_RUN` | `"1"` | Stub all LLM calls (deterministic, no API keys needed) |
| `CVAE_AUTO_APPROVE` | `"0"` | Skip all human interrupts (CI / demo mode) |
| `CVAE_WORKSPACE` | `"./workspace"` | Root directory for generated CV projects |
| `CVAE_VECTOR` | `"0"` | Use ChromaDB for knowledge retrieval (requires `pip install chromadb`) |
| `CVAE_CHROMA` | `"./.chroma"` | ChromaDB persistence path |
| `CVAE_LOCAL_BASE` | `"http://localhost:11434/v1"` | Ollama API base URL |
| `CVAE_LOCAL_KEY` | `"not-needed"` | Ollama API key |
| Paid API keys | — | LiteLLM reads `ANTHROPIC_API_KEY` etc. from env. Never commit. |

---

## Important Warnings for Agents

- **Never call LiteLLM / Anthropic SDK directly** from agent code. Always use `router.complete()` or `router.embed()`. Bypassing the router breaks the data-residency wall.
- **Never auto-flip `train`, `deploy`, or `live_monitor` gates** to `True`. These are intentionally off and only a human should enable them on a host with data/GPU/cluster.
- **Never commit `workspace/`** — it contains generated client projects that may include sensitive designs.
- **Never commit `.chroma/`** — vector DB with potentially sensitive indexed content.
- **The `sensitive_artifacts` bucket must never be passed to a paid model.** Use `add_artifact(..., sensitive=True)` for any code or client-touching content.
- **Sign-off gates require human approval.** Do not add `auto_approve` logic to intake, architecture, or review gates without explicit user instruction.

---

## Context Group Lifecycle

Create a new context group when a topic has 3+ durable docs, a single doc exceeds ~800 lines with separable subtopics, or multiple agents repeatedly need only one slice of a large context file.

Use `process/context/knowledge/all-knowledge.md` as a reference example.

---

## Scan Metadata

- Generated: 2026-06-03T00:00:00Z
- HEAD: N/A (no git repo)
- Mode: fresh
- Package manager: pip (requirements.txt)
