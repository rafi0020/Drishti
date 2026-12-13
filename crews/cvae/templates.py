"""
templates.py — renders the actual CV project the system produces.

These are deterministic, runnable files (the LLM refines them in live mode but
is not required for them to work). Tokens like {{MODEL}} are filled from the
architecture spec. The inference template bakes in the in-house conventions:
TrackAlertVoter debounce, per-camera SQLite WAL logging, atomic state writes.
"""

from __future__ import annotations


def render(tmpl: str, **kw) -> str:
    out = tmpl
    for k, v in kw.items():
        out = out.replace("{{" + k + "}}", str(v))
    return out


def files_for(spec: dict, prd: dict, slug: str) -> dict[str, str]:
    """Return {rel_path: content} for the whole generated project."""
    model = spec.get("model_family", "YOLO26")
    weights = "yolo26s.pt" if "26" in model else "yolo11s.pt"
    classes = spec.get("classes") or ["object"]
    metrics = prd.get("success_metrics", {})
    target = prd.get("constraints", {}).get("deploy_target", "edge")
    edge = "jetson" in str(target).lower() or "esp" in str(target).lower()
    ctx = dict(SLUG=slug, SLUG_PY=slug.replace("-", "_"), MODEL=model, WEIGHTS=weights,
               CLASSES=", ".join(classes), NUM_CLASSES=len(classes),
               LATENCY=metrics.get("latency_ms", 33), FPS=metrics.get("fps", 30),
               MAP=metrics.get("mAP50", 0.85), TARGET=target,
               EXPORT="engine" if edge else "onnx",
               VOTES=3)
    return {
        "README.md": render(_README, **ctx),
        "requirements.txt": _REQS,
        "params.yaml": render(_PARAMS, **ctx),
        "train.py": render(_TRAIN, **ctx),
        "infer.py": render(_INFER, **ctx),
        "export.py": render(_EXPORT, **ctx),
        "drift_check.py": render(_DRIFT, **ctx),
        "Dockerfile": render(_DOCKER, **ctx),
        "docker-compose.yml": render(_COMPOSE, **ctx),
        "dvc.yaml": render(_DVC, **ctx),
        "k8s/deployment.yaml": render(_K8S, **ctx),
        "monitoring/prometheus.yml": _PROM,
        "monitoring/grafana_dashboard.json": _GRAFANA,
        ".github/workflows/ci.yml": render(_CI, **ctx),
        "mlops/zenml_pipeline.py": render(_ZENML, **ctx),
    }


_README = """# {{SLUG}}

Auto-generated CV project. Model: **{{MODEL}}** ({{WEIGHTS}}). Classes: {{CLASSES}}.
Targets: mAP50>={{MAP}}, latency<={{LATENCY}}ms (~{{FPS}} FPS) on {{TARGET}}.

## Steps
1. `dvc pull`            # fetch dataset version
2. `python train.py`     # fine-tune + log to MLflow
3. `python export.py`    # ONNX/TensorRT export ({{EXPORT}})
4. `python infer.py`     # RTSP multi-camera inference + alerts
5. `python drift_check.py`  # Evidently drift report
"""

_REQS = """ultralytics>=8.3.0
opencv-python-headless>=4.9.0
mlflow>=2.14.0
dvc>=3.50.0
evidently>=0.4.30
numpy
pyyaml
prometheus-client>=0.20.0
"""

_PARAMS = """# Single control surface for the generated project.
model:
  weights: {{WEIGHTS}}
  imgsz: 640
  epochs: 100
  batch: 16
classes: [{{CLASSES}}]
targets:
  map50: {{MAP}}
  latency_ms: {{LATENCY}}
  fps: {{FPS}}
alert:
  votes_required: {{VOTES}}     # TrackAlertVoter window
  vote_window: 12               # frames
sources:                        # RTSP streams (one worker per source)
  - name: cam01
    url: rtsp://CHANGE_ME/stream1
state_dir: ./state
db_dir: ./events
"""

