# Feature: agents/

## Scope

The specialist agent modules in `agents/`. Each agent is a Python function that reads from `ProjectState`, calls `router.complete()`, produces artifacts or escalations, and returns a state delta.

## Current Agents (11)

| Module | Phase | Sensitive artifacts? |
|---|---|---|
| `agents/product_manager.py` | `intake` (intake + gate) | No — PRD is shareable design |
| `agents/cv_architect.py` | `architecture` | No — architecture decisions are shareable |
| `agents/data_engineer.py` | `data` | No — data.yaml and data card are shareable |
| `agents/dataset_curator.py` | `curation` | No — annotation guide and quality checklist are shareable |
| `agents/mlops_engineer.py` | `mlops` | No — CI/DVC manifests are shareable |
| `agents/code_generation.py` | `codegen` | **Yes** — generated code goes to `sensitive_artifacts` |
| `agents/optimizer.py` | `optimize` | No — optimize.sh and spec are shareable design decisions |
| `agents/reviewer.py` | `review` | No — review report is shareable |
| `agents/test_gen.py` | `testing` | **Yes** — test files reference generated project code (`sensitive=True` for model calls) |
| `agents/doc_gen.py` | `documentation` | No — docs are shareable |
| `agents/sre.py` | `monitor` | No — RUNBOOK.md is shareable |
| `agents/base.py` | (shared helpers) | — |

## Key Files

- `agents/base.py` — `read_prd()`, `escalate()`, `decision()`, `add_artifact()` — shared contract
- `agents/__init__.py` — exports all agent functions (update when adding new agents)
- `config.py` — `PHASE_ORDER` and `SIGN_OFF_GATES` (update when adding phases)
- `graph.py` — `NODE_FOR_PHASE` mapping (update when adding phases)

## Conventions

- Agent functions must match signature: `def agent_name(state: ProjectState) -> dict`
- Use `base.escalate()` for escalations — never prompt the user directly
- Use `base.add_artifact(state, key, value, sensitive=True/False)` for output
- Always route model calls through `router.complete(task_class, messages, sensitive=...)`
- Code generation and any client-touching content → `sensitive=True`
