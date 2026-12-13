"""
tools.py — the execution layer. Every real-world action lives here and is
gated by config.EXECUTION so agents stay planning-only until a capability is
explicitly enabled.

  write_file()   -> gate "generate_files": writes the generated CV project
  run_quality()  -> gate "quality_checks": ruff/mypy/bandit if installed
  run_benchmark()-> gate "benchmark": synthetic latency probe (no GPU/data)
  run_shell()    -> generic gated shell (used by the above)

train/deploy/live_monitor are intentionally NOT runnable here; their agents
emit commands + manifests instead.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import time

import config


def _gate(name: str) -> bool:
    return bool(config.EXECUTION.get(name, False))


# --------------------------------------------------------------------------- #
# Files
# --------------------------------------------------------------------------- #
def write_file(workspace: str, rel_path: str, content: str) -> str | None:
    """Write content to workspace/rel_path atomically. Returns rel_path if
    written, None if the gate is closed."""
    if not _gate("generate_files"):
        return None
    abspath = os.path.join(workspace, rel_path)
    os.makedirs(os.path.dirname(abspath), exist_ok=True)
    tmp = abspath + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(content)
    os.replace(tmp, abspath)   # atomic — never observe a half-written file
    return rel_path


# --------------------------------------------------------------------------- #
# Shell (generic, gated by caller's named capability)
# --------------------------------------------------------------------------- #
def run_shell(cmd: list[str], cwd: str, *, gate: str, timeout: int = 120) -> dict:
    if not _gate(gate):
        return {"ran": False, "reason": f"gate '{gate}' disabled", "cmd": " ".join(cmd)}
    exe = cmd[0]
    if shutil.which(exe) is None:
        return {"ran": False, "reason": f"'{exe}' not installed", "cmd": " ".join(cmd)}
    try:
        p = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, timeout=timeout)
        return {"ran": True, "cmd": " ".join(cmd), "code": p.returncode,
                "stdout": p.stdout[-4000:], "stderr": p.stderr[-2000:]}
    except subprocess.TimeoutExpired:
        return {"ran": True, "cmd": " ".join(cmd), "code": -1, "stdout": "", "stderr": "timeout"}


# --------------------------------------------------------------------------- #
# Quality
# --------------------------------------------------------------------------- #
def run_quality(workspace: str) -> dict:
    if not _gate("quality_checks"):
        return {"ran": False, "reason": "gate 'quality_checks' disabled"}
    results = {}
    results["ruff"] = run_shell(["ruff", "check", "."], workspace, gate="quality_checks")
    results["mypy"] = run_shell(["mypy", "--ignore-missing-imports", "."], workspace,
                                gate="quality_checks")
    results["bandit"] = run_shell(["bandit", "-q", "-r", "."], workspace, gate="quality_checks")
    ran = [r for r in results.values() if r.get("ran")]
    results["summary"] = {
        "tools_run": [k for k, v in results.items() if isinstance(v, dict) and v.get("ran")],
        "all_passed": all(r.get("code", 1) == 0 for r in ran) if ran else None,
    }
    return results


# --------------------------------------------------------------------------- #
# Benchmark — synthetic, dependency-free latency probe so it is always SAFE.
# --------------------------------------------------------------------------- #
def run_benchmark(target_latency_ms: float, iters: int = 200) -> dict:
    if not _gate("benchmark"):
        return {"ran": False, "reason": "gate 'benchmark' disabled"}
    # Simulate a fixed-cost inference step with a small matmul-like workload.
    samples = []
    for _ in range(iters):
        t0 = time.perf_counter()
        x = 0.0
        for i in range(2000):
            x += (i * 1.000001) ** 0.5
        samples.append((time.perf_counter() - t0) * 1000.0)
    samples.sort()
    p50 = samples[len(samples) // 2]
    p95 = samples[int(len(samples) * 0.95)]
    return {"ran": True, "note": "synthetic proxy (not the real model)",
            "p50_ms": round(p50, 3), "p95_ms": round(p95, 3),
            "target_ms": target_latency_ms,
            "meets_target_proxy": p95 <= max(target_latency_ms, 1.0)}
