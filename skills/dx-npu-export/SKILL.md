---
name: dx-npu-export
description: Compile an ONNX model to a DeepX .dxnn for the local DX-M1 NPU, benchmark it with run_model, and compare accuracy and latency against the GPU/TensorRT baseline. Use for "put this model on the NPU", "compile for DeepX", "dxnn benchmark", "is the NPU faster than the 3060".
metadata:
  agent: claude
  label: DX NPU Export
  inputs: "onnx path, calibration folder of real site frames, imgsz (default 640), optional data.yaml for accuracy check"
---

# DeepX NPU export + benchmark

A machine with a **DeepX DX-M1** (reference setup: 3 NPU cores, 4 GB LPDDR5, PCIe Gen3 x4) next to an RTX 3060 Laptop (6 GB). The NPU runs INT8 `.dxnn` models for always-on, low-power inference, which frees the GPU for training and Ollama. `dxcom` (compiler) and `run_model` (benchmark) are already installed.

## Inputs (parse from the argument; ask nothing)
- `.onnx` (required). If only a `.pt` is given, export ONNX first with ultralytics (opset 17, static shape, `simplify=True`).
- calibration folder of **real site frames**, 100+ images. Augmented training images give bad INT8 accuracy. If none is given, look for `images/val` next to the weights and say you did.
- `imgsz` (default: from `args.yaml`, else 640).

## Steps
1. Preflight: `dxrt-cli -s` must show the device online. If not, stop and report; do not reset the device (`dxrt-cli -r`) without being asked.
2. Compile and benchmark:
```bash
python3 <skill dir>/scripts/dx_compile_bench.py --onnx <onnx> --calib <folder> --imgsz 640 --out ~/work/repos/dxnn/<name>
```
It writes `<name>.dxcom.json`, runs `dxcom`, then `run_model -t 10 -v`, and prints a JSON summary last.
3. Unsupported ops: read `dxcom.stdout.log`. If an op fell back or the compile failed, say which op and propose a fix (replace the op, change opset, move NMS/post-processing out of the graph). Do not guess; quote the log line.
4. Accuracy check: run the same val subset through the `.dxnn` with `dx_engine` (`python -c "import dx_engine"` works in the miniconda env) and through the `.pt`. Report mAP50 drop. Pass criteria: ≤ 1.5 pt drop for INT8. If larger, the usual cause is a non-representative calibration set.
5. Compare against the GPU: if a TensorRT engine exists, run the `trt-export` benchmark numbers side by side (fps, latency, watts if known).

## Rules
- Never overwrite an existing `.dxnn`; the script reuses it unless `--force`.
- Compiled models go under `~/work/repos/dxnn/`. Do not push or deploy anywhere.
- Deployment to a customer device is out of scope here; hand off to `jetson-deploy`-style safeguards for any remote target.

## Report
One summary line (pass/fail, fps, latency). Then a table: target (NPU INT8 / GPU TRT FP16) · fps · latency · mAP50 · notes. Then: calibration set used and size, `dxcom` version, NPU clock and temperature during the run, artifact paths, and any ops that need attention.
