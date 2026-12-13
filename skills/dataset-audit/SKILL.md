---
name: dataset-audit
description: Health check for a YOLO-format detection / OBB / segmentation dataset — label validity, class balance, empty and tiny boxes, duplicate images, train/val leakage, corrupt files — with a prioritised fix list. Use before training, after merging new site data, or when mAP drops unexpectedly.
metadata:
  agent: claude
  label: Dataset Audit
  inputs: "dataset root or data.yaml path"
---

# Dataset audit

## Steps
1. Resolve the dataset from the argument. Accept a `data.yaml` path, a dataset root containing `data.yaml`, or a bare `images/` + `labels/` tree. Relative names are looked up under the repos root and then `~/datasets`.
2. Run the auditor (stdlib + optional Pillow):
   ```bash
   python3 <skill dir>/scripts/audit_yolo.py <dataset> --json /tmp/audit-<job>.json
   ```
   It prints a Markdown summary and writes full JSON. With more than ~200k images, add `--sample 50000`.
3. Read the JSON and interpret it. Do not just restate numbers. Rank problems by their effect on training:
   - **Leakage** (identical images across train/val/test) inflates val mAP. Always the top item if present.
   - **Invalid labels** (coords outside [0,1], class id ≥ nc, wrong column count, degenerate OBB polygons) are silently dropped or crash training.
   - **Missing / orphan labels.** Is a missing label intended background or a forgotten annotation? Look at 5 examples with the image viewer if available and say which.
   - **Class imbalance.** Flag classes under 5% of the largest class and classes with fewer than 300 instances. Suggest targeted collection or copy-paste augmentation, not blanket oversampling.
   - **Tiny boxes.** Area < 0.01% of the image at the training `imgsz` means the object is under ~4 px at 640. Recommend a higher imgsz, SAHI-style tiling, or dropping the class.
   - **Background ratio.** Under 3% or over 25% empty images is worth a note for false-positive behaviour on site.
4. If the dataset sits in a git repo or has a `README`/`notes.md`, check whether a previous audit exists in `outputs/` and diff against it ("+4,212 images since last audit, leakage fixed, `helmet` still under-represented").
5. Never modify the dataset. If fixes are mechanical (remove duplicate files, clamp coordinates), write a separate script `fix_<dataset>.py` next to the report in `outputs/` and describe what it would do. The user runs it.

## Report
```
# Dataset audit — <dataset name>
<one-sentence verdict: ready to train / fix N issues first>

| split | images | labelled | empty | instances | invalid lines |
…
## Must fix  (blocks or corrupts training)
## Should fix (hurts accuracy)
## Notes
## Class distribution
<table: class, train instances, val instances, share, flag>
```