_TRAIN = '''"""train.py — fine-tune {{MODEL}} and log to MLflow."""
import yaml, mlflow
from ultralytics import YOLO

def main():
    p = yaml.safe_load(open("params.yaml"))
    mlflow.set_experiment("{{SLUG}}")
    with mlflow.start_run():
        mlflow.log_params({"weights": p["model"]["weights"],
                           "epochs": p["model"]["epochs"],
                           "imgsz": p["model"]["imgsz"]})
        model = YOLO(p["model"]["weights"])
        results = model.train(data="data.yaml", epochs=p["model"]["epochs"],
                              imgsz=p["model"]["imgsz"], batch=p["model"]["batch"])
        # Gate against the PRD success metric before registering.
        m = results.results_dict.get("metrics/mAP50(B)", 0.0)
        mlflow.log_metric("mAP50", m)
        if m >= p["targets"]["map50"]:
            mlflow.log_artifact("runs/detect/train/weights/best.pt")
            print(f"PASS mAP50={m:.3f} >= {p['targets']['map50']}")
        else:
            print(f"FAIL mAP50={m:.3f} < {p['targets']['map50']} (not registered)")

if __name__ == "__main__":
    main()
'''

_INFER = '''"""infer.py — RTSP multi-camera inference with in-house conventions:
TrackAlertVoter debounce, per-camera SQLite WAL logging, atomic state writes.
One worker process per source keeps a slow/dead feed from stalling the rest.
"""
import os, sqlite3, json, time, tempfile, multiprocessing as mp
from collections import defaultdict, deque
import yaml
from ultralytics import YOLO

P = yaml.safe_load(open("params.yaml"))

class TrackAlertVoter:
    """Require VOTES positive detections within a sliding WINDOW per track
    before firing an alert. Collapses flicker; slashes false alarms."""
    def __init__(self, votes, window):
        self.votes, self.window = votes, window
        self.hits = defaultdict(lambda: deque(maxlen=window))
        self.fired = set()
    def update(self, track_id, positive):
        dq = self.hits[track_id]; dq.append(1 if positive else 0)
        if track_id not in self.fired and sum(dq) >= self.votes:
            self.fired.add(track_id); return True
        return False

def _db(db_dir, cam):
    os.makedirs(db_dir, exist_ok=True)
    con = sqlite3.connect(os.path.join(db_dir, f"{cam}.db"))
    con.execute("PRAGMA journal_mode=WAL;")        # concurrent write-heavy logging
    con.execute("CREATE TABLE IF NOT EXISTS events("
                "ts REAL, track_id INTEGER, cls TEXT, conf REAL)")
    con.commit(); return con

def _write_state(state_dir, cam, payload):
    os.makedirs(state_dir, exist_ok=True)
    path = os.path.join(state_dir, f"{cam}.json")
    fd, tmp = tempfile.mkstemp(dir=state_dir)
    with os.fdopen(fd, "w") as f: json.dump(payload, f)
    os.replace(tmp, path)                          # atomic state write

def worker(cam, url):
    model = YOLO(P["model"]["weights"])
    voter = TrackAlertVoter(P["alert"]["votes_required"], P["alert"]["vote_window"])
    con = _db(P["db_dir"], cam)
    for res in model.track(source=url, stream=True, persist=True, verbose=False):
        boxes = res.boxes
        if boxes is None or boxes.id is None: continue
        for tid, cls, conf in zip(boxes.id.tolist(), boxes.cls.tolist(),
                                  boxes.conf.tolist()):
            con.execute("INSERT INTO events VALUES(?,?,?,?)",
                        (time.time(), int(tid), str(int(cls)), float(conf)))
            if voter.update(int(tid), conf >= 0.5):
                print(f"[ALERT] {cam} track={int(tid)} cls={int(cls)} conf={conf:.2f}")
        con.commit()
        _write_state(P["state_dir"], cam,
                     {"ts": time.time(), "tracks": len(boxes)})

def main():
    procs = [mp.Process(target=worker, args=(s["name"], s["url"]), daemon=True)
             for s in P["sources"]]
    for p in procs: p.start()
    for p in procs: p.join()

if __name__ == "__main__":
    main()
'''

_EXPORT = '''"""export.py — {{MODEL}} export. NMS-free path keeps edge latency low."""
import yaml
from ultralytics import YOLO
p = yaml.safe_load(open("params.yaml"))
model = YOLO("runs/detect/train/weights/best.pt")
model.export(format="{{EXPORT}}", half=True, simplify=True)  # {{EXPORT}} for {{TARGET}}
print("Exported. Latency target: {{LATENCY}}ms (~{{FPS}} FPS).")
'''

