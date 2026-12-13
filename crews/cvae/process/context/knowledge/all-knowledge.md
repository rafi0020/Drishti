# CV Agent Ecosystem — Knowledge Layer Context

## Scope

This context group covers `knowledge.py` and `knowledge_index.py` — the in-house pattern retrieval system that gives agents access to battle-tested CV engineering patterns.

**Read when:** Adding new patterns to the library, switching between keyword and vector retrieval, indexing a new repo into the knowledge base, or debugging retrieval quality.

---

## How It Works

`knowledge.retrieve(query, tags, n)` returns the most relevant in-house patterns. Two backends:

| Backend | When active | How |
|---|---|---|
| **Keyword overlap** | Always (default) | Token overlap between query/tags and pattern summary + tags |
| **ChromaDB + local embeddings** | `CVAE_VECTOR=1` + `pip install chromadb` | `router.embed()` → Chroma similarity search (always local, sensitive=True) |

The keyword backend is the production fallback. The vector backend is for production deployments with a real pattern library.

---

## Built-in Pattern Library (`PATTERN_LIBRARY` in `knowledge.py`)

Seed patterns that are always available regardless of backend:

| Pattern ID | Tags | Summary |
|---|---|---|
| `track_alert_voter` | tracking, alert, debounce, false-positive, rtsp | TrackAlertVoter: per-track voting window requiring N consistent detections before firing; collapses flicker on RTSP feeds |
| `calibration_store` | calibration, auto-tune, thresholds, daemon | CalibrationStore + 24h auto-tuning daemon; per-camera thresholds atomically rewritten via os.replace |
| `inactive_batch_scheduler` | multi-gpu, scheduling, throughput, round-robin | InactiveBatchScheduler: round-robins idle cameras across GPUs (e.g. 344 cameras → ~172/GPU) |
| `per_camera_sqlite_wal` | storage, sqlite, wal, per-camera, logging | Per-camera SQLite tables in WAL mode for concurrent write-heavy event logging |

---

## Extending the Pattern Library

### Add a hardcoded pattern (simple)

Add an entry to `PATTERN_LIBRARY` in `knowledge.py`:

```python
{"id": "your_pattern_id",
 "tags": ["tag1", "tag2"],
 "summary": "One-paragraph description agents can use directly."}
```

### Index a real codebase repo (vector backend)

```bash
# Requires CVAE_VECTOR=1 and chromadb installed
from knowledge import index_repo
index_repo("/path/to/your/cv/repo")
```

`knowledge_index.extract_patterns()` scans the repo for reusable patterns and returns structured records that get embedded and stored in ChromaDB at `CVAE_CHROMA`.

---

## Quick Procedures

```bash
# Test retrieval (keyword backend)
CVAE_VECTOR=0 python -c "
from knowledge import retrieve
print(retrieve('multi-camera tracking with false positive reduction', tags=['tracking'], n=3))
"

# Test retrieval (vector backend)
CVAE_VECTOR=1 python -c "
from knowledge import retrieve
print(retrieve('multi-camera tracking', tags=['tracking'], n=3))
"
```

---

## Data Residency

Embeddings are **always local** (`sensitive=True` in `router.embed()`). The ChromaDB store may contain indexed client code — never expose `.chroma/` externally and never commit it.

---

## Source Paths

| File | Purpose |
|---|---|
| `knowledge.py` | `retrieve()`, `index_repo()`, `PATTERN_LIBRARY`, backend selection |
| `knowledge_index.py` | `extract_patterns()` — scans repos for reusable patterns |
