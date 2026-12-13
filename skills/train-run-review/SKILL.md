---
name: train-run-review
description: Review and compare Ultralytics (or similar) training runs — best epoch, final vs best metrics, overfitting and LR signals, per-class weak spots — and recommend the next experiment. Use after a training run finishes or when choosing between runs.
metadata:
  agent: claude
  label: Run Review
  inputs: "one or more run dirs, or a parent like runs/detect"
---

# Training run review

1. Resolve run directories from the argument. A parent folder means: every subfolder that contains `results.csv`. With no argument, use the 3 most recently modified `runs/*/*` under the repos root.
2. Run:
   ```bash
   python3 <skill dir>/scripts/compare_runs.py <run dirs...> --json /tmp/runs-<job>.json
   ```
3. For the best run, open `args.yaml` and, if present, `confusion_matrix.png`, `PR_curve.png`, `results.png` (view the images). Also open the `val_batch*_pred.jpg` files to look for systematic misses: small objects, occlusion, night/IR frames, motion blur.
4. Diagnose with evidence. Cite the numbers:
   - **Overfitting:** val box/cls loss rises over the last 20% of epochs while train loss falls, or best epoch < 70% of total.
   - **Undertrained:** mAP50-95 still rising over the last 10 epochs. Suggest more epochs or `patience`.
   - **LR / warmup issues:** a loss spike in the first 3 epochs or a plateau from epoch 1.
   - **Precision vs recall imbalance:** tells you whether to adjust the conf threshold at deploy time or the data.
   - **Weak classes:** from per-class AP if `val` output is available in the run log.
5. Recommend exactly 1–3 next experiments, each with the precise changed arguments (`imgsz=960 mosaic=1.0 close_mosaic=15 epochs=150`) and the expected effect. Prefer data fixes over hyper-parameter tweaks when the evidence points at data, and say so.
6. Note the deployment angle: the best `.pt` path and whether the model size fits the target (Jetson Orin Nano: prefer n/s variants at 640 for real-time multi-camera).

Report: summary line, comparison table, diagnosis, next experiments, artifacts (paths).
