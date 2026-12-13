---
name: trt-export
description: Export a trained model (.pt) to ONNX and a TensorRT engine (FP16, optional INT8), then verify accuracy parity and benchmark latency/throughput on the local GPU or a Jetson. Use for "export to TensorRT", "build engine for Orin", "is the engine accurate".
metadata:
  agent: claude
  label: TRT Export
  inputs: "weights path, data.yaml, imgsz, precision (fp16|int8), target (local|<fleet name>)"
---

# TensorRT export + parity + benchmark

Engines are tied to the GPU and the TensorRT version they were built with. **Always build on the target device.** A desktop-built engine will not load on a Jetson.

## Inputs (parse from the argument; ask nothing)
- weights `.pt` (required). data.yaml (for parity; if missing, look for `args.yaml` next to the weights and read `data:`)
- `imgsz` (default: from args.yaml, else 640), precision `fp16` (default) or `int8`, batch 1
- target: `local` (default) or a fleet device name from `config.yaml` (Drishti's config; path in the vault CLAUDE.md)

## Local target
```bash
python3 <skill dir>/scripts/export_bench.py --weights <pt> --data <yaml> --imgsz 640 --precision fp16 --out <weights dir>/export
```
The script exports ONNX (opset 17, simplify, static shape), builds the engine with `trtexec`, benchmarks it, and runs `val` on both `.pt` and `.engine` for parity. It prints a JSON summary at the end.

## Jetson target
1. `rsync` the `.onnx` (export locally with `--onnx-only`) and the val subset to `~/drishti-export/` on the device.
2. On the device: `/usr/src/tensorrt/bin/trtexec --onnx=... --saveEngine=... --fp16 --memPoolSize=workspace:2048` (add `--int8 --calib=<cache>` for INT8).
3. Benchmark there with `trtexec --loadEngine=... --iterations=500 --avgRuns=100 --useSpinWait`. Record `nvpmodel -q` and whether `jetson_clocks` is on, because numbers are meaningless without the power mode.
4. Parity on the device needs ultralytics installed there. If it isn't, report latency only and mark parity as "not verified on device".

## Pass criteria
- mAP50-95 drop ≤ 0.5 pt for FP16 and ≤ 1.5 pt for INT8. If it's larger, investigate: layer precision fallbacks (`--verbose` build log), NMS placement, letterbox mismatch, calibration set not representative (needs ≥ 500 real site frames, not augmented train images).
- Report mean / p99 latency, throughput (qps), and GPU memory.

## Report
Summary line (pass/fail + latency). Table: format · precision · mAP50-95 · mAP50 · mean ms · p99 ms · qps. Then: build command used, TensorRT version, device + power mode, artifact paths, and any warnings from the build log worth acting on.
