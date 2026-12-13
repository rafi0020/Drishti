"""
knowledge_index.py — extract reusable code patterns from a Python source tree.

Read-only: walks the tree and parses .py files with ast; never writes into the
indexed repository.
"""

from __future__ import annotations

import ast
import os
import re

SKIP_DIR_NAMES = {
    ".git",
    "__pycache__",
    ".venv",
    "venv",
    "node_modules",
    "workspace",
    ".chroma",
    ".pytest_cache",
    ".mypy_cache",
    ".ruff_cache",
    "dist",
    "build",
}

_ID_PREFIX = "repo:"


def extract_patterns(root: str) -> list[dict]:
    """Return pattern dicts {id, tags, summary} from all .py files under root."""
    root = os.path.abspath(root)
    patterns: list[dict] = []
    seen: set[str] = set()

    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(
            d for d in dirnames
            if d not in SKIP_DIR_NAMES and not d.endswith(".egg-info")
        )
        for filename in sorted(filenames):
            if not filename.endswith(".py"):
                continue
            path = os.path.join(dirpath, filename)
            rel = os.path.relpath(path, root).replace(os.sep, "/")
            try:
                source = open(path, encoding="utf-8").read()
                tree = ast.parse(source, filename=rel)
            except (SyntaxError, UnicodeDecodeError, OSError):
                continue
            for item in _patterns_from_tree(tree, rel):
                if item["id"] in seen:
                    continue
                seen.add(item["id"])
                patterns.append(item)
    return patterns


def _patterns_from_tree(tree: ast.Module, rel: str) -> list[dict]:
    out: list[dict] = []
    mod_doc = ast.get_docstring(tree)
    if mod_doc and mod_doc.strip():
        out.append(_make_item(rel, "__module__", mod_doc, kind="module"))
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            out.append(_make_item(rel, node.name, ast.get_docstring(node), kind="function"))
        elif isinstance(node, ast.ClassDef):
            out.append(_make_item(rel, node.name, ast.get_docstring(node), kind="class"))
            out.extend(_patterns_from_class(node, rel, node.name))
    return out


def _patterns_from_class(node: ast.ClassDef, rel: str, class_name: str) -> list[dict]:
    out: list[dict] = []
    for child in node.body:
        if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
            qual = f"{class_name}.{child.name}"
            out.append(_make_item(rel, qual, ast.get_docstring(child), kind="method"))
    return out


def _make_item(rel: str, qualname: str, doc: str | None, *, kind: str) -> dict:
    doc = (doc or "").strip()
    first_line = doc.split("\n")[0].strip() if doc else f"{kind} {qualname}"
    summary = f"{rel}:{qualname} — {first_line}"
    tag_source = " ".join((rel, qualname, doc, kind))
    tags = _token_tags(tag_source)
    item_id = f"{_ID_PREFIX}{rel}:{qualname}"
    return {"id": item_id, "tags": tags, "summary": summary}


def _token_tags(text: str) -> list[str]:
    raw = re.findall(r"[a-z0-9]+", text.lower().replace("-", " ").replace("_", " "))
    seen: list[str] = []
    for tok in raw:
        if len(tok) < 3 or tok in seen:
            continue
        seen.append(tok)
        if len(seen) >= 16:
            break
    return seen
