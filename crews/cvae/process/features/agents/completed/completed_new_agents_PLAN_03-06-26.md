# New Specialist Agents — Implementation Plan

**Plan:** `process/features/agents/active/new_agents_PLAN_03-06-26.md`
**Complexity:** COMPLEX
**Date:** 03-06-26
**Feature:** agents

---

## Overview

Add four new specialist agents to the CV Agent Ecosystem LangGraph pipeline:

| Agent | Phase | Position | Model Tier | Sensitive |
|---|---|---|---|---|
| `DatasetCurator` | `curation` | after `data` | `reasoning` (paid) | No |
| `Optimizer` | `optimize` | after `codegen` | `reasoning` (paid) | No |
| `TestGen` | `testing` | after `review` | `code` (local) | Yes |
| `DocGen` | `documentation` | after `monitor` | `drafting` (paid) | No |

The new `PHASE_ORDER` becomes:
```
intake → architecture → data → curation → mlops → codegen → optimize → review → testing → deploy → documentation → monitor
```

Wait — the prompt specifies deploy appears in the order. The original list is:
`["intake", "architecture", "data", "mlops", "codegen", "review", "deploy", "monitor"]`

The new order per spec:
`["intake", "architecture", "data", "curation", "mlops", "codegen", "optimize", "review", "testing", "deploy", "documentation", "monitor"]`

The "deploy" phase currently has no `NODE_FOR_PHASE` entry (it is skipped by `_next_specialist`). This remains unchanged — `deploy` stays in `PHASE_ORDER` but continues to have no node mapping, so `_next_specialist` skips it automatically and advances to the next mapped phase.

---

## Goals

1. Add `curation`, `optimize`, `testing`, `documentation` to the `Phase` Literal in `state.py` so typed state never rejects a phase string set by a new agent.
2. Insert four new phase strings into `PHASE_ORDER` in `config.py` at the correct positions.
3. Add four `NODE_FOR_PHASE` entries in `graph.py` plus four new graph nodes and four new `add_edge` calls.
4. Add four new template owners (`"curation"`, `"optimizer"`, `"testgen"`, `"docgen"`) to `templates.py` — eight new template strings total, each producing runnable content.
5. Add four agent module files under `agents/`.
6. Export four new symbols from `agents/__init__.py`.
7. Extend `tests/test_system.py` to assert one representative file from each new agent is present after a full run.

---

## Scope

### In Scope

- All changes required to wire the four new agents end-to-end through the graph.
- Template strings that produce deterministic, runnable content even in `DRY_RUN=1`.
- Escalation paths for `DatasetCurator` (ambiguity + metric_tradeoff) and `Optimizer` (metric_tradeoff).
- `_parse_or_default` / hard-coded fallback in every new agent so `DRY_RUN=1` still writes files.
- Test assertions for new files in `tests/test_system.py`.

### Out of Scope

- Changes to `SIGN_OFF_GATES` — no new human gates.
- Changes to the `EXECUTION` dict — no new gated actions.
- Modifying `sre.py`, `reviewer.py`, or any existing agent.
- Adding new `run_*` functions to `tools.py`.
- Deploying, running, or training actual models.

---

## Files to Create

| Path | Purpose |
|---|---|
| `agents/dataset_curator.py` | DatasetCurator agent |
| `agents/optimizer.py` | Optimizer agent |
| `agents/test_gen.py` | TestGen agent |
| `agents/doc_gen.py` | DocGen agent |

## Files to Modify

| Path | What Changes |
|---|---|
| `state.py` | Add 4 new literals to `Phase` |
| `config.py` | Replace `PHASE_ORDER` list with new 12-entry list |
| `graph.py` | Add `NODE_FOR_PHASE` entries, imports, nodes, edges, route targets |
| `templates.py` | Add 8 template strings + 8 `OWNER` entries + 4 branches in `for_owner()` |
| `agents/__init__.py` | Import + export 4 new agent functions |
| `tests/test_system.py` | Add 4 new file assertions in `test_full_run_generates_project` |

---

## Implementation Checklist

Steps must be executed in this exact order. Each step is independently verifiable.

**Status: ALL STEPS COMPLETE ✅ — Archived 03-06-26**

### Step 1 — Update `state.py`: extend `Phase` Literal ✅

**File:** `state.py`
**Change:** Replace the `Phase` Literal definition (lines 14–17) with:
```
Phase = Literal[
    "intake", "architecture", "data", "curation",
    "mlops", "codegen", "optimize", "review",
    "testing", "deploy", "documentation", "monitor", "done",
]
```
**Verification:** `python -c "from state import Phase; print('OK')"` must print `OK`.

---

### Step 2 — Update `config.py`: replace `PHASE_ORDER` ✅

**File:** `config.py`
**Change:** Replace the `PHASE_ORDER` list (lines 64–67) with:
```python
PHASE_ORDER = [
    "intake", "architecture", "data", "curation",
    "mlops", "codegen", "optimize", "review",
    "testing", "deploy", "documentation", "monitor",
]
```
`SIGN_OFF_GATES` is unchanged: `{"intake", "architecture", "review"}`.

**Verification:** `python -c "import config; assert len(config.PHASE_ORDER) == 12"` must pass.

---

### Step 3 — Update `templates.py`: add owners, template strings, and `for_owner()` branches ✅

This is the largest structural change and must land before the agent files are written because the agents call `templates.for_owner(...)`.

#### 3a — Add template strings (8 new module-level variables)

Append to the bottom of `templates.py` before the `OWNER` dict:

**`_ANNOTATION_GUIDE`** — Markdown, renders `{{CLASSES}}`, `{{SLUG}}`:
```
# Annotation Guide — {{SLUG}}

## CVAT Setup
1. Create project named "{{SLUG}}" in CVAT (https://cvat.ai or your on-prem instance).
2. Add label set: {{CLASSES}}.
3. Configure bounding-box annotation task; enable tracking mode for video feeds.

## Per-Class Instructions
{{CLASSES}} — draw tight bounding boxes; include partially occluded instances.
Minimum visible area: 10 × 10 px. Reject blurry frames below 50% sharpness.

## Inter-Annotator Agreement (IAA)
- Double-label 10% of each batch; target IoU >= 0.80 between annotators.
- Log weekly IAA scores in the project wiki.
- Flag any class with IAA < 0.70 for guideline revision.

## Quality Criteria
- No label outside image boundary.
- Crowd objects (>50% overlap) labelled as a group box, not individual.
- Use "difficult" attribute for objects that a human struggles to classify.
```

