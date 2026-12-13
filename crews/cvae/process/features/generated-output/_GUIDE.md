# Feature: generated-output/

## Scope

The output generation system: `templates.py`, `tools.py`, and `workspace/`. This is what makes the CV Agent Ecosystem produce "directly deployable" output — a complete, runnable Ultralytics project.

## Key Files

| File | Responsibility |
|---|---|
| `templates.py` | Renders the full CV project structure — per-agent file ownership, Jinja-style templates for train.py, infer.py, export.py, drift_check.py, Dockerfile, params.yaml, etc. |
| `tools.py` | Execution layer — `write_file()`, `run_quality()`, `run_benchmark()`, `run_shell()`. All gated by `config.EXECUTION`. |
| `workspace/<slug>/` | Generated output directory. One folder per run. Never committed. |

## Generated Project Structure (inside `workspace/<slug>/`)

A complete Ultralytics project:

```
workspace/<slug>/
├── train.py          # Training script (CodeGeneration agent)
├── infer.py          # Inference script with TrackAlertVoter + per-camera SQLite WAL
├── export.py         # Model export (ONNX, TensorRT, etc.)
├── drift_check.py    # Data drift detection
├── Dockerfile        # Container build
├── params.yaml       # DVC parameters
├── data.yaml         # Dataset config (DataEngineer agent)
├── dvc.yaml          # DVC pipeline (MLOpsEngineer agent)
├── docker-compose.yml
├── k8s/              # Kubernetes manifests (MLOpsEngineer)
├── ci/               # CI pipeline configs (MLOpsEngineer)
└── RUNBOOK.md        # Operations runbook (SRE agent)
```

## Execution Gates

`tools.py` wraps every side effect in a gate check:

```python
config.EXECUTION["generate_files"] = True   # write_file() is active
config.EXECUTION["quality_checks"] = True   # run_quality() is active
config.EXECUTION["benchmark"]      = True   # run_benchmark() is active
```

`train`, `deploy`, `live_monitor` are permanently `False` — agents emit the commands, humans run them.

## Adding New Generated Files

1. Add the template to `templates.py` with the appropriate agent ownership comment
2. Call `tools.write_file(workspace, "filename.py", rendered_content)` from the owning agent
3. Update `tests/test_system.py` file existence checks

## Quality Checks

`tools.run_quality(workspace)` runs `ruff`, `mypy`, and `bandit` on the generated code if installed. The Reviewer agent calls this and hard-gates on bandit security findings and missing code.