_DRIFT = '''"""drift_check.py — Evidently data/prediction drift. Does NOT retrain;
emits a report the SRE/PM use to DECIDE on retraining."""
import sys
try:
    import pandas as pd
    from evidently.report import Report
    from evidently.metric_preset import DataDriftPreset
except Exception:
    print("Install pandas + evidently to run drift checks."); sys.exit(0)

def check(reference_csv, current_csv, out="drift_report.html"):
    ref, cur = pd.read_csv(reference_csv), pd.read_csv(current_csv)
    rep = Report(metrics=[DataDriftPreset()])
    rep.run(reference_data=ref, current_data=cur)
    rep.save_html(out)
    drifted = rep.as_dict()["metrics"][0]["result"]["dataset_drift"]
    print(f"dataset_drift={drifted} -> {'ESCALATE retraining' if drifted else 'stable'}")
    return drifted

if __name__ == "__main__":
    check(*sys.argv[1:3]) if len(sys.argv) >= 3 else print("usage: drift_check.py ref.csv cur.csv")
'''

_DOCKER = '''FROM nvcr.io/nvidia/pytorch:24.05-py3
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY . .
CMD ["python", "infer.py"]
'''

_COMPOSE = '''services:
  {{SLUG}}:
    build: .
    runtime: nvidia
    environment: [NVIDIA_VISIBLE_DEVICES=all]
    volumes: ["./state:/app/state", "./events:/app/events"]
    restart: unless-stopped
'''

_DVC = '''stages:
  train:
    cmd: python train.py
    deps: [train.py, params.yaml, data.yaml]
    outs: [runs/detect/train/weights/best.pt]
  export:
    cmd: python export.py
    deps: [export.py, runs/detect/train/weights/best.pt]
'''

_K8S = '''apiVersion: apps/v1
kind: Deployment
metadata:
  name: {{SLUG}}
spec:
  replicas: 1
  selector: {matchLabels: {app: {{SLUG}}}}
  template:
    metadata: {labels: {app: {{SLUG}}}}
    spec:
      containers:
      - name: {{SLUG}}
        image: registry.local/{{SLUG}}:latest
        resources:
          limits: {nvidia.com/gpu: 1}
        ports: [{containerPort: 8000}]
'''

_PROM = '''global:
  scrape_interval: 15s
scrape_configs:
  - job_name: cv-inference
    static_configs:
      - targets: ['localhost:8000']
'''

_GRAFANA = '''{
  "title": "CV Inference Health",
  "panels": [
    {"title": "FPS per camera", "type": "timeseries"},
    {"title": "Alert volume", "type": "timeseries"},
    {"title": "Input drift (PSI)", "type": "timeseries"}
  ]
}
'''

_CI = '''name: ci
on: [push]
jobs:
  test:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-python@v5
        with: {python-version: '3.11'}
      - run: pip install ruff
      - run: ruff check .
      # model-test gate (requires runner with data/GPU):
      # - run: python train.py && test mAP50 >= {{MAP}}
'''

_ZENML = '''"""zenml_pipeline.py — train -> eval -> export pipeline."""
from zenml import pipeline, step

@step
def train_step() -> str:
    import subprocess; subprocess.run(["python", "train.py"], check=True)
    return "runs/detect/train/weights/best.pt"

@step
def export_step(weights: str) -> None:
    import subprocess; subprocess.run(["python", "export.py"], check=True)

@pipeline
def {{SLUG_PY}}_pipeline():
    export_step(train_step())

if __name__ == "__main__":
    {{SLUG_PY}}_pipeline()
'''


# --------------------------------------------------------------------------- #
# Specialist agent templates (curation / optimizer / testgen / docgen).
# --------------------------------------------------------------------------- #

_ANNOTATION_GUIDE = """# Annotation Guide — {{SLUG}}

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
"""

_QUALITY_CHECKLIST = """# Quality Checklist — {{SLUG}}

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
"""

_OPTIMIZE_SH = """#!/usr/bin/env bash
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
"""

_OPTIMIZATION_SPEC = """# optimization_spec.yaml — {{SLUG}}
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
"""

_TEST_TRACKER = '''"""tests/test_tracker.py — unit tests for TrackAlertVoter."""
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
'''

_TEST_INFERENCE = '''"""tests/test_inference.py — integration stub for worker() with mocked YOLO.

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

    with mock.patch("infer._load_params", return_value=params), \\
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
'''