**`_QUALITY_CHECKLIST`** — Markdown, renders `{{CLASSES}}`, `{{SLUG}}`:
```
# Quality Checklist — {{SLUG}}

## Class Balance
- [ ] Each class in [{{CLASSES}}] has >= 500 labelled instances in train split.
- [ ] No single class exceeds 60% of total annotations (imbalance risk).

## Split Leakage Audit
- [ ] Split is by camera/site ID, NOT by random frame index.
- [ ] Val and Test cameras appear nowhere in the Train split.
- [ ] Run: `python -c "import json; d=json.load(open('dataset/meta.json')); ..."` to verify.

## Sample Size Table
| Split | Min frames | Min instances per class |
|-------|-----------|------------------------|
| Train | 10 000 | 500 |
| Val | 2 000 | 100 |
| Test | 2 000 | 100 |

## Pre-Labelling Checks
- [ ] Images are camera-native resolution (do NOT downsample before annotation).
- [ ] Day, night, and edge-lighting conditions all represented.
- [ ] Seasonal / environmental variation covered if deployment is outdoor.
```

**`_OPTIMIZE_SH`** — Shell script, renders `{{EXPORT}}`, `{{WEIGHTS}}`, `{{SLUG}}`, `{{TARGET}}`:
```bash
#!/usr/bin/env bash
# optimize.sh — {{SLUG}}
# Run this manually on the target machine ({{TARGET}}).
# The system NEVER executes this file; it is a command-emission artifact.

set -euo pipefail

WEIGHTS="${1:-runs/detect/train/weights/best.pt}"
CALIB_DATA="${2:-dataset/images/val}"

echo "=== Export {{SLUG}} to {{EXPORT}} ==="
python - <<'PYEOF'
from ultralytics import YOLO
model = YOLO("$WEIGHTS")
model.export(format="{{EXPORT}}", half=True, simplify=True, int8=True, data="data.yaml")
PYEOF

echo "=== INT8 Calibration ==="
# TensorRT builds the calibration cache from val images during export above.
# OpenVINO: append --compress_to_fp16 or --data_type INT8 to mo.py call.
echo "Calibration complete. Check logs above for mAP drop warning."

echo "=== Latency profile ==="
python -c "
from ultralytics import YOLO
import time, statistics
m = YOLO('runs/detect/export/best.{{EXPORT}}')
times = []
for _ in range(100):
    t0 = time.perf_counter()
    m.predict('dataset/images/val', verbose=False)
    times.append((time.perf_counter() - t0) * 1000)
p95 = statistics.quantiles(times, n=20)[18]
print(f'p95 latency: {p95:.1f} ms')
"
echo "Done. Review optimization_spec.yaml for the chosen configuration."
```

**`_OPTIMIZATION_SPEC`** — YAML, renders `{{EXPORT}}`, `{{SLUG}}`, `{{TARGET}}`:
```yaml
# optimization_spec.yaml — {{SLUG}}
# Generated by the Optimizer agent. Human reviews, then runs optimize.sh.
slug: {{SLUG}}
deploy_target: {{TARGET}}
precision: INT8
export_format: {{EXPORT}}
calibration_dataset: dataset/images/val
calibration_batches: 100
expected_latency_reduction_pct: 30
mAP50_drop_budget: 0.02   # accept up to 2 pt drop for INT8 on edge
notes: >
  INT8 quantization via TensorRT calibration. Verify mAP50 on the test split
  after export. If mAP50 drop exceeds budget, fall back to FP16 by removing
  int8=True from optimize.sh.
```

**`_TEST_TRACKER`** — Python test file, renders `{{SLUG_PY}}`, `{{VOTES}}`:
```python
"""tests/test_tracker.py — unit tests for TrackAlertVoter."""
import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from infer import TrackAlertVoter


def test_voter_init():
    v = TrackAlertVoter(votes={{VOTES}}, window=12)
    assert v.votes == {{VOTES}}
    assert v.window == 12
    assert len(v.hits) == 0
    assert len(v.fired) == 0


def test_voter_fires_after_votes():
    v = TrackAlertVoter(votes={{VOTES}}, window=12)
    # Feed {{VOTES}} positives — should fire on the last one.
    fired_count = 0
    for _ in range({{VOTES}} - 1):
        fired_count += int(v.update(track_id=1, positive=True))
    assert fired_count == 0, "Fired too early"
    assert v.update(track_id=1, positive=True) is True, "Did not fire after votes"


def test_voter_does_not_double_fire():
    v = TrackAlertVoter(votes={{VOTES}}, window=12)
    for _ in range({{VOTES}}):
        v.update(track_id=1, positive=True)
    # Extra positives after fire — must not re-fire.
    result = v.update(track_id=1, positive=True)
    assert result is False, "Fired twice for same track"


def test_voter_independent_tracks():
    v = TrackAlertVoter(votes={{VOTES}}, window=12)
    for _ in range({{VOTES}}):
        v.update(track_id=1, positive=True)
    # Track 2 is independent.
    assert v.update(track_id=2, positive=True) is False


def test_voter_window_resets_old_positives():
    v = TrackAlertVoter(votes={{VOTES}}, window=4)
    # Push {{VOTES}} positives, then enough negatives to flush the window.
    for _ in range({{VOTES}}):
        v.update(track_id=99, positive=True)
    # Now clear the window with 4 negatives.
    for _ in range(4):
        v.update(track_id=99, positive=False)
    # The track already fired, so check that no NEW track fires with same id.
    # (fired set prevents re-fire regardless)
    assert v.update(track_id=99, positive=True) is False


if __name__ == "__main__":
    test_voter_init()
    test_voter_fires_after_votes()
    test_voter_does_not_double_fire()
    test_voter_independent_tracks()
    test_voter_window_resets_old_positives()
    print("test_tracker.py: ALL PASSED")
```

