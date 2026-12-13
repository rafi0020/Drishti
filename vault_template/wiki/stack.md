---
type: stack
updated: 2026-11-01
---
# Current stack (the baseline)

Every model recommendation is compared against this page. Keep it current. The radar skill reads it daily.

## Detection & tracking
- Detectors: YOLO family (Ultralytics), including **OBB** for rotated objects (containers, plates, labels, fisheye views)
- Trackers: ByteTrack / BoT-SORT; DeepSORT where appearance re-ID matters
- Open-vocabulary detection: used in R&D (counter-UAS work)

## Recognition
- OCR: **PaddleOCR PP-OCRv5**, ensemble OCR + voting across track frames; rapidfuzz for dedup
- Faces: InsightFace (auto-growing gallery, hysteresis-based classification)
- Pose: MediaPipe Pose (handrail and phone-use rules)
- Training-free registries: ORB feature matching for model/variant recognition
- Codes: pyzbar for barcodes/QR

## Scene understanding
- Depth: Depth-Anything-V2 (depth-aware clustering, monocular distance)
- Segmentation: anomaly segmentation for food-safety flows (R&D)

## Inference & deployment
- Edge: Jetson Orin Nano (production), TensorRT FP16; three-process pipelines (capture / inference / sender)
- Server: multi-GPU with micro-batched InferenceServer and round-robin scheduling
- R&D edge: SiMa.ai Modalix DevKit
- Persistence: per-camera SQLite (WAL) + outbox table + multipart HTTP sender daemon per camera
- Control: config file is the single control surface for every deployment

## Constraints that kill otherwise-good models
- Must export to ONNX with standard ops and build in TensorRT on JetPack
- Real-time across multiple cameras on Orin Nano: roughly ≤ 10 ms/frame budget for the main detector at 640
- Commercial client deployments: AGPL / non-commercial licenses need a decision before use
