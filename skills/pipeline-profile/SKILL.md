---
name: pipeline-profile
description: Find the bottleneck in a multi-camera CV pipeline — per-stage latency (decode, preprocess, inference, tracking, postprocess, I/O), GPU/CPU utilisation, queue depths, and lock contention — then propose and optionally prototype the fix on a branch. Use for "why is FPS low", "GPU at 40% but frames dropping", "profile the pipeline".
metadata:
  agent: claude
  label: Pipeline Profile
  inputs: "repo name, entry command or service, optional camera count / duration"
---

# Pipeline profiling

## 1. Understand the pipeline (read code first)
Map the frame path: capture (OpenCV/GStreamer/NVDEC, RTSP or file) → queues → preprocess → model call(s) → tracker → rules/alerts → DB/outbox/HTTP. Note the threading model: threads vs processes, global model lock vs a micro-batched inference server, per-frame thread-pool creation (an anti-pattern), and where frames are copied between CPU and GPU.

## 2. Measure (don't guess)
- Run the pipeline on recorded footage when possible (replay sources in `tests/` or `samples/`). Use live RTSP only if the user named it.
- GPU timeline: `python3 <skill dir>/scripts/gpu_sampler.py --seconds 60 --interval-ms 200 --csv /tmp/gpu-<job>.csv` while the pipeline runs.
- CPU: `py-spy record -o /tmp/prof-<job>.svg --pid <pid> --duration 30 --subprocesses` (install with pip if missing), or `py-spy dump` for lock waits.
- Stage timings: if the code lacks them, add temporary `time.perf_counter()` instrumentation **on the drishti branch only**, logging p50/p95 per stage every 100 frames.
- For TensorRT: `trtexec --loadEngine` alone gives the ceiling. Compare it with the in-pipeline inference time to separate model cost from overhead.

## 3. Diagnose
Typical findings, in order of how often they appear:
1. Decode on CPU (cv2.VideoCapture with FFmpeg) saturating cores → NVDEC via GStreamer `nvv4l2decoder` / PyNvVideoCodec.
2. One global model lock serialising cameras → micro-batched inference server (collect N frames or T ms, batch, scatter results).
3. Preprocess in numpy on CPU → GPU letterbox and normalize (torch/cupy), pinned memory.
4. Tracker or rule code doing O(n²) work per frame. DB writes on the hot path → outbox table + sender daemon.
5. Python GIL contention across threads → split capture into processes with shared-memory frame buffers.

## 4. Fix (optional, on branch drishti/<job>)
Implement only the top fix, and only if it is contained (one module). Re-measure with the same footage and report before/after numbers. Anything bigger becomes a written plan in the report.

Report: summary line with the bottleneck and the measured gain, stage-timing table (p50/p95 ms), GPU util summary, flame-graph path, the fix (diff summary) or plan.