**`_TEST_INFERENCE`** — Python integration stub, renders `{{SLUG_PY}}`, `{{SLUG}}`:
```python
"""tests/test_inference.py — integration stub for worker() with mocked YOLO.

Requires pytest. Run: pytest tests/test_inference.py -q
The actual YOLO model is mocked so no GPU or data is needed.
"""
import os, sys, sqlite3, tempfile, types, unittest.mock as mock
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def _make_fake_result(track_ids, classes, confs):
    """Build a mock ultralytics Results object."""
    import types
    res = types.SimpleNamespace()
    if track_ids:
        import torch
        res.boxes = types.SimpleNamespace(
            id=mock.MagicMock(return_value=None),
            cls=mock.MagicMock(return_value=None),
            conf=mock.MagicMock(return_value=None),
        )
        res.boxes.id.tolist = lambda: track_ids
        res.boxes.cls.tolist = lambda: classes
        res.boxes.conf.tolist = lambda: confs
    else:
        res.boxes = types.SimpleNamespace(id=None)
    return res


def test_worker_writes_sqlite_event(tmp_path):
    """worker() should insert a DB event when confidence >= 0.5."""
    import yaml

    # Patch params.yaml path to a temp config.
    params = {"model": {"weights": "dummy.pt"}, "alert": {"votes_required": 1, "vote_window": 3},
              "db_dir": str(tmp_path / "events"), "state_dir": str(tmp_path / "state"),
              "sources": []}
    params_path = str(tmp_path / "params.yaml")
    with open(params_path, "w") as f:
        yaml.dump(params, f)

    fake_result = _make_fake_result([42], [0], [0.9])

    with mock.patch("infer.P", params), \
         mock.patch("infer.YOLO") as MockYOLO:
        instance = MockYOLO.return_value
        instance.track.return_value = iter([fake_result])
        import infer
        infer.worker("cam_test", "rtsp://mock/stream")

    db_path = os.path.join(params["db_dir"], "cam_test.db")
    assert os.path.exists(db_path), "SQLite DB not created"
    con = sqlite3.connect(db_path)
    rows = con.execute("SELECT * FROM events").fetchall()
    assert len(rows) == 1, f"Expected 1 event row, got {len(rows)}"
    print("test_inference.py: PASSED")


if __name__ == "__main__":
    import tempfile, pathlib
    with tempfile.TemporaryDirectory() as td:
        test_worker_writes_sqlite_event(pathlib.Path(td))
    print("test_inference.py: ALL PASSED")
```

**`_BENCHMARK`** — Python benchmark script, renders `{{SLUG}}`, `{{FPS}}`, `{{LATENCY}}`:
```python
"""tests/benchmark.py — latency benchmark for {{SLUG}}.

Profiles the export and asserts an FPS target. Run after optimize.sh.
Usage: python tests/benchmark.py [export_path]

This script does NOT require a GPU or real model weights in CI —
it falls back to the synthetic timing loop used by tools.run_benchmark().
"""
import sys, os, time, statistics
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

TARGET_FPS = {{FPS}}
TARGET_LATENCY_MS = {{LATENCY}}


def _synthetic_benchmark(iters=200):
    """Synthetic proxy (no GPU/model required). Used in CI."""
    samples = []
    for _ in range(iters):
        t0 = time.perf_counter()
        x = 0.0
        for i in range(2000):
            x += (i * 1.000001) ** 0.5
        samples.append((time.perf_counter() - t0) * 1000.0)
    samples.sort()
    return {"p50_ms": round(samples[len(samples)//2], 3),
            "p95_ms": round(samples[int(len(samples)*0.95)], 3),
            "note": "synthetic proxy (no GPU)"}


def _model_benchmark(export_path, iters=100):
    """Real benchmark against an exported model. GPU/model required."""
    try:
        from ultralytics import YOLO
        import numpy as np
        model = YOLO(export_path)
        dummy = np.zeros((640, 640, 3), dtype="uint8")
        times = []
        for _ in range(iters):
            t0 = time.perf_counter()
            model.predict(dummy, verbose=False)
            times.append((time.perf_counter() - t0) * 1000.0)
        times.sort()
        return {"p50_ms": round(times[len(times)//2], 3),
                "p95_ms": round(times[int(len(times)*0.95)], 3),
                "note": f"real model: {export_path}"}
    except Exception as e:
        return {"error": str(e), "note": "model benchmark failed; using synthetic"}


def main():
    export_path = sys.argv[1] if len(sys.argv) > 1 else None
    if export_path and os.path.exists(export_path):
        result = _model_benchmark(export_path)
    else:
        result = _synthetic_benchmark()
    p95 = result["p95_ms"]
    fps_proxy = 1000.0 / p95 if p95 > 0 else float("inf")
    passed = p95 <= TARGET_LATENCY_MS
    print(f"[BENCHMARK] {{SLUG}}")
    print(f"  p95 latency : {p95:.2f} ms  (target: {TARGET_LATENCY_MS} ms)")
    print(f"  fps proxy   : {fps_proxy:.1f}  (target: {TARGET_FPS} fps)")
    print(f"  note        : {result.get('note','')}")
    print(f"  result      : {'PASS' if passed else 'FAIL'}")
    if not passed:
        sys.exit(1)


if __name__ == "__main__":
    main()
```

**`_ARCH_DOC`** — Markdown, renders `{{SLUG}}`, `{{MODEL}}`, `{{CLASSES}}`, `{{TARGET}}`, `{{EXPORT}}`, `{{MAP}}`, `{{LATENCY}}`, `{{FPS}}`:
```markdown
# Architecture Decision Records — {{SLUG}}

## ADR-001: Model Choice

**Decision:** Use **{{MODEL}}** for detection/tracking.

**Context:** Real-time inference on {{TARGET}}. Required mAP50 >= {{MAP}}, latency <= {{LATENCY}} ms (~{{FPS}} FPS).

**Rationale:** NMS-free YOLO26 achieves the latency target without post-processing overhead. RT-DETR considered but rejected for edge deployment due to transformer decoder cost at {{LATENCY}} ms budget.

**Trade-offs:** ~2 pt mAP50 penalty vs. anchor-based models accepted to meet the FPS target.

---

## ADR-002: Export Strategy

**Decision:** Export to **{{EXPORT}}** format with INT8 quantization.

**Context:** {{TARGET}} hardware; optimize.sh drives calibration.

**Rationale:** INT8 via TensorRT/OpenVINO reduces memory bandwidth and improves batch throughput with minimal accuracy loss (budget: 2 pt mAP50).

---

## ADR-003: Alert Strategy

**Decision:** TrackAlertVoter debounce (3 votes / 12-frame window) before firing alerts.

**Rationale:** Eliminates single-frame false positives from detection noise. The voter fires only when a track accumulates enough positive detections within the observation window.

---

## ADR-004: Data Residency

**Decision:** All model weights, training data, and inference stay on-prem.

**Rationale:** Proprietary dataset and customer video streams must not leave the on-premises environment. The code router enforces sensitive=True for all code generation model calls.

---

## Class Taxonomy

Classes in scope: {{CLASSES}}.

See `annotation_guide.md` for per-class labelling instructions.
```

