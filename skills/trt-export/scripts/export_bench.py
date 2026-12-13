#!/usr/bin/env python3
"""ONNX → TensorRT export, trtexec benchmark, and .pt vs .engine val parity (Ultralytics models).

    python3 export_bench.py --weights best.pt --data data.yaml --imgsz 640 --precision fp16 --out export/
    python3 export_bench.py --weights best.pt --onnx-only --out export/
"""
from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path


def trtexec_bin() -> str | None:
    return shutil.which("trtexec") or next((p for p in ["/usr/src/tensorrt/bin/trtexec"] if Path(p).exists()), None)


def sh(cmd: list[str], log: Path) -> str:
    print("$", " ".join(cmd), flush=True)
    p = subprocess.run(cmd, capture_output=True, text=True)
    log.write_text(p.stdout + p.stderr)
    if p.returncode != 0:
        print((p.stdout + p.stderr)[-3000:], file=sys.stderr)
        raise SystemExit(f"command failed: {cmd[0]} (log {log})")
    return p.stdout + p.stderr


def parse_bench(out: str) -> dict:
    def grab(rx):
        m = re.search(rx, out)
        return float(m.group(1)) if m else None
    return {"qps": grab(r"Throughput: ([\d.]+) qps"),
            "mean_ms": grab(r"Latency: min = [\d.]+ ms, max = [\d.]+ ms, mean = ([\d.]+) ms"),
            "p99_ms": grab(r"Latency:.*percentile\(99%\) = ([\d.]+) ms"),
            "gpu_compute_mean_ms": grab(r"GPU Compute Time: min = [\d.]+ ms, max = [\d.]+ ms, mean = ([\d.]+) ms")}


def val(model_path: str, data: str, imgsz: int) -> dict:
    from ultralytics import YOLO
    m = YOLO(model_path, task=None)
    r = m.val(data=data, imgsz=imgsz, batch=1, verbose=False, plots=False)
    return {"map": round(float(r.box.map), 4), "map50": round(float(r.box.map50), 4)}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--weights", required=True)
    ap.add_argument("--data")
    ap.add_argument("--imgsz", type=int, default=640)
    ap.add_argument("--precision", choices=["fp16", "int8", "fp32"], default="fp16")
    ap.add_argument("--calib-cache", help="INT8 calibration cache (else INT8 runs uncalibrated = perf test only)")
    ap.add_argument("--out", default="export")
    ap.add_argument("--opset", type=int, default=17)
    ap.add_argument("--onnx-only", action="store_true")
    ap.add_argument("--skip-parity", action="store_true")
    a = ap.parse_args()

    out = Path(a.out).expanduser()
    out.mkdir(parents=True, exist_ok=True)
    w = Path(a.weights).expanduser().resolve()
    stem = f"{w.stem}_{a.imgsz}"
    result: dict = {"weights": str(w), "imgsz": a.imgsz, "precision": a.precision}

    from ultralytics import YOLO
    onnx = Path(YOLO(str(w)).export(format="onnx", imgsz=a.imgsz, opset=a.opset, simplify=True, dynamic=False))
    onnx_dst = out / f"{stem}.onnx"
    shutil.move(str(onnx), onnx_dst)
    result["onnx"] = str(onnx_dst)
    if a.onnx_only:
        print(json.dumps(result, indent=2))
        return 0

    tx = trtexec_bin()
    if not tx:
        raise SystemExit("trtexec not found (install TensorRT, or add /usr/src/tensorrt/bin to PATH)")
    engine = out / f"{stem}_{a.precision}.engine"
    build = [tx, f"--onnx={onnx_dst}", f"--saveEngine={engine}", "--memPoolSize=workspace:4096"]
    if a.precision == "fp16":
        build.append("--fp16")
    elif a.precision == "int8":
        build += ["--int8", "--fp16"] + ([f"--calib={a.calib_cache}"] if a.calib_cache else [])
        if not a.calib_cache:
            result["warning"] = "INT8 without calibration cache: latency numbers valid, accuracy NOT representative"
    build_log = sh(build, out / f"{stem}_{a.precision}.build.log")
    tv = re.search(r"TensorRT version: ([\d.]+)", build_log) or re.search(r"\[TensorRT v(\d+)\]", build_log)
    result["tensorrt"] = tv.group(1) if tv else "?"
    result["engine"] = str(engine)

    bench = sh([tx, f"--loadEngine={engine}", "--iterations=500", "--avgRuns=100", "--warmUp=1000", "--useSpinWait"],
               out / f"{stem}_{a.precision}.bench.log")
    result["bench"] = parse_bench(bench)

    if a.data and not a.skip_parity:
        # Ultralytics needs its own engine metadata to val an engine; export through it for parity runs.
        ul_engine = YOLO(str(w)).export(format="engine", imgsz=a.imgsz, half=a.precision == "fp16",
                                        int8=a.precision == "int8", data=a.data if a.precision == "int8" else None)
        result["parity"] = {"pt": val(str(w), a.data, a.imgsz), "engine": val(str(ul_engine), a.data, a.imgsz)}
        d = result["parity"]["pt"]["map"] - result["parity"]["engine"]["map"]
        limit = 0.015 if a.precision == "int8" else 0.005
        result["parity"]["map_drop"] = round(d, 4)
        result["parity"]["pass"] = d <= limit
    print(json.dumps(result, indent=2))
    (out / f"{stem}_{a.precision}.summary.json").write_text(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
