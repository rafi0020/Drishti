#!/usr/bin/env python3
"""YOLO dataset auditor (detect / OBB / segment). Stdlib only; Pillow optional for size + corruption checks.

    python3 audit_yolo.py <data.yaml | dataset root> [--json out.json] [--sample N] [--imgsz 640]
"""
from __future__ import annotations

import argparse
import collections
import hashlib
import json
import random
import sys
from pathlib import Path

IMG_EXT = {".jpg", ".jpeg", ".png", ".bmp", ".webp", ".tif", ".tiff"}


def load_yaml(p: Path) -> dict:
    try:
        import yaml
        return yaml.safe_load(p.read_text()) or {}
    except ImportError:  # tiny fallback parser for the common data.yaml shape
        out, names = {}, {}
        for line in p.read_text().splitlines():
            if ":" in line and not line.startswith(" "):
                k, v = line.split(":", 1)
                out[k.strip()] = v.strip().strip("'\"")
            elif line.strip() and ":" in line:
                k, v = line.split(":", 1)
                if k.strip().isdigit():
                    names[int(k.strip())] = v.strip().strip("'\"")
        if names:
            out["names"] = names
        return out


def resolve(arg: str) -> tuple[Path, dict[str, list[Path]], list[str]]:
    p = Path(arg).expanduser().resolve()
    yml = p if p.suffix in {".yaml", ".yml"} else next((q for q in [p / "data.yaml", p / "dataset.yaml"] if q.exists()), None)
    names: list[str] = []
    splits: dict[str, list[Path]] = {}
    if yml:
        cfg = load_yaml(yml)
        root = Path(cfg.get("path") or yml.parent)
        if not root.is_absolute():
            root = (yml.parent / root).resolve()
        n = cfg.get("names", [])
        names = [n[k] for k in sorted(n)] if isinstance(n, dict) else list(n)
        for split in ("train", "val", "test"):
            v = cfg.get(split)
            if not v:
                continue
            for item in (v if isinstance(v, list) else [v]):
                q = Path(item)
                q = q if q.is_absolute() else root / q
                splits.setdefault(split, []).append(q)
        return root, splits, names
    for split in ("train", "val", "valid", "test"):
        for cand in (p / "images" / split, p / split / "images"):
            if cand.exists():
                splits.setdefault("val" if split == "valid" else split, []).append(cand)
    return p, splits, names


def list_images(src: Path) -> list[Path]:
    if src.is_file() and src.suffix == ".txt":
        return [Path(l.strip()) for l in src.read_text().splitlines() if l.strip()]
    return sorted(q for q in src.rglob("*") if q.suffix.lower() in IMG_EXT)


def label_for(img: Path) -> Path:
    parts = list(img.parts)
    for i in range(len(parts) - 1, -1, -1):
        if parts[i] == "images":
            parts[i] = "labels"
            break
    return Path(*parts).with_suffix(".txt")