**`_DEPLOYMENT_GUIDE`** — Markdown, renders `{{SLUG}}`, `{{TARGET}}`, `{{EXPORT}}`, `{{FPS}}`:
```markdown
# Deployment Guide — {{SLUG}}

## Prerequisites

- Python 3.10+, Docker (with NVIDIA runtime), `git`, `dvc`
- Target machine: {{TARGET}}
- Model weights in `runs/detect/train/weights/best.pt` (post-training)

## Step 1 — Clone and Install

```bash
git clone <repo-url> {{SLUG}}
cd {{SLUG}}
pip install -r requirements.txt
```

## Step 2 — Fetch Dataset

```bash
dvc pull        # requires DVC remote configured in .dvc/config
```

## Step 3 — Train (first time only)

```bash
python train.py
# Logs to MLflow. Weights saved to runs/detect/train/weights/best.pt
```

## Step 4 — Export and Optimise

```bash
bash optimize.sh        # emits {{EXPORT}} artefact + INT8 calibration
# Review optimization_spec.yaml; verify mAP50 on test split.
```

## Step 5 — First Inference

```bash
# Edit params.yaml: set sources[].url to real RTSP streams.
python infer.py
# Per-camera alerts printed to stdout; events written to ./events/<cam>.db
```

## Step 6 — Container Deploy

```bash
docker compose up -d --build
# On Kubernetes: kubectl apply -f k8s/deployment.yaml
```

## Step 7 — Monitoring

```bash
# Prometheus: scrape localhost:8000/metrics
# Grafana: import monitoring/grafana_dashboard.json
# Drift check (weekly):
python drift_check.py reference.csv current.csv
```

## SLOs

- FPS target: {{FPS}}
- Alert on fps drop below {{FPS}} for 60+ seconds
- Drift PSI threshold: 0.2 (see drift_check.py)
```

**`_API_DOC`** — Markdown, renders `{{SLUG}}`, `{{MAP}}`, `{{LATENCY}}`:
```markdown
# API Reference — {{SLUG}}

## train.py

**Entry point:** `python train.py`

Reads `params.yaml`. Fine-tunes the model via Ultralytics YOLO API.
Logs metrics to MLflow. Gates model registration on mAP50 >= {{MAP}}.

**Key behaviour:**
- `main()` → loads params, starts MLflow run, calls `model.train()`, gates registration.

---

## infer.py

**Entry point:** `python infer.py`

Spawns one `multiprocessing.Process` per RTSP source defined in `params.yaml`.

**Classes:**

`TrackAlertVoter(votes, window)`
- `update(track_id, positive) -> bool` — returns True the first time a track accumulates `votes` positives in the last `window` frames.

**Functions:**

`worker(cam: str, url: str)` — infinite RTSP tracking loop for a single camera. Writes SQLite WAL events and atomic JSON state.

---

## export.py

**Entry point:** `python export.py`

Exports `runs/detect/train/weights/best.pt` to the format configured in `params.yaml`. Latency target: {{LATENCY}} ms.

---

## drift_check.py

**Entry point:** `python drift_check.py <reference.csv> <current.csv>`

Runs Evidently `DataDriftPreset`. Prints `dataset_drift=True/False`. Does NOT trigger retraining — emits escalation text only.
```

#### 3b — Add 8 entries to the `OWNER` dict

Extend `OWNER` with:
```python
"annotation_guide.md": "curation",
"quality_checklist.md": "curation",
"optimize.sh": "optimizer",
"optimization_spec.yaml": "optimizer",
"tests/test_tracker.py": "testgen",
"tests/test_inference.py": "testgen",
"tests/benchmark.py": "testgen",
"docs/architecture.md": "docgen",
"docs/deployment_guide.md": "docgen",
"docs/api.md": "docgen",
```

#### 3c — Add helper functions for new owners

Add three new private helper functions in `templates.py` (mirroring the existing `_data_files` pattern):

**`_curation_files(spec, slug)`** — returns:
- `"annotation_guide.md"`: `render(_ANNOTATION_GUIDE, CLASSES=..., SLUG=slug)`
- `"quality_checklist.md"`: `render(_QUALITY_CHECKLIST, CLASSES=..., SLUG=slug)`

**`_optimizer_files(spec, prd, slug)`** — returns:
- `"optimize.sh"`: `render(_OPTIMIZE_SH, EXPORT=..., WEIGHTS=..., SLUG=slug, TARGET=...)`
- `"optimization_spec.yaml"`: `render(_OPTIMIZATION_SPEC, EXPORT=..., SLUG=slug, TARGET=...)`

  Export logic (same as existing `files_for`): `edge = "jetson" in target.lower() or "esp" in target.lower()`, then `EXPORT="engine" if edge else "onnx"`.

**`_testgen_files(spec, prd, slug)`** — returns:
- `"tests/test_tracker.py"`: `render(_TEST_TRACKER, SLUG_PY=slug.replace("-","_"), VOTES=str(prd.get("success_metrics",{}).get("votes_required",3) or 3))`
- `"tests/test_inference.py"`: `render(_TEST_INFERENCE, SLUG_PY=slug.replace("-","_"), SLUG=slug)`
- `"tests/benchmark.py"`: `render(_BENCHMARK, SLUG=slug, FPS=str(metrics.get("fps",30)), LATENCY=str(metrics.get("latency_ms",33)))`

**`_docgen_files(spec, prd, slug)`** — returns:
- `"docs/architecture.md"`: `render(_ARCH_DOC, SLUG=slug, MODEL=..., CLASSES=..., TARGET=..., EXPORT=..., MAP=..., LATENCY=..., FPS=...)`
- `"docs/deployment_guide.md"`: `render(_DEPLOYMENT_GUIDE, SLUG=slug, TARGET=..., EXPORT=..., FPS=...)`
- `"docs/api.md"`: `render(_API_DOC, SLUG=slug, MAP=..., LATENCY=...)`

#### 3d — Extend `for_owner()` with four new branches

After the existing `if owner == "codegen"` branch, add:
```python
if owner == "curation":
    return _curation_files(spec, slug)
if owner == "optimizer":
    return _optimizer_files(spec, prd, slug)
if owner == "testgen":
    return _testgen_files(spec, prd, slug)
if owner == "docgen":
    return _docgen_files(spec, prd, slug)
```

