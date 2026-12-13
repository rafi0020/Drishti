---
name: cv-model-radar
description: Daily scan of new computer-vision models, papers, repos and tooling releases, filtered by what runs on DeepX DX-M1 or SiMa Modalix, with operator-support notes with an honest availability check and a concrete adoption path. Use for "morning radar", "what's new in CV", "any new detectors/trackers/OCR worth trying on DeepX or SiMa".
metadata:
  agent: claude
  label: Model Radar
  inputs: "optional focus, e.g. 'OCR' or 'open-vocab detection'"
---

# CV model radar (DeepX + SiMa)

Produce one brief that answers: *is there anything from the last 48 hours (72 on Sundays) that I can actually run on the DeepX DX-M1 or the SiMa Modalix?* Items that run on neither are noise: list them only under "Watch" with the blocking reason.

## 1. Load context first
- Read `wiki/stack.md` (current models, the two targets, the cv-lab and sima-lab engines) and `wiki/model-watchlist.md`.
- Read the last 3 files in `outputs/` whose name contains `cv-model-radar`; don't repeat items already covered unless something material changed (weights, license, operator support, SDK release).
- Hardware limits that decide everything: **DX-M1**: INT8 `.dxnn` via dxcom, input uint8 NHWC square, ONNX opset 11-21, static shape, batch 1, 4 GB device memory, 3 cores. **Modalix MLA**: operators must be in the SDK's `supported_operators.json` (see the `sima-model-surgery` skill; the zoo index is in `~/sima-dev/sima-lab/docs/`), BF16 near-lossless, INT8 needs calibration. **Training GPU**: RTX 3060 6 GB.

## 2. Sweep (use web search / fetch)
1. DeepX: dx-com / DX-RT / dx_app / dx-modelzoo releases and release notes, DeepX model zoo additions, supported-operator changes.
2. SiMa.ai: Neat SDK / palette / model zoo releases, supported-operator and MLA changes.
3. arXiv cs.CV new submissions: detection, tracking, OCR, segmentation, re-ID, pose, depth, efficient inference and quantization-friendly architectures.
4. Hugging Face trending models and daily papers; GitHub releases: ultralytics, roboflow/rf-detr, supervision, PaddleOCR, open-mmlab.
If an optional focus was given as an argument, weight the sweep toward it.

## 3. Filter hard
Keep an item only if it plausibly beats or simplifies something in the stack AND has a believable path onto at least one target. Verify on the actual page, do not infer:
- **Weights and license:** released? where? Apache/MIT vs AGPL vs non-commercial. Flag AGPL and NC loudly; client work is commercial.
- **Operator support (the point of this radar):** list the non-trivial ops (deformable attention, custom CUDA ops, dynamic shapes, grid_sample, NMS inside the graph, large-kernel convs, layernorm/softmax variants) and say for each target: `DeepX: ok | unsure | blocked` and `SiMa: ok | unsure | blocked` with the evidence (doc link, model-zoo entry, or "not verified"). A known-compiling sibling model (for example the same family already in the DeepX or SiMa zoo) counts as evidence.
- **Target label:** `DeepX-ready`, `SiMa-ready`, `Both`, or `Paper-only`.
- **Training fit:** does it train or fine-tune on a 6 GB GPU at 640 px? If not, say what it needs.
- **Evidence:** the benchmark numbers they report and on which dataset; note a weak or old baseline.

## 4. Write the report
```
# CV model radar — <date>
<one sentence: the single most actionable item, or "nothing worth acting on today">

## Act on this
### <name> — <task> · <DeepX-ready | SiMa-ready | Both>
- What: …  ·  Claimed: <metric on dataset vs baseline>
- Availability: weights <yes/no, link> · license <…>
- Operator support: DeepX <ok|unsure|blocked: why> · SiMa <ok|unsure|blocked: why> · evidence <link>
- Why it matters for us: <which pipeline or project it could replace or improve>
- Adoption path: <3-5 steps, e.g. /grill → research stage → cv-lab --convert → dxcom INT8 → compare gates on your project's test split → modalix compile + eval-det>
- Effort: <hours> · Risk: <low/med/high, why>

## Watch (not yet usable)
- <name> — <what is missing: weights / license / operator support on DeepX or SiMa>

## Skipped
<count> items skipped as incremental or irrelevant.

## Sources
- [title](url) …
```
Maximum 4 items under "Act on this". Zero is a valid answer; say so plainly instead of padding.

## 5. Update the wiki
Append one line per "Act on this" item to `wiki/model-watchlist.md`: `- <date> · <name> · <DeepX-ready|SiMa-ready|Both|Paper-only> · <status: to-try> · <one-line note>`.
Never copy credentials or credentialed URLs into the report.