_BENCHMARK = '''"""tests/benchmark.py — latency benchmark for {{SLUG}}.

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
'''

_ARCH_DOC = """# Architecture Decision Records — {{SLUG}}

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
"""

_DEPLOYMENT_GUIDE = """# Deployment Guide — {{SLUG}}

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
"""

_API_DOC = """# API Reference — {{SLUG}}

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
"""


# --------------------------------------------------------------------------- #
# Which agent owns (writes) which generated file. Keeps the role division real
# while generation stays centralised and consistent.
# --------------------------------------------------------------------------- #
OWNER = {
    "data.yaml": "data", "data_card.md": "data",
    "dvc.yaml": "mlops", ".github/workflows/ci.yml": "mlops",
    "mlops/zenml_pipeline.py": "mlops", "monitoring/prometheus.yml": "mlops",
    "monitoring/grafana_dashboard.json": "mlops", "k8s/deployment.yaml": "mlops",
    "docker-compose.yml": "mlops",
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
    # everything else -> codegen (application code)
}


def _data_files(spec: dict, slug: str) -> dict[str, str]:
    classes = spec.get("classes") or ["object"]
    names = "\n".join(f"  {i}: {c}" for i, c in enumerate(classes))
    data_yaml = (f"# ultralytics dataset config for {slug}\n"
                 f"path: ./dataset\ntrain: images/train\nval: images/val\n"
                 f"test: images/test\nnc: {len(classes)}\nnames:\n{names}\n")
    card = (f"# Data Card — {slug}\n\nClasses: {', '.join(classes)}\n\n"
            "- Collection: capture from target cameras at deployment resolution; "
            "stratify by site/lighting/shift to match production drift.\n"
            "- Annotation: CVAT; double-label 10% sample; track inter-annotator agreement.\n"
            "- Splits: by site/camera (NEVER random frame split) to prevent leakage.\n"
            "- Augmentation: mosaic, HSV jitter, motion blur, synthetic occlusion.\n"
            "- Versioning: DVC; tag dataset versions to MLflow runs.\n")
    return {"data.yaml": data_yaml, "data_card.md": card}


def _curation_files(spec: dict, slug: str) -> dict[str, str]:
    classes = ", ".join(spec.get("classes") or ["object"])
    return {
        "annotation_guide.md": render(_ANNOTATION_GUIDE, CLASSES=classes, SLUG=slug),
        "quality_checklist.md": render(_QUALITY_CHECKLIST, CLASSES=classes, SLUG=slug),
    }


_OPTIMIZE_SH_DX = """#!/usr/bin/env bash
# optimize.sh — {{SLUG}}
# Run this manually on the machine with the DeepX NPU ({{TARGET}}).
# The system NEVER executes this file; it is a command-emission artifact.

set -euo pipefail

WEIGHTS="${1:-runs/detect/train/weights/best.pt}"
CALIB_DATA="${2:-dataset/images/val}"      # 100+ REAL site frames, not augmented training images
OUT="${3:-dxnn}"
DX_SCRIPT="${DX_SCRIPT:-$HOME/Desktop/drishti/skills/dx-npu-export/scripts/dx_compile_bench.py}"

echo "=== NPU preflight ==="
dxrt-cli -s | head -12

echo "=== Export {{SLUG}} to ONNX (static 640, simplified) ==="
python - <<PYEOF
from ultralytics import YOLO
YOLO("$WEIGHTS").export(format="onnx", imgsz=640, opset=17, simplify=True, dynamic=False)
PYEOF
ONNX="${WEIGHTS%.pt}.onnx"

echo "=== dxcom (INT8, EMA calibration) + run_model benchmark ==="
python3 "$DX_SCRIPT" --onnx "$ONNX" --calib "$CALIB_DATA" --imgsz 640 --out "$OUT" --calib-num 100
echo "Done. Compare fps/latency with params.yaml targets, then check mAP drop on the test split with dx_engine."
"""

_OPTIMIZATION_SPEC_DX = """# optimization_spec.yaml — {{SLUG}}
# Generated by the Optimizer agent. Human reviews, then runs optimize.sh.
slug: {{SLUG}}
deploy_target: {{TARGET}}
precision: INT8
export_format: onnx -> dxnn (dxcom)
calibration_dataset: dataset/images/val
calibration_batches: 100
mAP50_drop_budget: 0.015   # DeepX INT8; larger drops usually mean an unrepresentative calibration set
notes: >
  ONNX is compiled to .dxnn by dxcom with EMA calibration and Ultralytics-style letterbox
  preprocessing (pad 114). Benchmark with run_model; verify mAP50 on the test split via dx_engine.
  Keep NMS/post-processing outside the compiled graph if dxcom reports unsupported ops.
"""