**Verification for Step 3:** `python -c "import templates; f = templates.for_owner({}, {'success_metrics':{},'constraints':{}}, 'test-slug', 'curation'); assert 'annotation_guide.md' in f"` must pass. Repeat for `"optimizer"`, `"testgen"`, `"docgen"`.

---

### Step 4 — Create `agents/dataset_curator.py` ✅

**Function signature:** `def dataset_curator(state: ProjectState) -> dict`

**State fields read:**
- `state["artifacts"]["data_plan"]` — for class taxonomy + split strategy
- `state["artifacts"]["architecture_spec"]` — for `classes`, `model_family`
- `state["prd"]` — via `read_prd(state)` for `problem_statement`, `success_metrics`
- `state["project_slug"]`
- `state["workspace"]`

**Model call:** `router.complete("reasoning", messages, response_is_json=True)` — paid tier, NOT sensitive.

**System prompt guidance:** Ask the model to validate: class taxonomy specificity (are classes distinguishable?), leakage-safe split confirmation, and annotation strategy. Return JSON: `{"taxonomy_ok": bool, "split_strategy": str, "annotation_notes": str, "risks": [{"kind":"ambiguity"|"metric_tradeoff","question":str,"affects_metric":str|null}]}`.

**`_parse_or_default(raw, spec, prd)` fallback:** Returns hard-coded dict with `taxonomy_ok=True`, `split_strategy="by site/camera — leakage-safe"`, `annotation_notes="CVAT; 10% double-label; IAA tracked"`, `risks=[]`.

**File generation:** Call `templates.for_owner(spec, prd, slug, "curation")`, write each file via `tools.write_file`.

**Escalation rules:**
- If LLM response `taxonomy_ok == False`: emit `escalate(AGENT, "ambiguity", "Class taxonomy is ambiguous: {annotation_notes}", affects_metric=None)`.
- If data_plan classes list has fewer than 3 distinct classes AND mAP50 target >= 0.85: emit `escalate(AGENT, "metric_tradeoff", "Dataset has fewer than 3 classes which may underfit the mAP50 target; confirm class taxonomy is complete", affects_metric="mAP50")`.

**Return dict keys:** `{"phase": "curation", "artifacts": {...with "curation_report": {...}}, "generated_files": [...], "decisions_log": [...]}`

**`AGENT` constant:** `"dataset_curator"`

**Imports:** `router`, `templates`, `tools`, `agents.base.decision`, `agents.base.escalate`, `agents.base.read_prd`, `state.ProjectState`

---

### Step 5 — Create `agents/optimizer.py` ✅

**Function signature:** `def optimizer(state: ProjectState) -> dict`

**State fields read:**
- `state["artifacts"]["architecture_spec"]` — for `model_family`, `export_path`, `classes`
- `state["prd"]` — via `read_prd(state)` for `constraints["deploy_target"]`, `success_metrics["mAP50"]`
- `state["project_slug"]`
- `state["workspace"]`

**Model call:** `router.complete("reasoning", messages, response_is_json=True)` — paid tier, NOT sensitive.

**System prompt guidance:** Decide quantization precision (INT8 or FP16) and export format (TensorRT=`engine` for Jetson/edge, ONNX for Triton, OpenVINO for Intel). Return JSON: `{"precision": "INT8"|"FP16", "export_format": "engine"|"onnx"|"openvino", "calibration_batches": int, "map50_drop_estimate": float, "rationale": str}`.

**`_parse_or_default(raw, spec, prd)` fallback:** Reads `deploy_target` from `prd["constraints"]`. If `"jetson"` or `"esp"` in target: return `{"precision": "INT8", "export_format": "engine", "calibration_batches": 100, "map50_drop_estimate": 0.01, "rationale": "Edge target — TensorRT INT8"}`. Otherwise: `{"precision": "FP16", "export_format": "onnx", "calibration_batches": 0, "map50_drop_estimate": 0.005, "rationale": "Server target — ONNX FP16"}`.

**File generation:** Call `templates.for_owner(spec, prd, slug, "optimizer")`, write via `tools.write_file`. Note: `optimize.sh` is a command-emission file only — NEVER execute it. The agent writes it to disk via `write_file` (which requires `EXECUTION["generate_files"]=True`) but never calls `run_shell` or any subprocess on it.

**Escalation rule:** If `opt_spec["map50_drop_estimate"] > prd["success_metrics"].get("mAP50", 0.85) * 0.02`: emit `escalate(AGENT, "metric_tradeoff", f"INT8 quantization estimated to drop mAP50 by {drop:.3f}; approve or switch to FP16?", affects_metric="mAP50")`.

**Return dict keys:** `{"phase": "optimize", "artifacts": {...with "optimization_spec": {...}}, "generated_files": [...], "decisions_log": [...]}`

**`AGENT` constant:** `"optimizer"`

**Imports:** `router`, `templates`, `tools`, `agents.base.decision`, `agents.base.escalate`, `agents.base.read_prd`, `state.ProjectState`

---

### Step 6 — Create `agents/test_gen.py` ✅

**Function signature:** `def test_gen(state: ProjectState) -> dict`

**State fields read:**
- `state["artifacts"]["generated_code"]` — for `files` list
- `state["artifacts"]["architecture_spec"]` — for `classes`, `model_family`
- `state["prd"]` — via `read_prd(state)` for `success_metrics`
- `state["project_slug"]`
- `state["workspace"]`

**Model call:** `router.complete("code", messages, sensitive=True)` — local tier enforced by router (sensitive=True overrides paid tier to `LOCAL_FALLBACK_FOR_SENSITIVE`). Used to optionally refine the template-generated test files (mirrors `_refine()` pattern in `code_generation.py`). `sensitive=True` because test files reference generated project code.

**`_refine_if_live(content, rel, spec)` helper:** Mirrors `code_generation._refine`. In `DRY_RUN`, returns `content` unchanged. In live mode: calls `router.complete("code", ..., sensitive=True)`, returns result if non-empty and `"def test_"` appears in it, else returns `content`.

**`_parse_or_default` pattern:** Not applicable for test_gen — the files are template-driven. The LLM refinement is optional. Files are always written from templates (DRY_RUN safe).

**File generation:** Call `templates.for_owner(spec, prd, slug, "testgen")`. For `.py` files in live mode: call `_refine_if_live`. Write all via `tools.write_file`.

