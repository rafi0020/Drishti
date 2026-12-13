---
name: paper-to-prototype
description: Take a paper, model or repo (arXiv link, GitHub, HF model) and decide whether and how to adopt it — read it, check code/weights/license/export path, run it on sample data if feasible, and write an adoption plan for the current stack. Use for "should we use X", "try this paper", "can RF-DETR replace our YOLO here".
metadata:
  agent: claude
  label: Paper → Prototype
  inputs: "link or name, and which pipeline/task it might improve"
---

# Paper → prototype

1. **Read the source** (paper PDF/abstract page, README, model card). Extract: task, architecture in 3 lines, training data, claimed results with baselines, compute (params, GFLOPs, input size), and limitations the authors admit.
2. **Availability check.** Verify each on the actual pages:
   - code? weights? which checkpoint sizes? license (commercial use?)
   - framework and ops: custom CUDA kernels, deformable attention, MSDA, dynamic shapes. These decide whether ONNX → TensorRT is clean.
   - activity: last commit, open issues about export or Jetson.
3. **Fit to the stack.** Which deployed module would it touch (`wiki/stack.md`, `wiki/projects/*.md`)? What does it replace, and what would break (tracker inputs, OBB vs AABB, class sets, NMS assumptions)?
4. **Smoke test** if weights exist and it runs in under 30 minutes of setup. Create a venv under `~/sandbox/<name>/`, run inference on 20–50 frames from the relevant project's sample folder, save visualisations into the report's folder, and time it on the local GPU. Do not install into project venvs.
5. **Decide:** `adopt-now` / `prototype-next-sprint` / `watch` / `skip`, with the single deciding reason.

Report: summary line with the decision · fact sheet table · fit analysis · smoke-test results with images and timings · adoption plan (numbered steps: export, accuracy A/B on the project's val set, latency on target device, integration points, rollback) · risks. Add or update the entry in `wiki/model-watchlist.md`.
