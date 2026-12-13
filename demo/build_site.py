#!/usr/bin/env python3
"""Assemble the GitHub Pages demo into ./_site: the real dashboard (web/index.html), the replay shim and the interactive architecture diagram at /diagram/."""
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SITE = ROOT / "_site"
shutil.rmtree(SITE, ignore_errors=True)
SITE.mkdir()
html = (ROOT / "web" / "index.html").read_text()
assert html.count("<script>") >= 1
html = html.replace("<script>", '<script src="demo.js"></script>\n<script>', 1)
(SITE / "index.html").write_text(html)
for name in ("demo.js", "fixtures.json"):
    shutil.copy(ROOT / "demo" / name, SITE / name)
diagram = SITE / "diagram"
diagram.mkdir()
shutil.copy(ROOT / "docs" / "architecture.html", diagram / "index.html")
(SITE / ".nojekyll").touch()
print("site ready:", sorted(p.name for p in SITE.iterdir()))