def md5(p: Path) -> str:
    h = hashlib.md5()
    with p.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def poly_area(xy: list[float]) -> float:
    pts = list(zip(xy[0::2], xy[1::2]))
    return abs(sum(x1 * y2 - x2 * y1 for (x1, y1), (x2, y2) in zip(pts, pts[1:] + pts[:1]))) / 2


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("dataset")
    ap.add_argument("--json")
    ap.add_argument("--sample", type=int, default=0)
    ap.add_argument("--imgsz", type=int, default=640)
    a = ap.parse_args()

    root, splits, names = resolve(a.dataset)
    if not splits:
        print(f"No splits found under {root}", file=sys.stderr)
        return 2
    try:
        from PIL import Image
    except ImportError:
        Image = None

    nc = len(names) or None
    tiny_thr = (4 / a.imgsz) ** 2
    report: dict = {"root": str(root), "names": names, "splits": {}, "issues": collections.defaultdict(list)}
    hashes: dict[str, list[tuple[str, str]]] = collections.defaultdict(list)
    fmt_counter = collections.Counter()

    for split, sources in splits.items():
        imgs = [i for s in sources for i in list_images(s)]
        if a.sample and len(imgs) > a.sample:
            random.seed(0)
            imgs = random.sample(imgs, a.sample)
        s = {"images": len(imgs), "labelled": 0, "empty": 0, "missing_label": 0, "instances": 0,
             "invalid_lines": 0, "tiny": 0, "corrupt": 0, "classes": collections.Counter(), "sizes": collections.Counter()}
        label_set = set()
        for img in imgs:
            hashes[md5(img)].append((split, str(img)))
            if Image is not None:
                try:
                    with Image.open(img) as im:
                        im.verify()
                    with Image.open(img) as im:
                        s["sizes"][f"{im.width}x{im.height}"] += 1
                except Exception:
                    s["corrupt"] += 1
                    report["issues"]["corrupt"].append(str(img))
            lab = label_for(img)
            label_set.add(lab)
            if not lab.exists():
                s["missing_label"] += 1
                if len(report["issues"]["missing_label"]) < 50:
                    report["issues"]["missing_label"].append(str(img))
                continue
            lines = [l.split() for l in lab.read_text().splitlines() if l.strip()]
            if not lines:
                s["empty"] += 1
                continue
            s["labelled"] += 1
            for ln, parts in enumerate(lines, 1):
                try:
                    cls, vals = int(float(parts[0])), [float(v) for v in parts[1:]]
                except ValueError:
                    s["invalid_lines"] += 1
                    report["issues"]["parse_error"].append(f"{lab}:{ln}")
                    continue
                kind = "detect" if len(vals) == 4 else "obb" if len(vals) == 8 else "segment" if len(vals) >= 6 and len(vals) % 2 == 0 else "bad"
                fmt_counter[kind] += 1
                problem = None
                if kind == "bad":
                    problem = f"{len(vals)} coords"
                elif nc is not None and not 0 <= cls < nc:
                    problem = f"class {cls} >= nc {nc}"
                elif any(v < -1e-3 or v > 1 + 1e-3 for v in vals):
                    problem = "coord outside [0,1]"
                else:
                    area = vals[2] * vals[3] if kind == "detect" else poly_area(vals)
                    if area <= 0:
                        problem = "zero area"
                    elif area < tiny_thr:
                        s["tiny"] += 1
                if problem:
                    s["invalid_lines"] += 1
                    if len(report["issues"]["invalid"]) < 100:
                        report["issues"]["invalid"].append(f"{lab}:{ln} {problem}")
                    continue
                s["instances"] += 1
                s["classes"][cls] += 1
        lab_dirs = {l.parent for l in label_set}
        orphans = [str(t) for d in lab_dirs if d.exists() for t in d.glob("*.txt") if t not in label_set]
        s["orphan_labels"] = len(orphans)
        report["issues"]["orphan_labels"] += orphans[:50]
        s["classes"] = {(names[k] if names and k < len(names) else str(k)): v for k, v in sorted(s["classes"].items())}
        s["sizes"] = dict(s["sizes"].most_common(5))
        report["splits"][split] = s

    dups_within, leakage = 0, []
    for h, occ in hashes.items():
        if len(occ) > 1:
            if len({sp for sp, _ in occ}) > 1:
                leakage.append([p for _, p in occ])
            else:
                dups_within += len(occ) - 1
    report["duplicates_within_split"] = dups_within
    report["leakage_groups"] = len(leakage)
    report["issues"]["leakage"] = leakage[:50]
    report["label_format"] = dict(fmt_counter)
    report["issues"] = dict(report["issues"])

    # ── markdown summary ──
    print(f"# Audit: {root}\n")
    print(f"label formats: {dict(fmt_counter)} · classes: {len(names) or '?'}\n")
    print("| split | images | labelled | empty | missing lbl | orphan lbl | instances | invalid | tiny | corrupt |")
    print("|---|---|---|---|---|---|---|---|---|---|")
    for sp, s in report["splits"].items():
        print(f"| {sp} | {s['images']} | {s['labelled']} | {s['empty']} | {s['missing_label']} | {s['orphan_labels']} | "
              f"{s['instances']} | {s['invalid_lines']} | {s['tiny']} | {s['corrupt']} |")
    print(f"\nduplicates within split: {dups_within} · cross-split leakage groups: {len(leakage)}")
    all_cls = collections.Counter()
    for s in report["splits"].values():
        all_cls.update(s["classes"])
    if all_cls:
        top = max(all_cls.values())
        print("\n| class | instances | share of max |\n|---|---|---|")
        for c, v in all_cls.most_common():
            flag = " ⚠" if v < 0.05 * top or v < 300 else ""
            print(f"| {c} | {v} | {v / top:.1%}{flag} |")
    if a.json:
        Path(a.json).write_text(json.dumps(report, indent=2, default=str))
        print(f"\nfull JSON: {a.json}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
