#!/usr/bin/env python3
"""Compare Ultralytics run dirs from results.csv + args.yaml. Stdlib only.

    python3 compare_runs.py runs/detect/exp1 runs/detect/exp2 [--json out.json]
    python3 compare_runs.py runs/detect          # every subdir with results.csv
"""
from __future__ import annotations

import argparse
import csv
import json
import sys
from pathlib import Path

KEYS = {"map": ["metrics/mAP50-95(B)", "metrics/mAP50-95(M)", "metrics/mAP50-95(P)"],
        "map50": ["metrics/mAP50(B)", "metrics/mAP50(M)", "metrics/mAP50(P)"],
        "p": ["metrics/precision(B)", "metrics/precision(M)"], "r": ["metrics/recall(B)", "metrics/recall(M)"],
        "tl": ["train/box_loss"], "vl": ["val/box_loss"]}


def col(row: dict, key: str) -> float | None:
    for k in KEYS[key]:
        if k in row and row[k] not in ("", "nan"):
            return float(row[k])
    return None


def args_of(run: Path) -> dict:
    f = run / "args.yaml"
    out = {}
    if f.exists():
        for line in f.read_text().splitlines():
            if ":" in line:
                k, v = line.split(":", 1)
                out[k.strip()] = v.strip()
    return out


def analyse(run: Path) -> dict:
    with (run / "results.csv").open() as fh:
        rows = [{k.strip(): v.strip() for k, v in r.items()} for r in csv.DictReader(fh)]
    if not rows:
        return {"run": str(run), "error": "empty results.csv"}
    maps = [col(r, "map") or 0 for r in rows]
    best = max(range(len(rows)), key=lambda i: maps[i])
    n = len(rows)
    tail = max(2, n // 5)
    tl, vl = [col(r, "tl") for r in rows], [col(r, "vl") for r in rows]
    overfit = None not in tl[-tail:] + vl[-tail:] and vl[-1] > vl[-tail] * 1.02 and tl[-1] < tl[-tail]
    still_rising = n >= 10 and maps[-1] > maps[-10] + 0.003
    a = args_of(run)
    return {"run": str(run), "epochs": n, "best_epoch": best + 1, "best_map": round(maps[best], 4),
            "best_map50": round(col(rows[best], "map50") or 0, 4), "best_p": round(col(rows[best], "p") or 0, 4),
            "best_r": round(col(rows[best], "r") or 0, 4), "final_map": round(maps[-1], 4),
            "overfit_signal": bool(overfit), "still_improving": bool(still_rising),
            "model": a.get("model"), "imgsz": a.get("imgsz"), "batch": a.get("batch"), "lr0": a.get("lr0"),
            "data": a.get("data"), "weights": str(run / "weights" / "best.pt") if (run / "weights/best.pt").exists() else None}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("runs", nargs="+")
    ap.add_argument("--json")
    a = ap.parse_args()
    dirs: list[Path] = []
    for r in a.runs:
        p = Path(r).expanduser()
        dirs += [p] if (p / "results.csv").exists() else sorted(q.parent for q in p.rglob("results.csv"))
    if not dirs:
        print("no results.csv found", file=sys.stderr)
        return 2
    res = sorted((analyse(d) for d in dirs), key=lambda x: x.get("best_map", 0), reverse=True)
    print("| run | model | imgsz | epochs | best ep | mAP50-95 | mAP50 | P | R | final mAP | flags |")
    print("|---|---|---|---|---|---|---|---|---|---|---|")
    for x in res:
        if "error" in x:
            print(f"| {x['run']} | error: {x['error']} |")
            continue
        flags = " ".join(f for f, on in [("overfit", x["overfit_signal"]), ("still-rising", x["still_improving"])] if on)
        print(f"| {Path(x['run']).name} | {x['model']} | {x['imgsz']} | {x['epochs']} | {x['best_epoch']} | {x['best_map']} | "
              f"{x['best_map50']} | {x['best_p']} | {x['best_r']} | {x['final_map']} | {flags} |")
    if a.json:
        Path(a.json).write_text(json.dumps(res, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
