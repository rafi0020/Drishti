# CV Agent Ecosystem — Tests Context

## Quick Decision Guide

This project uses **plain pytest / Python unittest** via a single test file. There is no test runner config file — run tests directly with Python or pytest.

| Runner | When to use |
|---|---|
| `python tests/test_system.py` | Full suite: data-wall + end-to-end run + file checks |
| `pytest tests/` | Same suite via pytest (if installed) |

Always set `CVAE_AUTO_APPROVE=1` and `CVAE_DRY_RUN=1` (default) for test runs. The end-to-end test will attempt a full graph run with stubbed LLM calls.

---

## Test Commands

```bash
# Standard run (dry mode, auto-approve, no API keys needed)
CVAE_AUTO_APPROVE=1 python tests/test_system.py

# With pytest
CVAE_AUTO_APPROVE=1 pytest tests/ -v

# With real models (requires Ollama + API keys, slow)
CVAE_DRY_RUN=0 CVAE_AUTO_APPROVE=1 python tests/test_system.py
```

---

## What the Test Suite Covers

`tests/test_system.py` runs three test categories:

| Category | What it checks |
|---|---|
| **Data-wall** | `router.complete()` with `sensitive=True` never routes to a paid tier; raises `DataResidencyViolation` if attempted |
| **Full end-to-end run** | Graph runs from intake through monitor phase (all 11 agents) with stubbed LLM calls; state transitions complete without error |
| **File existence checks** | After a dry run, verifies the expected output files exist under `workspace/<slug>/` |

### Expected output files checked by `test_full_run_generates_project`

Core (CodeGeneration): `train.py`, `infer.py`, `export.py`, `drift_check.py`, `Dockerfile`

DatasetCurator: `annotation_guide.md`, `quality_checklist.md`

Optimizer: `optimize.sh`, `optimization_spec.yaml`

TestGen: `tests/test_tracker.py`, `tests/test_inference.py`, `tests/benchmark.py`

DocGen: `docs/architecture.md`, `docs/deployment_guide.md`, `docs/api.md`

---

## Debugging Quick Reference

| Problem | Fix |
|---|---|
| `DataResidencyViolation` in tests | A sensitive task was routed to a paid model — check `config.MODEL_ROUTES` and `router._resolve()` |
| `__interrupt__` never resolves in test | Ensure `CVAE_AUTO_APPROVE=1` is set |
| Missing workspace files after run | Check `config.EXECUTION["generate_files"]` is `True`; check `tools.write_file()` gate |
| LiteLLM import errors | Run `pip install -r requirements.txt` |
| ChromaDB errors | Either `pip install chromadb` or ensure `CVAE_VECTOR=0` |

---

## Known Gaps

- No unit tests for individual agent functions (cv_architect, data_engineer, dataset_curator, optimizer, test_gen, doc_gen, etc.)
- No tests for the knowledge retrieval path with `CVAE_VECTOR=1`
- No performance / latency tests for the graph execution
- The TestGen agent generates test suites for the *produced* CV project (inside `workspace/<slug>/tests/`), not for this codebase itself. Those generated tests are runnable with `pytest` inside the workspace directory.