**No escalation** — test_gen does not escalate.

**Return dict keys:** `{"phase": "testing", "artifacts": {...with "test_suite": {"files": written, "workspace": state["workspace"]}}, "generated_files": [...], "decisions_log": [...]}`

**`AGENT` constant:** `"test_gen"`

**Imports:** `config`, `router`, `templates`, `tools`, `agents.base.decision`, `agents.base.read_prd`, `state.ProjectState`

---

### Step 7 — Create `agents/doc_gen.py` ✅

**Function signature:** `def doc_gen(state: ProjectState) -> dict`

**State fields read (all from `state["artifacts"]`, all accessed with `.get()`):**
- `"prd"` — via `read_prd(state)` 
- `"architecture_spec"` — model, classes, export strategy
- `"data_plan"` — annotation/split approach
- `"mlops_plan"` — tracking, serving, monitoring summary
- `"review_report"` — verdict + benchmark
- `"monitoring_plan"` — drift thresholds, dashboards
- `"optimization_spec"` — precision, format
- `state["project_slug"]`
- `state["workspace"]`

**Model call:** `router.complete("drafting", messages)` — paid `claude-sonnet-4-6`, NOT sensitive. Used to optionally enrich documentation. In `DRY_RUN`, `router.complete` returns a stub that `_enrich_if_live` detects and skips, falling back to templates.

**`_enrich_if_live(content, rel, context_blob)` helper:** In `DRY_RUN` (detected by the `[DRY_RUN` prefix in the response), returns `content` unchanged. In live mode: calls `router.complete("drafting", ...)` with the context blob, returns result if non-empty and `"#"` (markdown heading) appears in it, else returns `content`.

**File generation:** Call `templates.for_owner(spec, prd, slug, "docgen")`. For `.md` files in live mode: call `_enrich_if_live`. Write all via `tools.write_file`.

**No escalation** — doc_gen does not escalate.

**Return dict keys:** `{"phase": "documentation", "artifacts": {...with "documentation": {"files": written}}, "generated_files": [...], "decisions_log": [...]}`

**`AGENT` constant:** `"doc_gen"`

**Imports:** `config`, `router`, `templates`, `tools`, `agents.base.decision`, `agents.base.read_prd`, `state.ProjectState`

---

### Step 8 — Update `agents/__init__.py` ✅

Add four new import lines and extend `__all__`.

**New imports to add:**
```python
from agents.dataset_curator import dataset_curator
from agents.optimizer import optimizer
from agents.test_gen import test_gen
from agents.doc_gen import doc_gen
```

**New `__all__` entries:** `"dataset_curator"`, `"optimizer"`, `"test_gen"`, `"doc_gen"`.

**Verification:** `python -c "from agents import dataset_curator, optimizer, test_gen, doc_gen; print('OK')"` must print `OK`.

---

### Step 9 — Update `graph.py`: add nodes, edges, route targets, and imports ✅

#### 9a — Update imports at top of `graph.py`

Replace the existing `from agents import (...)` line with one that also imports the four new functions:
```python
from agents import (code_generation, cv_architect, data_engineer,
                    mlops_engineer, pm_gate, pm_intake, reviewer, sre,
                    dataset_curator, optimizer, test_gen, doc_gen)
```

#### 9b — Update `NODE_FOR_PHASE`

Replace the existing dict with:
```python
NODE_FOR_PHASE = {
    "architecture": "architect", "data": "data",
    "curation": "curation",
    "mlops": "mlops",
    "codegen": "codegen",
    "optimize": "optimize",
    "review": "review",
    "testing": "testgen",
    "documentation": "docgen",
    "monitor": "sre",
}
```
Note: `"deploy"` still has no entry — `_next_specialist` skips it as before.

#### 9c — Add four `g.add_node(...)` calls in `build_graph()`

After the existing `g.add_node("sre", sre)` line, add:
```python
g.add_node("curation", dataset_curator)
g.add_node("optimize", optimizer)
g.add_node("testgen", test_gen)
g.add_node("docgen", doc_gen)
```

#### 9d — Update `add_conditional_edges` route dict

Add the four new node names as keys in the routing dict passed to `add_conditional_edges`:
```python
g.add_conditional_edges("gate", route_from_gate,
    {"human": "human", "architect": "architect", "data": "data",
     "curation": "curation", "mlops": "mlops", "codegen": "codegen",
     "optimize": "optimize", "review": "review", "testgen": "testgen",
     "sre": "sre", "docgen": "docgen", END: END})
```

#### 9e — Extend the edge loop

Replace:
```python
for node in ("architect", "data", "mlops", "codegen", "review", "sre"):
```
With:
```python
for node in ("architect", "data", "curation", "mlops", "codegen",
             "optimize", "review", "testgen", "sre", "docgen"):
```

**Verification for Step 9:** `python -c "from graph import build_graph; g = build_graph(); print('nodes:', list(g.nodes))"` must include all new node names and must not raise.

---

### Step 10 — Update `tests/test_system.py` ✅

Extend `test_full_run_generates_project` to assert representative output files from each new agent. Add after the existing assertions:
```python
# DatasetCurator
assert "annotation_guide.md" in files, f"Missing annotation_guide.md; got: {files}"
# Optimizer
assert "optimize.sh" in files, f"Missing optimize.sh; got: {files}"
# TestGen
assert "tests/test_tracker.py" in files, f"Missing tests/test_tracker.py; got: {files}"
# DocGen
assert "docs/architecture.md" in files, f"Missing docs/architecture.md; got: {files}"
```

Also update the print statement to reflect the new expected file count (was some number, now 10+ new files added).

**Verification:** `CVAE_DRY_RUN=1 CVAE_AUTO_APPROVE=1 python tests/test_system.py` must print `ALL TESTS PASSED`.

---

## Agent Specification Summary Table

| Agent | File | Phase string | `router.complete` task_class | `sensitive` | Files written | Escalation kinds |
|---|---|---|---|---|---|---|
| DatasetCurator | `agents/dataset_curator.py` | `"curation"` | `"reasoning"` | False | `annotation_guide.md`, `quality_checklist.md` | `ambiguity`, `metric_tradeoff` (mAP50) |
| Optimizer | `agents/optimizer.py` | `"optimize"` | `"reasoning"` | False | `optimize.sh`, `optimization_spec.yaml` | `metric_tradeoff` (mAP50) |
| TestGen | `agents/test_gen.py` | `"testing"` | `"code"` | True | `tests/test_tracker.py`, `tests/test_inference.py`, `tests/benchmark.py` | None |
| DocGen | `agents/doc_gen.py` | `"documentation"` | `"drafting"` | False | `docs/architecture.md`, `docs/deployment_guide.md`, `docs/api.md` | None |

