"""
knowledge.py — the knowledge layer (your moat).

retrieve() returns the most relevant in-house patterns. Two backends:
  • keyword overlap (always available, no deps) — default
  • Chroma + local embeddings (config.USE_VECTOR_STORE=True) — production

Extend the corpus via index_repo(); PATTERN_LIBRARY seeds remain as fallback.
"""

from __future__ import annotations

import os

import config
import router
from knowledge_index import extract_patterns

PATTERN_LIBRARY = [
    {"id": "track_alert_voter", "tags": ["tracking", "alert", "debounce", "false-positive", "rtsp"],
     "summary": "TrackAlertVoter: per-track voting window requiring N consistent detections "
                "before firing an alert; collapses flicker and slashes false alarms on RTSP feeds."},
    {"id": "calibration_store", "tags": ["calibration", "auto-tune", "thresholds", "daemon"],
     "summary": "CalibrationStore + 24h auto-tuning daemon: per-camera thresholds persisted, "
                "atomically rewritten via os.replace, re-tuned nightly."},
    {"id": "inactive_batch_scheduler", "tags": ["multi-gpu", "scheduling", "throughput", "round-robin"],
     "summary": "InactiveBatchScheduler: round-robins idle cameras across GPUs so e.g. 344 cameras "
                "balance ~172/GPU without starving any feed."},
    {"id": "per_camera_sqlite_wal", "tags": ["storage", "sqlite", "wal", "per-camera", "logging"],
     "summary": "Per-camera SQLite tables in WAL mode for concurrent write-heavy event logging "
                "without lock contention across worker processes."},
    {"id": "session_deduplicator", "tags": ["dedup", "session", "events", "alert"],
     "summary": "SessionDeduplicator: collapses repeated detections of the same entity within a "
                "session window into a single logical event."},
    {"id": "atomic_state_os_replace", "tags": ["state", "atomic", "crash-safe", "os.replace"],
     "summary": "Atomic state writes via os.replace: write temp file then rename so readers never "
                "observe a half-written state file."},
    {"id": "yolo26_nms_free_export", "tags": ["yolo26", "export", "tensorrt", "edge", "latency", "onnx"],
     "summary": "YOLO26 NMS-free export: simplified ONNX->TensorRT path with no NMS post-processing; "
                "lower edge latency, NPU/TPU friendly."},
    {"id": "sam3_text_to_mask", "tags": ["sam3", "segmentation", "zero-shot", "text-prompt", "inspection"],
     "summary": "SAM 3 text-to-mask: segment by description ('the 5mm bolt') to avoid training a "
                "bespoke detector per defect variation."},
]

_INDEXED_PATTERNS: list[dict] = []
_INDEXED_IDS: set[str] = set()
_COLLECTION = None


def index_repo(path: str) -> int:
    """Index a source tree into the retrieval corpus. Returns newly added count."""
    root = os.path.abspath(path)
    added = 0
    new_items: list[dict] = []
    for item in extract_patterns(root):
        if item["id"] in _INDEXED_IDS:
            continue
        _INDEXED_IDS.add(item["id"])
        _INDEXED_PATTERNS.append(item)
        new_items.append(item)
        added += 1
    if config.USE_VECTOR_STORE and new_items:
        _add_to_chroma(new_items)
    return added


def retrieve(query: str, k: int = 4) -> list[dict]:
    if config.USE_VECTOR_STORE:
        try:
            return _vector_retrieve(query, k)
        except Exception:
            pass  # fall back to keyword if Chroma unavailable
    return _keyword_retrieve(query, k)


def _corpus() -> list[dict]:
    return PATTERN_LIBRARY + _INDEXED_PATTERNS


def _keyword_retrieve(query: str, k: int) -> list[dict]:
    q = set(query.lower().replace("-", " ").split())
    scored = []
    for item in _corpus():
        hay = set((" ".join(item["tags"]) + " " + item["summary"]).lower().split())
        score = len(q & hay)
        if score:
            scored.append((score, item))
    scored.sort(key=lambda s: s[0], reverse=True)
    return [it for _, it in scored[:k]]


def _get_collection():
    global _COLLECTION
    import chromadb
    if _COLLECTION is None:
        client = chromadb.PersistentClient(path=config.CHROMA_PATH)
        _COLLECTION = client.get_or_create_collection("patterns")
        if _COLLECTION.count() == 0:
            _add_to_chroma(_corpus())
    return _COLLECTION


def _add_to_chroma(items: list[dict]) -> None:
    if not items:
        return
    coll = _get_collection()
    existing = set(coll.get(include=[])["ids"]) if coll.count() else set()
    batch = [it for it in items if it["id"] not in existing]
    if not batch:
        return
    docs = [p["summary"] for p in batch]
    coll.add(
        ids=[p["id"] for p in batch],
        documents=docs,
        embeddings=router.embed(docs),
        metadatas=[{"tags": " ".join(p["tags"])} for p in batch],
    )


def _vector_retrieve(query: str, k: int) -> list[dict]:
    coll = _get_collection()
    res = coll.query(query_embeddings=router.embed([query]), n_results=k)
    by_id = {p["id"]: p for p in _corpus()}
    return [by_id[i] for i in res["ids"][0] if i in by_id]


def as_context(items: list[dict]) -> str:
    if not items:
        return "(no matching in-house patterns)"
    return "\n".join(f"- {it['id']}: {it['summary']}" for it in items)
