---
type: patterns-index
---
# Reusable patterns

These patterns get reused across projects. Agents should reach for them before inventing new ones. `repo-onboard` creates a stub page for each pattern it finds in a repo, with file:line pointers.

| pattern | problem it solves | page |
|---|---|---|
| TrackAlertVoter | one noisy frame shouldn't fire an alert; vote across a track's frames | [[TrackAlertVoter]] |
| TrackBridge | keep identity across tracker ID switches / short occlusions | [[TrackBridge]] |
| SessionDeduplicator | same object re-entering shouldn't produce duplicate events | [[SessionDeduplicator]] |
| CalibrationStore | per-camera thresholds, atomic writes (`os.replace`), 24h auto-tuning daemon | [[CalibrationStore]] |
| SuppressionLogger | JSONL log of every suppressed alert and why, for audits and threshold tuning | [[SuppressionLogger]] |
| InactiveBatchScheduler | multi-GPU round-robin for cameras/streams | [[InactiveBatchScheduler]] |
| InferenceServer | micro-batched inference replacing a global model lock | [[InferenceServer]] |
| Outbox + sender daemon | per-camera SQLite WAL outbox, multipart HTTP sender per camera, survives network loss | [[outbox-sender]] |
| Clean shutdown | `threading.Event` everywhere; ThreadPoolExecutor created at startup, never per frame | [[clean-shutdown]] |
| Config as control surface | one config file drives every tunable; code reads it, operators edit it | [[config-surface]] |
