#!/usr/bin/env python3
"""Compile an ONNX model to a DeepX .dxnn with dxcom, then benchmark it on the local DX-M1 NPU with run_model.

Prints one JSON summary on the last line. Never overwrites an existing .dxnn unless --force.
Example:
  python3 dx_compile_bench.py --onnx best.onnx --calib ~/datasets/site_frames --imgsz 640 --out ~/work/repos/dxnn/ppe
"""
import argparse
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path


def sh(cmd, timeout=3600):
    p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    return p.returncode, (p.stdout + p.stderr)


def make_config(path: Path, input_name: str, imgsz: int, calib: Path, n: int, method: str) -> None:
    cfg = {
        "inputs": {input_name: [1, 3, imgsz, imgsz]},
        "calibration_num": n,
        "calibration_method": method,
        "default_loader": {
            "dataset_path": str(calib),
            "file_extensions": ["jpeg", "jpg", "png", "JPEG"],
            "preprocessings": [
                # letterbox like Ultralytics (edge pad, gray 114); matches DeepX's own YOLO reference config
                {"resize": {"mode": "pad", "size": imgsz, "pad_location": "edge", "pad_value": [114, 114, 114]}},
                {"div": {"x": 255.0}},
                {"convertColor": {"form": "BGR2RGB"}},
                {"transpose": {"axis": [2, 0, 1]}},
                {"expandDim": {"axis": 0}},
            ],
        },
    }
    path.write_text(json.dumps(cfg, indent=2))


def onnx_input_name(onnx_path: Path) -> str:
    try:
        import onnx
        return onnx.load(str(onnx_path)).graph.input[0].name
    except Exception:
        return "images"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--onnx", required=True)
    ap.add_argument("--calib", required=True, help="folder of real site frames (>=100 images, not augmented train images)")
    ap.add_argument("--imgsz", type=int, default=640)
    ap.add_argument("--out", required=True)
    ap.add_argument("--calib-num", type=int, default=100)
    ap.add_argument("--method", default="ema", help="calibration method (ema|minmax)")
    ap.add_argument("--seconds", type=int, default=10, help="benchmark duration")
    ap.add_argument("--force", action="store_true")
    a = ap.parse_args()

    onnx, calib, out = Path(a.onnx).expanduser(), Path(a.calib).expanduser(), Path(a.out).expanduser()
    for need, p in (("onnx", onnx), ("calibration folder", calib)):
        if not p.exists():
            print(json.dumps({"status": "error", "error": f"{need} not found: {p}"}))
            return 2
    n_imgs = sum(1 for f in calib.rglob("*") if f.suffix.lower() in (".jpg", ".jpeg", ".png"))
    if n_imgs < a.calib_num:
        print(f"warning: only {n_imgs} calibration images (< {a.calib_num}); accuracy may suffer", file=sys.stderr)

    out.mkdir(parents=True, exist_ok=True)
    cfg = out / f"{onnx.stem}.dxcom.json"
    make_config(cfg, onnx_input_name(onnx), a.imgsz, calib, min(a.calib_num, max(n_imgs, 1)), a.method)

    dxnn = out / f"{onnx.stem}.dxnn"
    if dxnn.exists() and not a.force:
        print(f"{dxnn} exists; reusing (pass --force to rebuild)", file=sys.stderr)
        code, log = 0, ""
    else:
        if not shutil.which("dxcom"):
            print(json.dumps({"status": "error", "error": "dxcom not on PATH (pip install dx-com)"}))
            return 2
        code, log = sh(["dxcom", "-m", str(onnx), "-c", str(cfg), "-o", str(out), "--gen_log"])
        (out / "dxcom.stdout.log").write_text(log)
        # dxcom writes <model>.dxnn into the output dir; find whatever it produced
        found = sorted(out.glob("*.dxnn"), key=lambda p: p.stat().st_mtime)
        if found:
            dxnn = found[-1]

    summary = {"status": "ok" if code == 0 and dxnn.exists() else "compile_failed", "onnx": str(onnx),
               "dxnn": str(dxnn), "config": str(cfg), "calib_images": n_imgs, "imgsz": a.imgsz}
    if summary["status"] == "ok":
        code, bench = sh(["run_model", "-m", str(dxnn), "-t", str(a.seconds), "-v"], timeout=a.seconds + 120)
        (out / "run_model.log").write_text(bench)
        fps = re.search(r"FPS\s*:\s*([\d.]+)", bench)
        lat = re.search(r"Latency Average\s*:\s*([\d.]+)\s*ms", bench)
        npu = re.search(r"NPU Processing Time Average\s*:\s*([\d.]+)\s*ms", bench)
        summary.update({"bench_ok": code == 0, "fps": float(fps[1]) if fps else None,
                        "latency_ms": float(lat[1]) if lat else None, "npu_ms": float(npu[1]) if npu else None,
                        "bench_log": str(out / "run_model.log")})
    else:
        summary["tail"] = log[-1500:]
    print(json.dumps(summary))
    return 0 if summary["status"] == "ok" else 1


if __name__ == "__main__":
    sys.exit(main())