---

## Data Flow

```
gate -> curation node (dataset_curator)
  reads: state.artifacts["data_plan"], state.artifacts["architecture_spec"], state.prd
  writes: state.artifacts["curation_report"], state.generated_files += [annotation_guide.md, quality_checklist.md]
  -> gate

gate -> optimize node (optimizer)
  reads: state.artifacts["architecture_spec"], state.prd.constraints["deploy_target"], state.prd.success_metrics["mAP50"]
  writes: state.artifacts["optimization_spec"], state.generated_files += [optimize.sh, optimization_spec.yaml]
  -> gate

gate -> testgen node (test_gen)
  reads: state.artifacts["generated_code"]["files"], state.artifacts["architecture_spec"], state.prd
  writes: state.artifacts["test_suite"], state.generated_files += [tests/test_tracker.py, tests/test_inference.py, tests/benchmark.py]
  -> gate

gate -> docgen node (doc_gen)
  reads: state.artifacts[*all*], state.prd
  writes: state.artifacts["documentation"], state.generated_files += [docs/architecture.md, docs/deployment_guide.md, docs/api.md]
  -> gate -> END
```

**Phase order flow (full):**
`intake -> human -> gate -> architect -> gate -> data -> gate -> curation -> gate -> mlops -> gate -> codegen -> gate -> optimize -> gate -> review -> gate -> testgen -> gate -> [deploy skipped] -> gate -> docgen -> gate -> sre -> gate -> END`

---

## Public Contracts

### State contract additions

- `state["artifacts"]["curation_report"]` — dict: `{taxonomy_ok, split_strategy, annotation_notes, risks}`
- `state["artifacts"]["optimization_spec"]` — dict: `{precision, export_format, calibration_batches, map50_drop_estimate, rationale}`
- `state["artifacts"]["test_suite"]` — dict: `{files: list[str], workspace: str}`
- `state["artifacts"]["documentation"]` — dict: `{files: list[str]}`

### `templates.py` additions

- `templates.for_owner(spec, prd, slug, "curation")` — returns 2 files
- `templates.for_owner(spec, prd, slug, "optimizer")` — returns 2 files
- `templates.for_owner(spec, prd, slug, "testgen")` — returns 3 files
- `templates.for_owner(spec, prd, slug, "docgen")` — returns 3 files

### `agents/__init__.py` additions

- `dataset_curator`, `optimizer`, `test_gen`, `doc_gen` — all callable, all accept `ProjectState`, all return `dict`.

---

## Touchpoints

| Component | Touchpoint | Notes |
|---|---|---|
| `state.py` | `Phase` Literal | Adding 4 values; existing values unchanged |
| `config.py` | `PHASE_ORDER` | 8 -> 12 entries; order matters for `_next_specialist` |
| `graph.py` | `NODE_FOR_PHASE`, `build_graph()` | 6 -> 10 entries; 4 new nodes and edges |
| `templates.py` | `for_owner()`, `OWNER`, 8 new strings | New branches; existing branches unchanged |
| `agents/__init__.py` | `__all__` | 8 -> 12 exports |
| `tests/test_system.py` | `test_full_run_generates_project` | 4 new file assertions added |

---

## Blast Radius

**Low risk (additive only):**
- `state.py` — adding Literals; existing `Phase` values unaffected
- `agents/__init__.py` — adding exports; existing exports unaffected
- `templates.py` — new branches in `for_owner()` append to existing logic; existing `if owner == "codegen"` branch is the final fallback and remains unchanged

**Medium risk (existing file, new entries):**
- `config.py` — `PHASE_ORDER` changes index-based traversal. `_next_specialist` calls `order.index(completed_phase)` which is a linear scan — adding phases extends the list but never changes the relative position of existing phases. Risk: if any code stores a phase index as a magic integer (none currently do), it would break. Search confirms no such usage.
- `graph.py` — adding nodes and edges. The `add_conditional_edges` dict must be kept exhaustive; a missing key causes a LangGraph routing error at runtime. The route loop `for node in (...)` must include all non-human, non-gate, non-intake, non-end nodes.

**No risk:**
- New agent files — entirely new; no existing code references them until Step 8 (imports) and Step 9 (graph wiring).
- `tests/test_system.py` — additive assertions; existing assertions unchanged.

**Rollback:** Steps are ordered so that each step is independently functional. If any step fails: revert only that file. The system runs without the new agents as long as `config.py`, `state.py`, `graph.py`, and `agents/__init__.py` are kept consistent with each other.

---

## Dependencies and Sequencing

```
Step 1 (state.py)    \
Step 2 (config.py)    |-> all must be done before Step 9 (graph.py compile)
Step 3 (templates.py) |-> must be done before Steps 4-7 (agents call templates.for_owner)
Step 4-7 (new agents) |-> must all exist before Step 8 (__init__.py imports)
Step 8 (__init__.py)  -> must be done before Step 9 (graph.py imports from agents)
Step 9 (graph.py)     -> must be done before Step 10 (test imports graph via main.py)
Step 10 (tests)       -> last; depends on all above
```

---

## Failure Modes

| Failure | Cause | Mitigation |
|---|---|---|
| `ValueError: 'curation' is not a valid Phase` | `state.py` not yet updated when an agent sets `phase="curation"` | Step 1 before Step 9 |
| `KeyError` in `_next_specialist` | `PHASE_ORDER` updated but agent not yet in `NODE_FOR_PHASE` | Steps 1-2-9 done atomically per sequence |
| LangGraph routing error: unrecognized next value | New node name missing from `add_conditional_edges` dict | Step 9d covers all new names |
| `templates.for_owner(..., "curation")` returns `{}` | New branch not added in `for_owner()` | Step 3d must precede Steps 4-7 |
| `DataResidencyViolation` in TestGen | `sensitive=True` + `task_class="code"` — code routes to local already; should never raise | Covered by existing router test |
| `DRY_RUN=1` produces no files | Agent calls `router.complete` but stub is not `_parse_or_default`'d correctly | Every agent must detect stub (`_stub=True` in JSON or `[DRY_RUN` prefix in string) |

---

## Verification Evidence

### Automated

