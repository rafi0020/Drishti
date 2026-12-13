#!/usr/bin/env python3
"""Sample nvidia-smi for a fixed window; write CSV and print a summary (mean/p95 util, peak memory, clocks, power).

    python3 gpu_sampler.py --seconds 60 --interval-ms 200 --csv gpu.csv
"""
from __future__ import annotations

import argparse
import csv
import statistics
import subprocess
import sys
import time

FIELDS = "timestamp,index,utilization.gpu,utilization.memory,memory.used,memory.total,temperature.gpu,power.draw,clocks.sm,clocks_throttle_reasons.active"


def pct(xs: list[float], q: float) -> float:
    xs = sorted(xs)
    return xs[min(len(xs) - 1, int(q * len(xs)))] if xs else 0.0


def num(v: str) -> float | None:
    try:
        return float(v)
    except ValueError:
        return None


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--seconds", type=float, default=60)
    ap.add_argument("--interval-ms", type=int, default=200)
    ap.add_argument("--csv", default="gpu_samples.csv")
    a = ap.parse_args()
    p = subprocess.Popen(["nvidia-smi", f"--query-gpu={FIELDS}", "--format=csv,noheader,nounits", f"-lms={a.interval_ms}"],
                         stdout=subprocess.PIPE, text=True)
    rows, end = [], time.time() + a.seconds
    try:
        for line in p.stdout:
            rows.append([c.strip() for c in line.split(",")])
            if time.time() >= end:
                break
    finally:
        p.terminate()
    if not rows:
        print("no samples (is nvidia-smi available?)", file=sys.stderr)
        return 2
    with open(a.csv, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(FIELDS.split(","))
        w.writerows(rows)
    by_gpu: dict[str, list[list[str]]] = {}
    for r in rows:
        by_gpu.setdefault(r[1], []).append(r)
    print(f"{len(rows)} samples over {a.seconds:.0f}s → {a.csv}")
    for idx, rs in by_gpu.items():
        util = [x for r in rs if (x := num(r[2])) is not None]
        mem = [x for r in rs if (x := num(r[4])) is not None]
        pw = [x for r in rs if (x := num(r[7])) is not None]
        thr = sum(1 for r in rs if r[9] not in ("0x0000000000000000", "Not Active", "[N/A]"))
        print(f"GPU{idx}: util mean {statistics.mean(util):.0f}% p95 {pct(util, .95):.0f}% min {min(util):.0f}% · "
              f"mem peak {max(mem) / 1024:.2f}/{float(rs[0][5]) / 1024:.1f} GB · "
              f"power mean {statistics.mean(pw) if pw else 0:.0f} W · throttled samples {thr}/{len(rs)}")
        idle = sum(1 for u in util if u < 30) / len(util)
        if idle > 0.3:
            print(f"  → GPU under 30% for {idle:.0%} of samples: the bottleneck is upstream (decode/preprocess/locks), not the model")
    return 0


if __name__ == "__main__":
    sys.exit(main())