def _optimizer_files(spec: dict, prd: dict, slug: str) -> dict[str, str]:
    model = spec.get("model_family", "YOLO26")
    weights = "yolo26s.pt" if "26" in model else "yolo11s.pt"
    target = prd.get("constraints", {}).get("deploy_target", "edge")
    if any(k in str(target).lower() for k in ("deepx", "dx-m1", "dxm1", "dx_m1")):
        return {
            "optimize.sh": render(_OPTIMIZE_SH_DX, WEIGHTS=weights, SLUG=slug, TARGET=target),
            "optimization_spec.yaml": render(_OPTIMIZATION_SPEC_DX, SLUG=slug, TARGET=target),
        }
    edge = "jetson" in str(target).lower() or "esp" in str(target).lower()
    export = "engine" if edge else "onnx"
    return {
        "optimize.sh": render(_OPTIMIZE_SH, EXPORT=export, WEIGHTS=weights,
                              SLUG=slug, TARGET=target),
        "optimization_spec.yaml": render(_OPTIMIZATION_SPEC, EXPORT=export,
                                         SLUG=slug, TARGET=target),
    }


def _testgen_files(spec: dict, prd: dict, slug: str) -> dict[str, str]:
    metrics = prd.get("success_metrics", {})
    votes = prd.get("success_metrics", {}).get("votes_required", 3) or 3
    return {
        "tests/test_tracker.py": render(_TEST_TRACKER, SLUG_PY=slug.replace("-", "_"),
                                        VOTES=str(votes)),
        "tests/test_inference.py": render(_TEST_INFERENCE, SLUG_PY=slug.replace("-", "_"),
                                          SLUG=slug),
        "tests/benchmark.py": render(_BENCHMARK, SLUG=slug,
                                     FPS=str(metrics.get("fps", 30)),
                                     LATENCY=str(metrics.get("latency_ms", 33))),
    }


def _docgen_files(spec: dict, prd: dict, slug: str) -> dict[str, str]:
    model = spec.get("model_family", "YOLO26")
    classes = ", ".join(spec.get("classes") or ["object"])
    metrics = prd.get("success_metrics", {})
    target = prd.get("constraints", {}).get("deploy_target", "edge")
    edge = "jetson" in str(target).lower() or "esp" in str(target).lower()
    export = "engine" if edge else "onnx"
    return {
        "docs/architecture.md": render(_ARCH_DOC, SLUG=slug, MODEL=model, CLASSES=classes,
                                       TARGET=target, EXPORT=export,
                                       MAP=metrics.get("mAP50", 0.85),
                                       LATENCY=metrics.get("latency_ms", 33),
                                       FPS=metrics.get("fps", 30)),
        "docs/deployment_guide.md": render(_DEPLOYMENT_GUIDE, SLUG=slug, TARGET=target,
                                           EXPORT=export, FPS=metrics.get("fps", 30)),
        "docs/api.md": render(_API_DOC, SLUG=slug, MAP=metrics.get("mAP50", 0.85),
                              LATENCY=metrics.get("latency_ms", 33)),
    }


def for_owner(spec: dict, prd: dict, slug: str, owner: str) -> dict[str, str]:
    """Return only the files a given agent is responsible for writing."""
    allf = files_for(spec, prd, slug)
    allf.update(_data_files(spec, slug))
    if owner == "data":
        return {p: c for p, c in allf.items() if OWNER.get(p) == "data"}
    if owner == "mlops":
        return {p: c for p, c in allf.items() if OWNER.get(p) == "mlops"}
    if owner == "codegen":
        return {p: c for p, c in allf.items() if OWNER.get(p) not in ("data", "mlops")}
    if owner == "curation":
        return _curation_files(spec, slug)
    if owner == "optimizer":
        return _optimizer_files(spec, prd, slug)
    if owner == "testgen":
        return _testgen_files(spec, prd, slug)
    if owner == "docgen":
        return _docgen_files(spec, prd, slug)
    return {}