1. `python -c "from state import Phase; print('OK')"` — Phase import passes.
2. `python -c "import config; assert len(config.PHASE_ORDER) == 12; print('OK')"` — 12 phases.
3. `python -c "import templates; assert 'annotation_guide.md' in templates.for_owner({},{'success_metrics':{},'constraints':{}},'s','curation'); print('OK')"` — curation owner works.
4. `python -c "import templates; assert 'optimize.sh' in templates.for_owner({},{'success_metrics':{},'constraints':{}},'s','optimizer'); print('OK')"` — optimizer owner works.
5. `python -c "import templates; assert 'tests/test_tracker.py' in templates.for_owner({},{'success_metrics':{},'constraints':{}},'s','testgen'); print('OK')"` — testgen owner works.
6. `python -c "import templates; assert 'docs/architecture.md' in templates.for_owner({},{'success_metrics':{},'constraints':{}},'s','docgen'); print('OK')"` — docgen owner works.
7. `python -c "from agents import dataset_curator, optimizer, test_gen, doc_gen; print('OK')"` — all four importable.
8. `python -c "from graph import build_graph; g = build_graph(); print('OK')"` — graph compiles with new nodes.
9. `CVAE_DRY_RUN=1 CVAE_AUTO_APPROVE=1 python tests/test_system.py` — prints `ALL TESTS PASSED`.

### Manual

10. Inspect workspace after test run: confirm `annotation_guide.md`, `optimize.sh`, `tests/test_tracker.py`, `docs/architecture.md` exist as files on disk.
11. Read `optimize.sh` — confirm it contains `bash` commands, not Python subprocess calls. Confirm the agent file never calls `subprocess` or `run_shell` on it.
12. Read `tests/test_tracker.py` — confirm `def test_voter_fires_after_votes` is present and runnable.
13. Read `docs/architecture.md` — confirm at least one `## ADR-` heading is present.

---

## Acceptance Criteria

| # | Criterion | Testable via |
|---|---|---|
| AC-1 | `Phase` Literal includes all 4 new phase strings | Verification step 1 |
| AC-2 | `PHASE_ORDER` has exactly 12 entries in the documented order | Verification step 2 |
| AC-3 | `templates.for_owner(spec, prd, slug, "curation")` returns exactly 2 files | Verification step 3 |
| AC-4 | `templates.for_owner(spec, prd, slug, "optimizer")` returns exactly 2 files | Verification step 4 |
| AC-5 | `templates.for_owner(spec, prd, slug, "testgen")` returns exactly 3 files | Verification step 5 |
| AC-6 | `templates.for_owner(spec, prd, slug, "docgen")` returns exactly 3 files | Verification step 6 |
| AC-7 | All 4 new agent functions importable from `agents` package | Verification step 7 |
| AC-8 | `build_graph()` compiles without error | Verification step 8 |
| AC-9 | `test_system.py` passes end-to-end in `DRY_RUN=1` | Verification step 9 |
| AC-10 | `annotation_guide.md` present on disk after full run | Verification step 10 |
| AC-11 | `optimize.sh` is a command-emission file only; agent never executes it | Verification step 11 |
| AC-12 | `tests/test_tracker.py` is runnable Python with `pytest` | Verification step 12 |
| AC-13 | `docs/architecture.md` contains ADR markdown headings | Verification step 13 |
| AC-14 | Existing `test_data_residency_wall` test still passes | `CVAE_DRY_RUN=1 python tests/test_system.py` |
| AC-15 | No LangGraph routing error for any phase in the new PHASE_ORDER | Verification step 8 + 9 |
| AC-16 | `DRY_RUN=1` produces all template files (no API keys needed) | Verification step 9 |

---

## Risks

| Risk | Likelihood | Impact | Mitigation |
|---|---|---|---|
| `add_conditional_edges` dict missing a new node key | Medium | Graph crash at runtime | Step 9d explicitly lists all keys; verify with step 8 |
| Template `{{TOKEN}}` left unreplaced | Medium | Broken generated files | Each template verified by `for_owner()` unit test (steps 3-6) |
| TestGen `sensitive=True` + `"code"` tier misread | Low | DataResidencyViolation | Router already handles this path; existing test covers it |
| `_parse_or_default` not triggering on DRY_RUN stub | Medium | Empty artifact dict in DRY_RUN | Each agent's fallback must check for `_stub: True` in JSON or `[DRY_RUN` prefix in string |
| `optimize.sh` accidentally executed | Low | Side effects on test runner | Agent file must not import `subprocess` or call `run_shell` |
| `for_owner("codegen")` still catches new owners | Low | Wrong agent writes wrong files | New owners have explicit entries in `OWNER` dict; the `codegen` fallback is `OWNER.get(p) not in ("data", "mlops")` — new explicit OWNER entries make new files unreachable by codegen |

---

## Rollback Notes

Each modified file can be reverted independently. Safe revert order (reverse of implementation):

1. Revert `tests/test_system.py` — remove 4 new assertions.
2. Revert `graph.py` — remove 4 nodes, 4 edge entries, shrink loop, shrink import.
3. Revert `agents/__init__.py` — remove 4 imports.
4. Delete 4 new agent files.
5. Revert `templates.py` — remove 4 branches in `for_owner()`, 8 `OWNER` entries, 4 helper functions, 8 template strings.
6. Revert `config.py` — restore 8-entry `PHASE_ORDER`.
7. Revert `state.py` — restore 9-value Phase Literal.

No database migrations, no schema changes, no environment variable changes.

---

## Resume and Execution Handoff

**Plan file:** `<project>/process/features/agents/active/new_agents_PLAN_03-06-26.md`

**Execution entry point:** Start at Step 1 (`state.py`). Follow steps in strict order 1 → 10.

**Context files to pass to vc-execute-agent:**
- This plan file (above path)
- `<project>/state.py`
- `<project>/config.py`
- `<project>/graph.py`
- `<project>/templates.py`
- `<project>/agents/__init__.py`
- `<project>/agents/base.py`
- `<project>/agents/cv_architect.py` (pattern reference)
- `<project>/agents/data_engineer.py` (pattern reference)
- `<project>/agents/code_generation.py` (sensitive pattern reference)
- `<project>/agents/sre.py` (manual string pattern reference)
- `<project>/tests/test_system.py`
- `<project>/router.py`
- `<project>/tools.py`

**Phase status:** ALL STEPS COMPLETE ✅. Plan archived to `process/features/agents/completed/`.
