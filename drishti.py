#!/usr/bin/env python3
"""
DRISHTI — agentic OS for CV / AI production work.

One process, one file. config.yaml is the only control surface.

    Tier 1  rules + saved data, no AI          ("what are my priorities?", "gpu status")
    Tier 2  local fast model via Ollama         ("what did the last radar say about RF-DETR?")
    Tier 3  agent CLI job (Claude Code / Antigravity / Codex) running a skill or a free task

Everything lands in the Obsidian vault: conversations → raw/, Tier-3 reports → outputs/.

Usage:
    python drishti.py serve                 # bridge + dashboard + scheduler
    python drishti.py ask "gpu status"      # talk to a running bridge
    python drishti.py skill dataset-audit "~/data/ppe-v7"
    python drishti.py jobs | doctor | reload
"""
from __future__ import annotations

import argparse
import asyncio
import collections
import contextlib
import datetime as dt
import json
import os
import re
import shlex
import shutil
import signal
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import yaml

HERE = Path(__file__).resolve().parent
CONFIG_PATH = Path(os.environ.get("DRISHTI_CONFIG", HERE / "config.yaml"))
VERSION = "1.0.0"


# ════════════════════════════════════════════════════════════════════════════
#  Config
# ════════════════════════════════════════════════════════════════════════════
class Config:
    def __init__(self, path: Path):
        self.path = Path(path).resolve()
        self.reload()

    def _p(self, p: str) -> Path:
        q = Path(os.path.expanduser(str(p)))
        return q if q.is_absolute() else (self.path.parent / q).resolve()

    def reload(self) -> None:
        raw = yaml.safe_load(self.path.read_text()) or {}
        self.raw = raw
        self.system = raw.get("system", {})
        paths = raw.get("paths", {})
        self.vault = self._p(paths.get("vault", "~/Drishti-Vault"))
        self.repos = self._p(paths.get("repos", "~/work/repos"))
        self.skills_dir = self._p(paths.get("skills", "./skills"))
        self.models_dir = self._p(paths.get("models", "./models"))
        self.state_dir = self._p(paths.get("state", "./state"))
        self.router = raw.get("router", {})
        self.agents = raw.get("agents", {})
        self.usage = raw.get("usage", {})
        self.schedule = raw.get("schedule", []) or []
        self.fleet = raw.get("devices") or raw.get("fleet") or []
        self.voice = raw.get("voice", {})
        self.dashboard = raw.get("dashboard", {})
        self.tz = ZoneInfo(self.system.get("timezone", "UTC"))
        self.state_dir.mkdir(parents=True, exist_ok=True)

    @property
    def agent_names(self) -> list[str]:
        return [k for k, v in self.agents.items() if isinstance(v, dict) and "cmd" in v]

    def now(self) -> dt.datetime:
        return dt.datetime.now(self.tz)


CFG = Config(CONFIG_PATH)


# ════════════════════════════════════════════════════════════════════════════
#  State DB (jobs, usage, key/value)
# ════════════════════════════════════════════════════════════════════════════
class DB:
    def __init__(self, path: Path):
        self.lock = threading.Lock()
        schema = """
        CREATE TABLE IF NOT EXISTS jobs(
            id TEXT PRIMARY KEY, created REAL, started REAL, ended REAL,
            tier INT, agent TEXT, skill TEXT, prompt TEXT, status TEXT,
            report TEXT, cost REAL DEFAULT 0, source TEXT, summary TEXT);
        CREATE TABLE IF NOT EXISTS kv(key TEXT PRIMARY KEY, value TEXT);
        """
        try:
            self.con = sqlite3.connect(path, check_same_thread=False)
            self.con.row_factory = sqlite3.Row
            self.con.execute("PRAGMA journal_mode=WAL")
            self.con.executescript(schema)
        except sqlite3.OperationalError:     # read-only filesystem (an agent sandbox): the CLI client needs no state
            self.con = sqlite3.connect(":memory:", check_same_thread=False)
            self.con.row_factory = sqlite3.Row
            self.con.executescript(schema)

    def mark_interrupted(self) -> None:
        """A crash mid-job leaves rows 'running' forever. Called once by the server at boot, never by CLI clients."""
        self.exec("UPDATE jobs SET status='interrupted', ended=COALESCE(ended, started, created) WHERE status IN ('queued','running')")

    def exec(self, sql: str, args: tuple = ()) -> None:
        with self.lock:
            self.con.execute(sql, args)
            self.con.commit()

    def all(self, sql: str, args: tuple = ()) -> list[dict]:
        with self.lock:
            return [dict(r) for r in self.con.execute(sql, args).fetchall()]

    def one(self, sql: str, args: tuple = ()) -> dict | None:
        rows = self.all(sql, args)
        return rows[0] if rows else None

    def get(self, key: str, default: str | None = None) -> str | None:
        r = self.one("SELECT value FROM kv WHERE key=?", (key,))
        return r["value"] if r else default

    def set(self, key: str, value: str) -> None:
        self.exec("INSERT INTO kv(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                  (key, value))


DBI = DB(CFG.state_dir / "drishti.db")


# ════════════════════════════════════════════════════════════════════════════
#  Vault (Obsidian) — raw/ wiki/ outputs/
# ════════════════════════════════════════════════════════════════════════════
CHECKBOX = re.compile(r"^(\s*)- \[( |x|X)\] (.+)$")


class Vault:
    @property
    def root(self) -> Path:
        return CFG.vault

    def ensure(self) -> None:
        for sub in ("raw/inbox", "raw/conversations", "wiki/projects", "outputs"):
            (self.root / sub).mkdir(parents=True, exist_ok=True)
        d = self.root / "wiki/directives.md"
        if not d.exists():
            d.write_text("# Directives\n\n## Today\n\n- [ ] Review the morning radar\n")

    def rel(self, p: Path) -> str:
        try:
            return str(p.resolve().relative_to(self.root.resolve()))
        except ValueError:
            return str(p)

    def safe(self, rel: str) -> Path:
        p = (self.root / rel).resolve()
        if self.root.resolve() not in p.parents and p != self.root.resolve():
            raise ValueError("path escapes vault")
        return p

    # ── outputs ──
    def report_path(self, slug: str, job_id: str) -> Path:
        now = CFG.now()
        slug = re.sub(r"[^a-z0-9]+", "-", slug.lower()).strip("-")[:48] or "task"
        return self.root / "outputs" / f"{now:%Y}" / f"{now:%m}" / f"{now:%Y-%m-%d}-{slug}-{job_id}.md"

    def latest_outputs(self, n: int = 8) -> list[dict]:
        files = sorted((self.root / "outputs").rglob("*.md"), key=lambda p: p.stat().st_mtime, reverse=True)[:n]
        out = []
        for f in files:
            out.append({"path": self.rel(f), "title": f.stem, "mtime": f.stat().st_mtime,
                        "summary": first_summary(f.read_text(errors="ignore"))})
        return out

    # ── raw capture ──
    def log_turn(self, source: str, user: str, tier: int, reply: str, agent: str = "") -> None:
        now = CFG.now()
        f = self.root / "raw/conversations" / f"{now:%Y-%m-%d}.md"
        if not f.exists():
            f.write_text(f"---\ntype: conversation-log\ndate: {now:%Y-%m-%d}\n---\n\n")
        tag = f"T{tier}" + (f"·{agent}" if agent else "")
        with f.open("a") as fh:
            fh.write(f"### {now:%H:%M} · {source} · {tag}\n**You:** {user.strip()}\n\n"
                     f"**Drishti:** {reply.strip()}\n\n")

    def capture(self, text: str, title: str | None = None) -> Path:
        now = CFG.now()
        slug = re.sub(r"[^a-z0-9]+", "-", (title or text[:40]).lower()).strip("-") or "note"
        f = self.root / "raw/inbox" / f"{now:%Y-%m-%d-%H%M}-{slug}.md"
        f.write_text(f"---\ntype: capture\ncreated: {now.isoformat(timespec='seconds')}\n---\n\n{text.strip()}\n")
        return f

    # ── directives (markdown checkboxes, edited in Obsidian or the dashboard) ──
    def directives(self) -> list[dict]:
        f = self.root / "wiki/directives.md"
        if not f.exists():
            return []
        items = []
        for i, line in enumerate(f.read_text().splitlines()):
            m = CHECKBOX.match(line)
            if m:
                items.append({"line": i, "done": m.group(2).lower() == "x", "text": m.group(3)})
        return items

    def toggle_directive(self, line_no: int) -> None:
        f = self.root / "wiki/directives.md"
        lines = f.read_text().splitlines()
        m = CHECKBOX.match(lines[line_no])
        if not m:
            raise ValueError("not a checkbox line")
        mark = " " if m.group(2).lower() == "x" else "x"
        lines[line_no] = f"{m.group(1)}- [{mark}] {m.group(3)}"
        f.write_text("\n".join(lines) + "\n")

    def add_directive(self, text: str) -> None:
        f = self.root / "wiki/directives.md"
        body = f.read_text() if f.exists() else "# Directives\n\n## Today\n\n"
        f.write_text(body.rstrip("\n") + f"\n- [ ] {text.strip()}\n")

    # ── keyword search over wiki + outputs (context for Tier 2) ──
    def search(self, query: str, k: int = 5, max_files: int = 600) -> list[dict]:
        words = {w for w in re.findall(r"[a-z0-9][a-z0-9\-_.]{2,}", query.lower())} - STOPWORDS
        if not words:
            return []
        files: list[Path] = []
        for sub in ("wiki", "outputs"):
            files += list((self.root / sub).rglob("*.md"))
        files = sorted(files, key=lambda p: p.stat().st_mtime, reverse=True)[:max_files]
        hits = []
        for f in files:
            text = f.read_text(errors="ignore")
            low = text.lower()
            score = sum(low.count(w) for w in words) + 3 * sum(w in f.stem.lower() for w in words)
            if score:
                hits.append((score, f, text))
        hits.sort(key=lambda h: h[0], reverse=True)
        out = []
        for score, f, text in hits[:k]:
            lines = text.splitlines()
            best = max(range(len(lines)), key=lambda i: sum(w in lines[i].lower() for w in words), default=0)
            snippet = "\n".join(lines[max(0, best - 6): best + 14])
            out.append({"path": self.rel(f), "score": score, "snippet": snippet[:1500]})
        return out


STOPWORDS = {"the", "and", "for", "what", "with", "that", "this", "from", "about", "did", "does", "have",
             "are", "was", "how", "can", "you", "my", "our", "last", "latest", "say", "said", "tell", "show"}


def first_summary(text: str) -> str:
    body = re.sub(r"^---\n.*?\n---\n", "", text, flags=re.S)
    for line in body.splitlines():
        s = line.strip().lstrip(">").strip()
        if s and not s.startswith("#") and not s.startswith("|") and not s.startswith("```"):
            return s[:220]
    return ""


VAULT = Vault()


# ════════════════════════════════════════════════════════════════════════════
#  Skills — skills/<name>/SKILL.md (Agent Skills format, shared with Claude Code/Codex)
# ════════════════════════════════════════════════════════════════════════════
@dataclass
class Skill:
    name: str
    description: str
    body: str
    dir: Path
    meta: dict = field(default_factory=dict)

    def public(self) -> dict:
        return {"name": self.name, "description": self.description,
                "agent": self.meta.get("agent"), "inputs": self.meta.get("inputs", ""),
                "label": self.meta.get("label") or self.name.replace("-", " ").title()}


def load_skills() -> dict[str, Skill]:
    skills: dict[str, Skill] = {}
    if not CFG.skills_dir.exists():
        return skills
    for f in sorted(CFG.skills_dir.glob("*/SKILL.md")):
        m = re.match(r"^---\n(.*?)\n---\n(.*)$", f.read_text(), flags=re.S)
        if not m:
            continue
        try:
            fm = yaml.safe_load(m.group(1)) or {}
        except yaml.YAMLError as e:      # one broken skill must not stop the whole bridge
            print(f"warning: skipping {f.parent.name}: bad frontmatter ({str(e).splitlines()[0]})", file=sys.stderr)
            continue
        name = fm.get("name") or f.parent.name
        skills[name] = Skill(name=name, description=str(fm.get("description", "")).strip(),
                             body=m.group(2).strip(), dir=f.parent, meta=fm.get("metadata", {}) or {})
    return skills


SKILLS = load_skills()


# ════════════════════════════════════════════════════════════════════════════
#  System probes (cached)
# ════════════════════════════════════════════════════════════════════════════
_cache: dict[str, tuple[float, Any]] = {}


def cached(key: str, ttl: float, fn):
    hit = _cache.get(key)
    if hit and time.time() - hit[0] < ttl:
        return hit[1]
    val = fn()
    _cache[key] = (time.time(), val)
    return val


def run(cmd: list[str], timeout: float = 5) -> tuple[int, str]:
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        return p.returncode, (p.stdout + p.stderr).strip()
    except (FileNotFoundError, subprocess.TimeoutExpired) as e:
        return 127, str(e)


def gpu_status() -> list[dict]:
    def probe():
        code, out = run(["nvidia-smi", "--query-gpu=index,name,utilization.gpu,memory.used,memory.total,temperature.gpu",
                         "--format=csv,noheader,nounits"], 4)
        if code != 0:
            return []
        gpus = []
        for line in out.splitlines():
            p = [x.strip() for x in line.split(",")]
            if len(p) == 6:
                gpus.append({"index": int(p[0]), "name": p[1], "util": float(p[2]), "mem_used": float(p[3]),
                             "mem_total": float(p[4]), "temp": float(p[5])})
        return gpus
    return cached("gpu", 3, probe)


def npu_status() -> dict:
    """DeepX NPU via `dxrt-cli -s` (config: npu.status_cmd). Returns {} when disabled or the runtime is missing."""
    cfg = CFG.raw.get("npu", {}) or {}
    if not cfg.get("enabled"):
        return {}
    cmd = cfg.get("status_cmd", ["dxrt-cli", "-s"])

    def probe():
        code, out = run(cmd, 6)
        if code != 0 or "Device" not in out:
            return {"online": False, "error": out[:200]}
        dev = re.search(r"Device\s+(\d+):\s*(\S+)", out)
        fw = re.search(r"FW version\s*:\s*(\S+)", out)
        mem = re.search(r"Memory\s*:\s*(.+)", out)
        rt = re.search(r"DXRT\s+(v\S+)", out)
        cores = [{"id": int(m[1]), "mv": int(m[2]), "mhz": int(m[3]), "temp": int(m[4])}
                 for m in re.finditer(r"NPU\s+(\d+):\s*voltage\s+(\d+)\s*mV,\s*clock\s+(\d+)\s*MHz,\s*temperature\s+(\d+)", out)]
        return {"online": True, "device": dev[2] if dev else "?", "fw": fw[1] if fw else "?",
                "memory": mem[1].strip() if mem else "?", "runtime": rt[1] if rt else "?", "cores": cores}
    return cached("npu", 5, probe)


def disk_status() -> dict:
    target = CFG.repos if CFG.repos.exists() else Path.home()
    u = shutil.disk_usage(target)
    return {"path": str(target), "used_gb": round(u.used / 1e9, 1), "total_gb": round(u.total / 1e9, 1),
            "pct": round(100 * u.used / u.total, 1)}


def agents_available() -> dict[str, dict]:
    def probe():
        return {n: {"label": CFG.agents[n].get("label", n),
                    "installed": shutil.which(CFG.agents[n].get("bin", n)) is not None}
                for n in CFG.agent_names}
    return cached("agents", 30, probe)


def _sections(out: str) -> dict:
    parts = re.split(r"^#(LOAD|MEM|DISK)\s*$", out, flags=re.M)
    d = {"head": parts[0]}
    for i in range(1, len(parts) - 1, 2):
        d[parts[i]] = parts[i + 1].strip()
    return d


def probe_device(dev: dict) -> dict:
    """DeepX (local or over ssh) and SiMa Modalix devices from config `devices:`."""
    kind = dev["kind"]
    base = {"name": dev["name"], "host": dev["host"], "role": dev.get("role", ""), "kind": kind}
    if kind == "deepx-local":
        n = npu_status() or {}
        if not n.get("online"):
            return {**base, "online": False, "detail": n.get("error", "npu disabled or dxrt-cli failed")[:120]}
        du = shutil.disk_usage("/")
        return {**base, "online": True, "l4t": f"DXRT {n['runtime'].split('+')[0]} · fw {n['fw']}",
                "load": " ".join(Path("/proc/loadavg").read_text().split()[:3]), "mem": n["memory"],
                "temp": max((c["temp"] for c in n["cores"]), default=None), "disk_pct": round(du.used * 100 / du.total)}
    ssh = ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=4", "-o", "StrictHostKeyChecking=accept-new",
           dev.get("ssh") or f"{dev.get('user', 'root')}@{dev['host']}"]    # `ssh:` = alias from ~/.ssh/config (keeps its identity file)
    tail = ("echo '#LOAD'; cut -d' ' -f1-3 /proc/loadavg; echo '#MEM'; free -m | awk '/Mem/{print $3\"/\"$2\" MB\"}'; "
            "echo '#DISK'; df -P %s 2>/dev/null | awk 'NR==2{print $5}'")
    remote = ("dxrt-cli -s 2>/dev/null | head -14; " + tail % "/") if kind == "deepx-ssh" else ("uname -r; " + tail % "/media/nvme")
    code, out = run(ssh + [remote], 10)
    if code != 0:
        return {**base, "online": False, "detail": out.splitlines()[-1][:120] if out else "unreachable"}
    s = _sections(out)
    if kind == "deepx-ssh":
        rt, fw = re.search(r"DXRT (v[\d.]+)", s["head"]), re.search(r"FW version\s*:\s*(\S+)", s["head"])
        temps = [int(t) for t in re.findall(r"temperature (\d+)", s["head"])]
        info = f"DXRT {rt[1] if rt else '?'} · fw {fw[1] if fw else '?'}"
        temp = max(temps) if temps else None
    else:
        info, temp = f"kernel {s['head'].strip()}", None
    disk = re.search(r"(\d+)%", s.get("DISK", ""))
    return {**base, "online": True, "l4t": info, "load": s.get("LOAD", "?"), "mem": s.get("MEM", "?"),
            "temp": temp, "disk_pct": int(disk[1]) if disk else None}


def fleet_probe() -> list[dict]:
    def one(dev: dict) -> dict:
        if dev.get("kind"):
            return probe_device(dev)
        remote =("head -1 /etc/nv_tegra_release 2>/dev/null || echo 'L4T ?'; cut -d' ' -f1-3 /proc/loadavg; "
                  "free -m | awk '/Mem/{print $3\"/\"$2\" MB\"}'; "
                  "cat /sys/devices/virtual/thermal/thermal_zone0/temp 2>/dev/null || echo 0")
        code, out = run(["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=4", "-o", "StrictHostKeyChecking=accept-new",
                         f"{dev.get('user', 'jetson')}@{dev['host']}", remote], 8)
        base = {"name": dev["name"], "host": dev["host"], "role": dev.get("role", "")}
        if code != 0:
            return {**base, "online": False, "detail": out.splitlines()[-1][:120] if out else "unreachable"}
        lines = out.splitlines() + ["", "", "", "0"]
        l4t = re.search(r"R(\d+).*REVISION: ([\d.]+)", lines[0])
        temp = int(lines[3]) / 1000 if lines[3].strip().isdigit() else None
        return {**base, "online": True, "l4t": f"R{l4t.group(1)}.{l4t.group(2)}" if l4t else lines[0][:40],
                "load": lines[1], "mem": lines[2], "temp": temp}

    def probe():
        from concurrent.futures import ThreadPoolExecutor
        with ThreadPoolExecutor(max_workers=8) as ex:
            return list(ex.map(one, CFG.fleet))
    return cached("fleet", 60, probe)


def week_start() -> dt.datetime:
    names = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
    ws = names.index(str(CFG.usage.get("week_starts", "saturday")).lower())
    now = CFG.now()
    delta = (now.weekday() - ws) % 7
    return (now - dt.timedelta(days=delta)).replace(hour=0, minute=0, second=0, microsecond=0)


def usage_status() -> dict:
    since = week_start().timestamp()
    rows = DBI.all("SELECT agent, started, ended, cost FROM jobs WHERE tier=3 AND started>=?", (since,))
    secs = collections.Counter()
    cost = 0.0
    for r in rows:
        secs[r["agent"]] += (r["ended"] or time.time()) - r["started"]
        cost += r["cost"] or 0
    hours = sum(secs.values()) / 3600
    budget = float(CFG.usage.get("weekly_agent_hours", 25) or 25)
    out = {"hours": round(hours, 2), "budget_hours": budget, "pct": round(100 * hours / budget, 1),
           "by_agent": {k: round(v / 3600, 2) for k, v in secs.items()}, "jobs": len(rows),
           "since": week_start().isoformat()}
    if float(CFG.usage.get("weekly_usd", 0) or 0) > 0:
        out["usd"] = round(cost, 2)
        out["usd_pct"] = round(100 * cost / float(CFG.usage["weekly_usd"]), 1)
    return out


# ════════════════════════════════════════════════════════════════════════════
#  Ollama (local models)
# ════════════════════════════════════════════════════════════════════════════
async def ollama_chat(model: str, messages: list[dict], json_mode: bool = False, temperature: float = 0.2) -> str:
    import httpx
    if DBI.get("gpu_build") == "1":
        raise RuntimeError("local model paused while a pipeline build uses the GPU")
    payload = {"model": model, "messages": messages, "stream": False,
               "keep_alive": CFG.router.get("keep_alive", "30m"), "options": {"temperature": temperature}}
    if json_mode:
        payload["format"] = "json"
    async with httpx.AsyncClient(timeout=float(CFG.router.get("timeout_s", 25))) as c:
        r = await c.post(f"{CFG.router.get('ollama_url', 'http://127.0.0.1:11434')}/api/chat", json=payload)
        r.raise_for_status()
        return r.json()["message"]["content"]


def ollama_status() -> dict:
    def probe():
        import httpx
        base = CFG.router.get("ollama_url", "http://127.0.0.1:11434")
        try:
            tags = httpx.get(f"{base}/api/tags", timeout=1.5).json().get("models", [])
            ps = httpx.get(f"{base}/api/ps", timeout=1.5).json().get("models", [])
            have = {m["name"] for m in tags}
            need = [CFG.router.get("router_model"), CFG.router.get("answer_model")]
            return {"online": True, "loaded": [m["name"] for m in ps],
                    "missing": [n for n in need if n and n not in have and f"{n}:latest" not in have]}
        except Exception:
            return {"online": False, "loaded": [], "missing": []}
    return cached("ollama", 10, probe)


# ════════════════════════════════════════════════════════════════════════════
#  Tier 1 — rules + saved data, no AI
# ════════════════════════════════════════════════════════════════════════════
def t1_priorities(_m) -> str:
    items = VAULT.directives()
    if not items:
        return "No directives yet. Add checkboxes to wiki/directives.md."
    open_ = [i["text"] for i in items if not i["done"]]
    done = sum(i["done"] for i in items)
    lines = [f"{n}. {t}" for n, t in enumerate(open_, 1)] or ["Everything is checked off."]
    return "Open directives:\n" + "\n".join(lines) + f"\n({done} done)"


def t1_gpu(_m) -> str:
    gpus = gpu_status()
    if not gpus:
        return "nvidia-smi not available on this machine."
    return "\n".join(f"GPU{g['index']} {g['name']}: {g['util']:.0f}% util, "
                     f"{g['mem_used'] / 1024:.1f}/{g['mem_total'] / 1024:.1f} GB, {g['temp']:.0f}°C" for g in gpus)


def t1_disk(_m) -> str:
    d = disk_status()
    return f"{d['path']}: {d['used_gb']}/{d['total_gb']} GB used ({d['pct']}%)"


def t1_schedule(_m) -> str:
    if not SCHED.entries:
        return "Nothing scheduled."
    return "\n".join(f"{e['name']} → /{e['skill']} next {e['next']:%a %d %b %H:%M}" for e in SCHED.entries)


def t1_jobs(_m) -> str:
    rows = DBI.all("SELECT id,status,agent,skill,prompt FROM jobs WHERE tier=3 ORDER BY created DESC LIMIT 6")
    if not rows:
        return "No agent jobs yet."
    return "\n".join(f"{r['id']} {r['status']:<10} {r['agent']:<7} {r['skill'] or r['prompt'][:50]}" for r in rows)


def t1_latest(_m) -> str:
    outs = VAULT.latest_outputs(5)
    if not outs:
        return "No reports in outputs/ yet."
    return "\n".join(f"• {o['title']} — {o['summary'][:120]}" for o in outs)


SECRET_RX = re.compile(r"(rtsp://)[^/\s:@]+:[^/\s]+@", re.I)    # greedy to the last @: passwords may contain @
CRED_RX = re.compile(r"(?i)\b(password|passwd|api[_-]?key)\b\s*[:=]\s*['\"]?(?=[^\s'\"]*\d)(?=[^\s'\"]*[A-Za-z])[^\s'\"<]{8,}")


def redact(text: str) -> str:
    """Strip credentials from anything an agent wrote before it lands in the vault."""
    return SECRET_RX.sub(r"\1<redacted>@", text)


def secrets_scan() -> list[str]:
    hits = []
    for p in VAULT.root.rglob("*.md"):
        if ".obsidian" in p.parts:
            continue
        try:
            for i, line in enumerate(p.read_text(errors="ignore").splitlines(), 1):
                if SECRET_RX.search(line) or CRED_RX.search(line):
                    hits.append(f"{VAULT.rel(p)}:{i}")
        except OSError:
            continue
    return hits


def t1_secrets(_m) -> str:
    hits = secrets_scan()
    return ("No credentials found in the vault." if not hits else
            f"{len(hits)} possible credential(s) in the vault; replace them with <rtsp-url> / <redacted>:\n" + "\n".join(hits[:20]))


def t1_fleet(_m) -> str:
    if not CFG.fleet:
        return "No devices in config.yaml → devices."
    out = []
    for d in fleet_probe():
        if d["online"]:
            out.append(f"{d['name']} ({d['host']}) online · {d['l4t']} · load {d['load']} · mem {d['mem']}"
                       + (f" · {d['temp']:.0f}°C" if d.get("temp") else "")
                       + (f" · disk {d['disk_pct']}%" + (" ⚠ nearly full" if d["disk_pct"] >= 90 else "") if d.get("disk_pct") is not None else ""))
        else:
            out.append(f"{d['name']} ({d['host']}) OFFLINE — {d['detail']}")
    return "\n".join(out)


def t1_usage(_m) -> str:
    u = usage_status()
    by = ", ".join(f"{k} {v}h" for k, v in u["by_agent"].items()) or "none"
    s = f"This week: {u['hours']}h of {u['budget_hours']}h agent time ({u['pct']}%), {u['jobs']} jobs. By agent: {by}."
    if "usd" in u:
        s += f" Reported cost ${u['usd']}."
    return s


def t1_skills(_m) -> str:
    return ("Skills:\n" + "\n".join(f"/{s.name} — {s.description[:90]}" for s in SKILLS.values()
                                   if s.name not in GRILL_NAMES)
            + "\n/crew <brief> — the 11-agent CV crew\n/grill <idea> — get interviewed before building")


def t1_time(_m) -> str:
    return CFG.now().strftime("%A %d %B %Y, %H:%M")


def t1_npu(_m) -> str:
    n = npu_status()
    if not n:
        return "NPU monitoring is disabled (set npu.enabled in config.yaml)."
    if not n.get("online"):
        return f"DeepX NPU not reachable: {n.get('error', 'dxrt-cli failed')}"
    cores = ", ".join(f"core{c['id']} {c['mhz']}MHz {c['temp']}°C" for c in n["cores"])
    return f"DeepX {n['device']} NPU online · runtime {n['runtime']} · fw {n['fw']} · {n['memory']} · {cores}"


TIER1_RULES: list[tuple[re.Pattern, Any]] = [
    (re.compile(r"\b(secrets? scan|scan (for )?(secrets|credentials)|leaked (credentials|passwords))\b", re.I), t1_secrets),
    (re.compile(r"\b(npu|deepx|dx-?m1|dxrt)\b", re.I), t1_npu),
    (re.compile(r"\b(priorit|directive|to-?do|my tasks|what('?s| is) (on|left)|today'?s plan)", re.I), t1_priorities),
    (re.compile(r"\b(gpu|vram|nvidia-smi|cuda (status|usage))\b", re.I), t1_gpu),
    (re.compile(r"\b(disk|storage) (space|usage|left|status)\b", re.I), t1_disk),
    (re.compile(r"\b(schedule|scheduled|next run|cron)\b", re.I), t1_schedule),
    (re.compile(r"\b(job|jobs|running tasks?) (status|running|list)|\bwhat('?s| is) running\b", re.I), t1_jobs),
    (re.compile(r"\b(latest|last|recent) (report|output)s?\b", re.I), t1_latest),
    (re.compile(r"\b(jetson|fleet|edge devices?|devices?) (status|health|online|up)\b|\bfleet\b$", re.I), t1_fleet),
    (re.compile(r"\b(usage|budget|how much (have i|did i) use)\b", re.I), t1_usage),
    (re.compile(r"\b(list|what) skills\b|\bwhat can you do\b", re.I), t1_skills),
    (re.compile(r"^(what('?s| is) the )?(time|date)\??$", re.I), t1_time),
]
TIER1_COMMANDS = {"/priorities": t1_priorities, "/gpu": t1_gpu, "/npu": t1_npu, "/secrets": t1_secrets, "/disk": t1_disk, "/schedule": t1_schedule,
                  "/jobs": t1_jobs, "/latest": t1_latest, "/fleet": t1_fleet, "/usage": t1_usage,
                  "/skills": t1_skills, "/time": t1_time}


# ════════════════════════════════════════════════════════════════════════════
#  Router
# ════════════════════════════════════════════════════════════════════════════
@dataclass
class Decision:
    tier: int
    text: str
    agent: str
    skill: str | None = None
    args: str = ""
    handler: Any = None
    reason: str = ""


ROUTER_SYSTEM = """You are a request sorter for a computer-vision engineer's assistant. You never answer the request.
Return JSON only: {"tier": 2 or 3, "skill": "<skill name or null>", "reason": "<8 words max>"}
tier 2 = a short factual answer, explanation, or lookup that can be answered from notes in one reply.
tier 3 = anything that needs tools: reading/writing code or files, running commands, training, exporting,
benchmarking, deploying, web research, multi-step analysis, or producing a report.
If a listed skill clearly matches, set tier 3 and its name. Otherwise skill null.
Special targets (use as the skill name):
- cv-crew: design and generate a complete NEW computer-vision solution project from a problem brief
  (PRD, architecture, data plan, code, tests, MLOps, docs). Not for changing an existing repo.
- grill: the user wants to think an idea through, stress-test a plan, or be interviewed before building.
Skills:
"""

GRILL_NAMES = {"grill", "grill-me", "grilling"}
CV_SYSTEM_RX = re.compile(r"\b(detection|detector|recognition|tracking|camera|cameras|inspection|anpr|ocr|counting|"
                          r"segmentation|pose)\b.{0,80}\b(system|solution|pipeline|product|project)\b|"
                          r"\b(system|solution|pipeline)\b.{0,40}\b(detect|recogni[sz]e|track|inspect|count)", re.I | re.S)
CREW_RX = re.compile(r"\b(build|design|create|generate|make|scaffold)\b.{0,60}\b(cv|vision|detection|detector|"
                     r"recognition|tracking|camera|inspection|anpr|ocr)\b.{0,60}\b(system|solution|project|pipeline|product)\b",
                     re.I | re.S)


async def route(text: str, agent: str | None = None) -> Decision:
    text = text.strip()
    active = agent or DBI.get("active_agent") or CFG.agents.get("default", "claude")
    explicit = agent if agent in CFG.agent_names else None
    m = re.match(r"^@(\w+)\s+(.*)$", text, flags=re.S)
    if m and m.group(1).lower() in CFG.agent_names:
        explicit, text = m.group(1).lower(), m.group(2).strip()
    active = explicit or active

    if text.startswith("!"):
        return Decision(3, text[1:].strip(), active, reason="forced to agent (!)")
    if m and explicit and not text.startswith("/"):
        return Decision(3, text, active, reason=f"addressed @{active}")
    if text.startswith("/"):
        head, _, rest = text.partition(" ")
        if head.lower() in TIER1_COMMANDS:
            return Decision(1, text, active, handler=TIER1_COMMANDS[head.lower()], reason="command")
        name = head[1:]
        if name.lower() == "crew":
            return Decision(3, rest.strip(), active, skill="__crew__", reason="explicit crew")
        if name.lower() in GRILL_NAMES:
            return Decision(3, rest.strip() or text, active, skill="__grill__", reason="explicit grill (the PM interviews you)")
        if name in SKILLS:
            agent_pref = explicit or SKILLS[name].meta.get("agent") or active
            if agent_pref not in CFG.agent_names:
                agent_pref = active
            return Decision(3, text, agent_pref, skill=name, args=rest.strip(), reason="explicit skill")
        return Decision(1, text, active, handler=lambda _m: f"Unknown command {head}. Try /skills.",
                        reason="unknown command")

    for rx, fn in TIER1_RULES:
        mm = rx.search(text)
        if mm and len(text) < 120:
            return Decision(1, text, active, handler=fn, reason=f"rule:{fn.__name__}")

    max2 = int(CFG.router.get("tier2_max_chars", 600))
    try:
        skills_txt = "\n".join(f"- {s.name}: {s.description[:160]}" for s in SKILLS.values()
                               if s.name not in GRILL_NAMES)
        raw = await ollama_chat(CFG.router.get("router_model", "gemma3:4b"),
                                [{"role": "system", "content": ROUTER_SYSTEM + skills_txt},
                                 {"role": "user", "content": text[:2000]}], json_mode=True, temperature=0)
        d = json.loads(raw)
        if d.get("skill") == "cv-crew":
            return Decision(3, text, active, skill="__crew__", reason=f"llm:{str(d.get('reason', ''))[:60]}")
        if d.get("skill") in GRILL_NAMES:
            return Decision(3, text, active, skill="__grill__", reason=f"llm:{str(d.get('reason', ''))[:60]}")
        tier = 3 if int(d.get("tier", 2)) >= 3 or len(text) > max2 else 2
        skill = d.get("skill") if d.get("skill") in SKILLS and d.get("skill") not in GRILL_NAMES else None
        if skill:
            tier = 3
        return Decision(tier, text, active, skill=skill, args=text if skill else "",
                        reason=f"llm:{str(d.get('reason', ''))[:60]}")
    except Exception as e:  # Ollama down or bad JSON → deterministic fallback
        if CREW_RX.search(text):
            return Decision(3, text, active, skill="__crew__", reason=f"fallback ({type(e).__name__}) crew pattern")
        low = text.lower()
        hint = next((h for h in CFG.router.get("tier3_hints", []) if h in low), None)
        tier = 3 if hint or len(text) > max2 else 2
        return Decision(tier, text, active, reason=f"fallback ({type(e).__name__}){' hint:' + hint if hint else ''}")


# ════════════════════════════════════════════════════════════════════════════
#  Tier 2 — local quick answer grounded in the vault
# ════════════════════════════════════════════════════════════════════════════
TIER2_SYSTEM = """You are DRISHTI's quick-answer tier for a computer-vision production engineer.
Answer in at most 120 words, plain text, no preamble. Use the vault notes when relevant and name the note.
If the request needs code changes, running commands, web research, or more than the notes contain,
reply with exactly: ESCALATE"""


async def tier2(text: str) -> tuple[str, bool]:
    hits = VAULT.search(text, k=4)
    ctx = "\n\n".join(f"[{h['path']}]\n{h['snippet']}" for h in hits) or "(no matching notes)"
    open_dirs = "; ".join(d["text"] for d in VAULT.directives() if not d["done"]) or "none"
    msg = f"Today: {CFG.now():%A %d %b %Y %H:%M}. Open directives: {open_dirs}\n\nVault notes:\n{ctx}\n\nRequest: {text}"
    try:
        ans = (await ollama_chat(CFG.router.get("answer_model", "gemma3:12b"),
                                 [{"role": "system", "content": TIER2_SYSTEM},
                                  {"role": "user", "content": msg}], temperature=0.2)).strip()
    except Exception as e:
        return (f"Local model unavailable ({type(e).__name__}). Prefix with ! to send this to an agent.", False)
    if ans.upper().startswith("ESCALATE"):
        return ("", True)
    return (ans, False)


# ════════════════════════════════════════════════════════════════════════════
#  Tier 3 — agent CLI jobs
# ════════════════════════════════════════════════════════════════════════════
def fill(template: list[str], **kw) -> list[str]:
    return [str(part).format(**kw) for part in template]


def compose_prompt(job_id: str, agent: str, task: str, skill: Skill | None, args: str, report: Path) -> str:
    a = CFG.agents[agent]
    parts = [
        f"You are running as DRISHTI Tier-3 job {job_id} on {a.get('label', agent)}, unattended.",
        f"Vault (Obsidian, shared memory): {CFG.vault} — read {CFG.vault}/CLAUDE.md first; it is the map.",
        f"Project repos root: {CFG.repos}",
        f"Drishti config (fleet devices, schedule, agents): {CFG.path}",
        f"Current time: {CFG.now():%Y-%m-%d %H:%M %Z}.",
    ]
    if skill:
        parts += [f"\nRun the skill below exactly. Its helper scripts are in: {skill.dir}",
                  f"<skill name=\"{skill.name}\">\n{skill.body}\n</skill>",
                  f"\nArguments from the user: {args or '(none — use the skill defaults)'}"]
    else:
        parts += [f"\nTask:\n{task}"]
    rules = ["Do not ask questions; nobody is watching. Make the most reasonable assumption and state it in the report."]
    if CFG.agents.get("require_branch", True):
        rules.append(f"Before modifying any git repo, create and switch to branch drishti/{job_id}. Never push, "
                     "never force anything, never touch main/master directly.")
    rules += [f"Write your final report as Markdown to: {report} (create parent folders). "
              "Line 1 after the title must be a one-sentence summary of the outcome.",
              "In the report, link vault notes with [[note-name]] and list every file you changed.",
              "Finish your reply with the same one-sentence summary."]
    parts += ["\nRules:"] + [f"- {r}" for r in rules]
    return "\n".join(parts)


def effort_args(agent: str, effort: str | None) -> list[str]:
    """CLI flags that set reasoning effort. Override per agent with agents.<name>.effort_args (use {e})."""
    if not effort:
        return []
    tmpl = CFG.agents.get(agent, {}).get("effort_args") or (["-c", 'model_reasoning_effort="{e}"'] if agent == "codex" else ["--effort", "{e}"])
    return [str(x).replace("{e}", effort) for x in tmpl]


class JobManager:
    def __init__(self):
        self.opts: dict[str, dict] = {}
        self.sem: asyncio.Semaphore | None = None
        self.procs: dict[str, asyncio.subprocess.Process] = {}
        self.logs: dict[str, collections.deque] = collections.defaultdict(lambda: collections.deque(maxlen=3000))
        self.subs: dict[str, list[asyncio.Queue]] = collections.defaultdict(list)
        self.done_events: dict[str, asyncio.Event] = {}

    def _sem(self) -> asyncio.Semaphore:
        if self.sem is None:
            self.sem = asyncio.Semaphore(int(CFG.agents.get("max_concurrent", 2)))
        return self.sem

    def emit(self, job_id: str, kind: str, text: str) -> None:
        item = {"t": time.time(), "kind": kind, "text": text}
        self.logs[job_id].append(item)
        for q in list(self.subs[job_id]):
            q.put_nowait(item)

    async def submit(self, text: str, agent: str, skill: str | None = None, args: str = "",
                     source: str = "dashboard", cwd: str | None = None, timeout_min: float | None = None,
                     effort: str | None = None, add_dirs: list[str] | None = None,
                     extra_args: list[str] | None = None, env: dict | None = None) -> str:
        if agent not in CFG.agent_names:
            raise ValueError(f"unknown agent {agent}")
        job_id = uuid.uuid4().hex[:8]
        self.opts[job_id] = {"timeout_min": timeout_min, "effort": effort, "add_dirs": add_dirs or [],
                             "extra_args": extra_args or [], "env": env or {}}
        slug = skill or " ".join(text.split()[:6])
        report = VAULT.report_path(slug, job_id)
        DBI.exec("INSERT INTO jobs(id,created,tier,agent,skill,prompt,status,report,source) VALUES(?,?,?,?,?,?,?,?,?)",
                 (job_id, time.time(), 3, agent, skill, text, "queued", VAULT.rel(report), source))
        self.done_events[job_id] = asyncio.Event()
        self.emit(job_id, "status", f"queued on {agent}" + (f" · skill {skill}" if skill else ""))
        asyncio.create_task(self._run(job_id, text, agent, skill, args, report, cwd))
        return job_id

    async def _run(self, job_id, text, agent, skill_name, args, report: Path, cwd) -> None:
        a = CFG.agents[agent]
        skill = SKILLS.get(skill_name) if skill_name else None
        workdir = Path(os.path.expanduser(cwd)) if cwd else (CFG.repos if CFG.repos.exists() else CFG.vault)
        prompt = compose_prompt(job_id, agent, text, skill, args, report)
        cmd = fill(a["cmd"], prompt=prompt, cwd=workdir, vault=CFG.vault, repos=CFG.repos, model=a.get("model", ""))
        if a.get("model") and "{model}" not in " ".join(a["cmd"]):
            at = int(a.get("model_insert_at", 1))
            cmd[at:at] = ["--model", a["model"]]
        o = self.opts.pop(job_id, {})
        extra = (effort_args(agent, o.get("effort")) + [x for d in o.get("add_dirs", []) for x in ("--add-dir", d)]
                 + list(o.get("extra_args", [])))
        if extra:
            at = int(a.get("model_insert_at", 1))
            cmd[at:at] = extra
        final_text, cost, status = "", 0.0, "failed"
        async with self._sem():
            DBI.exec("UPDATE jobs SET status='running', started=? WHERE id=?", (time.time(), job_id))
            self.emit(job_id, "status", f"running in {workdir}")
            try:
                proc = await asyncio.create_subprocess_exec(
                    *cmd, cwd=str(workdir), stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT,
                    stdin=asyncio.subprocess.DEVNULL, start_new_session=True,
                    env={**os.environ, "DRISHTI_JOB": job_id, "DRISHTI_REPORT": str(report), **o.get("env", {})}, limit=2 ** 22)
            except FileNotFoundError:
                self.emit(job_id, "error", f"{a.get('bin', agent)} not found on PATH — install it or fix config.yaml")
                self._finish(job_id, "failed", "", 0.0, report, text, agent, skill_name)
                return
            self.procs[job_id] = proc
            timeout = float(o.get("timeout_min") or CFG.agents.get("timeout_min", 90)) * 60
            buf: list[str] = []
            box = {"final": "", "cost": 0.0}

            async def pump() -> int:
                async for raw in proc.stdout:
                    line = raw.decode(errors="ignore").rstrip("\n")
                    if a.get("stream") == "claude-json":
                        ft, c = self._parse_claude(job_id, line)
                        box["final"] = ft or box["final"]
                        box["cost"] = c or box["cost"]
                    else:
                        self.emit(job_id, "text", line)
                        buf.append(line)
                return await proc.wait()

            try:
                rc = await asyncio.wait_for(pump(), timeout=timeout)
                status = "done" if rc == 0 else "failed"
                if rc != 0:
                    self.emit(job_id, "error", f"exit code {rc}")
            except asyncio.TimeoutError:
                self._kill(job_id)
                self.emit(job_id, "error", f"timed out after {timeout / 60:.0f} min")
                status = "failed"
            except asyncio.CancelledError:
                self._kill(job_id)
                status = "cancelled"
            final_text, cost = box["final"], box["cost"]
            if DBI.one("SELECT status FROM jobs WHERE id=?", (job_id,))["status"] == "cancelled":
                status = "cancelled"
            if not final_text:
                final_text = "\n".join(buf)[-20000:]
            self._finish(job_id, status, final_text, cost, report, text, agent, skill_name)

    def _parse_claude(self, job_id: str, line: str) -> tuple[str, float]:
        try:
            ev = json.loads(line)
        except json.JSONDecodeError:
            if line.strip():
                self.emit(job_id, "text", line)
            return "", 0.0
        t = ev.get("type")
        if t == "system" and ev.get("subtype") == "init":
            self.emit(job_id, "status", f"session started · model {ev.get('model', '?')}")
        elif t == "assistant":
            for c in ev.get("message", {}).get("content", []):
                if c.get("type") == "text" and c.get("text", "").strip():
                    self.emit(job_id, "text", c["text"].strip())
                elif c.get("type") == "tool_use":
                    inp = c.get("input", {})
                    hint = inp.get("command") or inp.get("file_path") or inp.get("pattern") or inp.get("url") or ""
                    self.emit(job_id, "tool", f"{c.get('name')} {str(hint)[:140]}")
        elif t == "result":
            return ev.get("result", "") or "", float(ev.get("total_cost_usd") or 0)
        return "", 0.0

    def _finish(self, job_id, status, final_text, cost, report: Path, text, agent, skill) -> None:
        self.procs.pop(job_id, None)
        final_text = redact(final_text or "")
        if report.exists():
            with contextlib.suppress(OSError):
                body = report.read_text(errors="ignore")
                if redact(body) != body:
                    report.write_text(redact(body))
        now = CFG.now()
        fm = (f"---\ntype: report\njob: {job_id}\nagent: {agent}\nskill: {skill or ''}\nstatus: {status}\n"
              f"date: {now:%Y-%m-%d}\ncreated: {now.isoformat(timespec='seconds')}\n---\n")
        report.parent.mkdir(parents=True, exist_ok=True)
        if report.exists():
            body = report.read_text(errors="ignore")
            if not body.startswith("---"):
                report.write_text(fm + body)
        else:
            title = skill or " ".join(text.split()[:8])
            report.write_text(f"{fm}# {title}\n\n{final_text.strip() or '_No output captured._'}\n\n"
                              f"> Report written by Drishti from the agent's final reply (agent did not write the file).\n")
        summary = first_summary(report.read_text(errors="ignore"))
        DBI.exec("UPDATE jobs SET status=?, ended=?, cost=?, summary=? WHERE id=?",
                 (status, time.time(), cost, summary, job_id))
        self.emit(job_id, "status", f"{status} · report {VAULT.rel(report)}")
        self.emit(job_id, "end", status)
        if job_id in self.done_events:
            self.done_events[job_id].set()

    def _kill(self, job_id: str) -> None:
        p = self.procs.get(job_id)
        if p and p.returncode is None:
            with contextlib.suppress(ProcessLookupError):
                os.killpg(p.pid, signal.SIGTERM)

    def cancel(self, job_id: str) -> bool:
        if job_id not in self.procs:
            return False
        DBI.exec("UPDATE jobs SET status='cancelled' WHERE id=?", (job_id,))
        self._kill(job_id)
        return True


JOBS = JobManager()


# ════════════════════════════════════════════════════════════════════════════
#  Interactive terminals (tmux) — "Open terminals"
# ════════════════════════════════════════════════════════════════════════════
def open_terminal(agent: str, cwd: str | None = None) -> dict:
    if not shutil.which("tmux"):
        raise RuntimeError("tmux not installed")
    a = CFG.agents[agent]
    workdir = Path(os.path.expanduser(cwd)) if cwd else (CFG.repos if CFG.repos.exists() else Path.home())
    cmd = fill(a.get("interactive", [a.get("bin", agent)]), prompt="", cwd=workdir, vault=CFG.vault,
               repos=CFG.repos, model=a.get("model", ""))
    name = f"drishti-{agent}-{int(time.time()) % 100000}"
    code, out = run(["tmux", "new-session", "-d", "-s", name, "-c", str(workdir), shlex.join(cmd)], 5)
    if code != 0:
        raise RuntimeError(out)
    return {"session": name, "attach": f"tmux attach -t {name}"}


def list_terminals() -> list[str]:
    code, out = run(["tmux", "ls", "-F", "#{session_name}"], 3)
    return [s for s in out.splitlines() if s.startswith("drishti-")] if code == 0 else []


# ════════════════════════════════════════════════════════════════════════════
#  Scheduler (cron in system.timezone)
# ════════════════════════════════════════════════════════════════════════════
class Scheduler:
    def __init__(self):
        self.entries: list[dict] = []

    def load(self) -> None:
        from croniter import croniter
        now = CFG.now()
        self.entries = []
        for e in CFG.schedule:
            if e.get("skill") not in SKILLS:
                print(f"[schedule] skipping {e.get('name')}: unknown skill {e.get('skill')}", file=sys.stderr)
                continue
            self.entries.append({**e, "next": croniter(e["cron"], now).get_next(dt.datetime)})

    async def loop(self) -> None:
        from croniter import croniter
        self.load()
        while True:
            now = CFG.now()
            for e in self.entries:
                if now >= e["next"]:
                    agent = e.get("agent") or CFG.agents.get("default", "claude")
                    with contextlib.suppress(Exception):
                        await JOBS.submit(f"/{e['skill']} {e.get('args', '')}".strip(), agent, skill=e["skill"],
                                          args=e.get("args", ""), source="schedule")
                    e["next"] = croniter(e["cron"], now).get_next(dt.datetime)
            await asyncio.sleep(20)

    def public(self) -> list[dict]:
        return [{"name": e["name"], "skill": e["skill"], "cron": e["cron"], "agent": e.get("agent"),
                 "next": e["next"].isoformat()} for e in self.entries]


SCHED = Scheduler()


# ════════════════════════════════════════════════════════════════════════════
#  Voice — faster-whisper (ears) + kokoro-onnx (voice), both local, lazy-loaded
# ════════════════════════════════════════════════════════════════════════════
class Voice:
    def __init__(self):
        self._stt = None
        self._tts = None
        self._lock = threading.Lock()

    def status(self) -> dict:
        v = CFG.voice
        tts_ok = (CFG.models_dir / v.get("tts_model", "")).exists() and (CFG.models_dir / v.get("tts_voices", "")).exists()
        try:
            import faster_whisper  # noqa: F401
            stt_ok = True
        except ImportError:
            stt_ok = False
        return {"enabled": bool(v.get("enabled")), "stt": stt_ok, "tts": tts_ok,
                "speak_replies": bool(v.get("speak_replies")), "loaded": self._stt is not None}

    def stt_model(self):
        with self._lock:
            if self._stt is None:
                from faster_whisper import WhisperModel
                v = CFG.voice
                try:
                    self._stt = WhisperModel(v.get("stt_model", "small.en"), device=v.get("stt_device", "cuda"),
                                             compute_type=v.get("stt_compute_type", "float16"))
                except Exception:
                    self._stt = WhisperModel(v.get("stt_model", "small.en"), device="cpu", compute_type="int8")
            return self._stt

    def tts_model(self):
        with self._lock:
            if self._tts is None:
                from kokoro_onnx import Kokoro
                v = CFG.voice
                self._tts = Kokoro(str(CFG.models_dir / v["tts_model"]), str(CFG.models_dir / v["tts_voices"]))
            return self._tts

    def transcribe(self, audio: bytes, suffix: str = ".webm") -> str:
        with tempfile.NamedTemporaryFile(suffix=suffix, delete=True) as f:
            f.write(audio)
            f.flush()
            # decode with system ffmpeg: faster-whisper 1.2.x calls av.open(metadata_errors=...), which av>=17 dropped
            import numpy as np
            p = subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-i", f.name, "-f", "f32le", "-ac", "1",
                                "-ar", "16000", "-"], capture_output=True, timeout=60)
            if p.returncode != 0 or not p.stdout:
                raise RuntimeError("ffmpeg could not decode the audio: " + p.stderr.decode(errors="ignore")[:200])
            pcm = np.frombuffer(p.stdout, dtype=np.float32)
            segs, _ = self.stt_model().transcribe(pcm, language=CFG.voice.get("language") or None,
                                                  vad_filter=True, beam_size=1)
            return " ".join(s.text.strip() for s in segs).strip()

    def speak(self, text: str) -> bytes:
        import io
        import soundfile as sf
        v = CFG.voice
        text = re.sub(r"[`*_#>|]", "", text)[: int(v.get("max_spoken_chars", 600))]
        samples, sr = self.tts_model().create(text, voice=v.get("tts_voice", "am_michael"),
                                              speed=float(v.get("tts_speed", 1.0)), lang="en-us")
        buf = io.BytesIO()
        sf.write(buf, samples, sr, format="WAV")
        return buf.getvalue()


VOICE = Voice()


# ════════════════════════════════════════════════════════════════════════════
#  Agent one-shot calls (read-only single answer) — shared by grill + CV crew
# ════════════════════════════════════════════════════════════════════════════
def oneshot_template(agent: str) -> list[str]:
    """agents.<name>.oneshot with paths filled in; {prompt} and {model} left for the caller."""
    a = CFG.agents[agent]
    tmpl = a.get("oneshot") or [a.get("bin", agent), "-p", "{prompt}"]
    rep = {"{vault}": str(CFG.vault), "{repos}": str(CFG.repos), "{cwd}": str(CFG.repos)}
    out = []
    for part in tmpl:
        part = str(part)
        for k, v in rep.items():
            part = part.replace(k, v)
        out.append(part)
    return out


def parse_cli_output(out: str) -> str:
    out = out.strip()
    try:
        obj = json.loads(out)
        if isinstance(obj, dict) and "result" in obj:
            if obj.get("is_error"):
                raise RuntimeError(str(obj.get("result"))[:300])
            return str(obj["result"])
    except json.JSONDecodeError:
        pass
    return out


async def agent_oneshot(agent: str, prompt: str, timeout: float = 300, effort: str | None = None,
                        add_dirs: list[str] | None = None) -> str:
    if len(prompt.encode()) > 120_000:
        raise RuntimeError(f"prompt is {len(prompt.encode()) // 1024} KB; a single CLI argument is capped at 128 KB on Linux")
    cmd = [p.replace("{prompt}", prompt).replace("{model}", CFG.agents[agent].get("model", "")) for p in oneshot_template(agent)]
    extra = effort_args(agent, effort) + [x for d in (add_dirs or []) for x in ("--add-dir", d)]
    if extra:
        at = int(CFG.agents[agent].get("model_insert_at", 1))
        cmd[at:at] = extra
    proc = await asyncio.create_subprocess_exec(*cmd, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
                                                stdin=asyncio.subprocess.DEVNULL, cwd=str(CFG.repos if CFG.repos.exists() else HERE),
                                                start_new_session=True)
    out, err, last = bytearray(), bytearray(), [time.time()]

    async def pump(stream, sink, mark: bool) -> None:
        while chunk := await stream.read(65536):
            sink.extend(chunk)
            if mark:
                last[0] = time.time()

    def kill() -> None:
        with contextlib.suppress(ProcessLookupError):
            os.killpg(proc.pid, signal.SIGKILL)       # agy ignores SIGTERM and leaves its tool servers behind

    readers = [asyncio.create_task(pump(proc.stdout, out, True)), asyncio.create_task(pump(proc.stderr, err, False))]
    waiter = asyncio.create_task(proc.wait())
    deadline, quiet, why = time.time() + timeout, float(CFG.agents[agent].get("quiet_s", 45)), ""
    try:
        while not waiter.done():
            await asyncio.wait({waiter}, timeout=2)
            if waiter.done():
                break
            if out and time.time() - last[0] > quiet:      # answer printed, then the CLI hung while shutting down (agy does)
                why = "idle"
                break
            if time.time() > deadline:
                why = "timeout"
                break
    except asyncio.CancelledError:
        kill()
        raise
    if why:
        kill()
    with contextlib.suppress(asyncio.TimeoutError):
        await asyncio.wait_for(asyncio.gather(*readers, return_exceptions=True), timeout=3)
    for t in readers + [waiter]:
        t.cancel()
    if why == "timeout" and not out:
        raise RuntimeError(f"{cmd[0]} timed out after {timeout:.0f}s with no answer")
    if not why and proc.returncode != 0:
        raise RuntimeError(f"{cmd[0]} exit {proc.returncode}: {(bytes(err) or bytes(out)).decode(errors='ignore')[-300:]}")
    return parse_cli_output(bytes(out).decode(errors="ignore"))


def resolve_agent(name: str | None) -> str:
    if name in CFG.agent_names:
        return name
    return DBI.get("active_agent") or CFG.agents.get("default", "claude")


# ════════════════════════════════════════════════════════════════════════════
#  CV crew — the LangGraph agent ecosystem in crews/cvae, driven from here
# ════════════════════════════════════════════════════════════════════════════
CREW_DIR = HERE / "crews" / "cvae"


class Crew:
    def __init__(self):
        self.runner = None
        self.cvae = None
        self.error: str | None = None

    @property
    def settings(self) -> dict:
        return dict(CFG.raw.get("crew") or {})

    def load(self):
        if self.runner:
            return self.runner
        if not self.settings.get("enabled", True):
            raise RuntimeError("crew.enabled is false in config.yaml")
        try:
            if str(CREW_DIR) not in sys.path:
                sys.path.insert(0, str(CREW_DIR))
            import config as cvae_config  # noqa: the crew's own config module
            from server import runner
        except ImportError as e:
            self.error = f"{e}. Install: pip install -r requirements-crew.txt"
            raise RuntimeError(self.error)
        self.cvae, self.runner = cvae_config, runner
        runner.REGISTRY.persist_dir = CFG.state_dir / "crew_runs"
        runner.REGISTRY.on_finish = self._finished
        self.apply()
        return runner

    def apply(self, agent: str | None = None) -> None:
        """Push config.yaml's crew section into the crew's config module."""
        if not self.cvae:
            return
        c = self.settings
        active = resolve_agent(agent)
        routes = {}
        for k, v in (c.get("routes") or {}).items():
            v = dict(v)
            if v.get("provider") == "cli" and v.get("agent") in (None, "active"):
                v["agent"] = active
            routes[k] = v
        c["routes"] = routes
        c["cli_commands"] = {n: oneshot_template(n) for n in CFG.agent_names}
        c["ollama_url"] = CFG.router.get("ollama_url")
        self.cvae.apply_overrides(c)

    def available(self) -> tuple[bool, str | None]:
        try:
            self.load()
            return True, None
        except RuntimeError as e:
            return False, str(e)

    def start(self, brief: str, *, source: str = "dashboard", agent: str | None = None,
              auto_approve: bool | None = None) -> dict:
        if not brief.strip():
            raise RuntimeError("empty brief")
        runner = self.load()
        self.apply(agent)
        auto = self.settings.get("auto_approve", False) if auto_approve is None else auto_approve
        run = runner.REGISTRY.create(brief, auto_approve=bool(auto), source=source)
        DBI.exec("INSERT INTO jobs(id,created,started,tier,agent,skill,prompt,status,source) VALUES(?,?,?,?,?,?,?,?,?)",
                 (run.id, time.time(), time.time(), 3, "crew", "cv-crew", brief[:2000], "running", source))
        return run.snapshot()

    def _finished(self, snap: dict) -> None:
        report = self.write_report(snap)
        status = {"completed": "done", "error": "failed"}.get(snap["status"], snap["status"])
        DBI.exec("UPDATE jobs SET status=?, ended=?, report=?, summary=? WHERE id=?",
                 (status, time.time(), VAULT.rel(report), first_summary(report.read_text()), snap["id"]))

    def write_report(self, snap: dict) -> Path:
        report = VAULT.report_path(f"crew-{snap.get('project_slug') or 'run'}", snap["id"])
        report.parent.mkdir(parents=True, exist_ok=True)
        prd, agents = snap.get("prd") or {}, snap.get("agents") or {}
        names = {a["key"]: a["name"] for a in self.runner.AGENTS}
        esc = [(k, e) for k, a in agents.items() for e in a.get("escalations", [])]
        degraded = sum(a.get("degraded", 0) for a in agents.values())
        ws = snap.get("workspace") or ""
        summary = (f"The CV crew {snap['status']} with {snap.get('file_count', 0)} files in {ws}; "
                   f"review {snap.get('review_verdict') or 'not reached'}"
                   + (f"; {degraded} model calls fell back to templates" if degraded else "")
                   + (" (dry run)." if snap.get("dry_run") else "."))
        L = [f"---\ntype: crew-report\nrun: {snap['id']}\nstatus: {snap['status']}\n"
             f"review: {snap.get('review_verdict') or ''}\nworkspace: {ws}\ndate: {CFG.now():%Y-%m-%d}\n---",
             f"# CV crew: {snap.get('project_slug') or snap['id']}", "", summary, "",
             "## Brief", "", snap["brief"].strip(), ""]
        if prd.get("success_metrics"):
            L += ["## PRD", "", "| target | value |", "|---|---|"]
            L += [f"| {k} | {v} |" for k, v in prd["success_metrics"].items()]
            L += ["", "Constraints: " + ", ".join(f"{k} = {v}" for k, v in (prd.get("constraints") or {}).items()), ""]
            if prd.get("assumptions"):
                L += ["Assumptions the PM made:"] + [f"- {a.get('field')}: {a.get('value')} ({a.get('rationale')})"
                                                    for a in prd["assumptions"]] + [""]
        L += ["## Who did what", "", "| agent | outcome | files | model calls |", "|---|---|---|---|"]
        for k, a in agents.items():
            calls = a.get("calls") or []
            routes = ", ".join(sorted({c["route"] for c in calls})) or "none"
            L.append(f"| {names.get(k, k)} | {a.get('decision') or a.get('status')} | {len(a.get('files', []))} | {routes} |")
        if esc:
            L += ["", "## Escalations raised", ""] + [f"- {names.get(k, k)} ({e.get('kind')}): {e.get('question')}" for k, e in esc]
        L += ["", "## Steps the crew does not run (by design)", "",
              f"- Train: `cd {ws} && dvc repro` (or `python train.py`) on a GPU host with the data in place",
              "- Optimize: `bash optimize.sh` on the target device (engines must be built where they run)",
              "- Deploy and monitor: follow `RUNBOOK.md`", "",
              "## Next in Drishti", "",
              f"- `/dataset-audit {ws}/data.yaml` once the data is collected",
              f"- `/train-run-review {ws}/runs` after training",
              f"- `/trt-export {ws}/runs/detect/train/weights/best.pt fp16` then `/jetson-deploy`", ""]
        if snap.get("error"):
            L += ["## Error", "", "```", snap["error"][-3000:], "```", ""]
        report.write_text("\n".join(L))
        return report

    def file(self, run_id: str, rel: str) -> str:
        snap = self.load().REGISTRY.snapshot(run_id)
        if not snap or not snap.get("workspace"):
            raise FileNotFoundError(run_id)
        root = Path(snap["workspace"]).resolve()
        p = (root / rel).resolve()
        if root not in p.parents:
            raise ValueError("path escapes workspace")
        return p.read_text(errors="ignore")


CREW = Crew()



# ════════════════════════════════════════════════════════════════════════════
#  Hardware broker — Codex's sandbox cannot see the GPU or NPU, so a build asks Drishti to run
#  a short allowlist of commands outside the sandbox: `drishti exec -- <command>`.
#  Only usable while a pipeline build is running (per-build pass in $DRISHTI_BUILD_PASS).
# ════════════════════════════════════════════════════════════════════════════
RUNSH_OK = {"--train", "--convert", "--test", "--resume", "--compare", "--list", "--mlflow", "--package", "--sync", "--doctor"}
DXRT_OK = {"-s", "--status", "-i", "--info", "-v", "--version", "-m", "--monitor", "-d", "--device"}


class Execs:
    def __init__(self) -> None:
        self.items: dict[str, dict] = {}
        self._env: dict[str, str] | None = None

    def _dir(self) -> Path:
        d = CFG.state_dir / "exec"
        d.mkdir(parents=True, exist_ok=True)
        return d

    def allowed(self, argv: list[str], cwd: Path) -> str | None:
        """None when the command may run, otherwise the reason it may not."""
        if not argv or not all(isinstance(a, str) for a in argv):
            return "empty command"
        home, cwd = Path.home().resolve(), cwd.resolve()
        if not cwd.is_dir() or (home not in cwd.parents and cwd != home):
            return "cwd must be an existing folder inside your home folder"
        prog, args = Path(argv[0]).name, argv[1:]
        if prog == "run.sh":
            deepx = Path(os.path.expanduser(str((HUB.cfg.get("engines") or {}).get("deepx", "~")))).resolve()
            if (cwd / argv[0]).resolve() != deepx / "run.sh":
                return f"run.sh is only allowed for the cv-lab engine ({deepx}/run.sh)"
            if not args or args[0] not in RUNSH_OK:
                return f"run.sh option must be one of {', '.join(sorted(RUNSH_OK))}"
        elif prog == "dxrt-cli":
            if not args or any(not (a in DXRT_OK or a.isdigit()) for a in args):
                return "dxrt-cli: only status/info/version/monitor are allowed (no reset, no firmware)"
        elif prog == "modalix":
            if not args or args[0] in {"shell"}:
                return "modalix: give a subcommand; the interactive shell is not allowed"
        elif prog not in {"run_model", "dxcom", "nvidia-smi"}:
            return f"{prog} is not on the hardware allowlist (run.sh in cv-lab, dxrt-cli -s, run_model, dxcom, modalix, nvidia-smi)"
        return None

    def _session_env(self) -> dict[str, str]:
        """Display variables from the desktop session, so cv-lab can open its stage windows from the service."""
        if self._env is None:
            code, out = run(["systemctl", "--user", "show-environment"], 5)
            keep = ("DISPLAY", "WAYLAND_DISPLAY", "XAUTHORITY", "DBUS_SESSION_BUS_ADDRESS", "XDG_RUNTIME_DIR")
            self._env = {k: v for k, _, v in (ln.partition("=") for ln in out.splitlines()) if k in keep} if code == 0 else {}
        return self._env

    async def start(self, argv: list[str], cwd: str, timeout_min: float) -> str:
        err = self.allowed(argv, Path(os.path.expanduser(cwd or "~")))
        if err:
            raise ValueError(err)
        xid = uuid.uuid4().hex[:8]
        log = self._dir() / f"{xid}.log"
        fh = open(log, "wb")
        proc = await asyncio.create_subprocess_exec(*argv, cwd=os.path.expanduser(cwd), stdout=fh, stderr=asyncio.subprocess.STDOUT,
                                                    stdin=asyncio.subprocess.DEVNULL, start_new_session=True,
                                                    env={**os.environ, **self._session_env()})
        fh.close()
        item = {"id": xid, "argv": argv, "cwd": cwd, "started": time.time(), "ended": None, "status": "running", "rc": None,
                "log": str(log), "proc": proc}
        self.items[xid] = item
        asyncio.create_task(self._watch(item, timeout_min * 60))
        return xid

    async def _watch(self, item: dict, timeout: float) -> None:
        proc = item["proc"]
        try:
            rc = await asyncio.wait_for(proc.wait(), timeout=timeout)
            item.update(rc=rc, status="done" if rc == 0 else "failed")
        except asyncio.TimeoutError:
            with contextlib.suppress(ProcessLookupError):
                os.killpg(proc.pid, signal.SIGTERM)
            item.update(rc=-15, status="timeout")
        item["ended"] = time.time()

    async def snapshot(self, xid: str, tail: int = 200, wait: float = 0) -> dict:
        item = self.items.get(xid)
        if not item:
            raise KeyError(xid)
        end = time.time() + min(max(wait, 0), 90)
        while item["status"] == "running" and time.time() < end:
            await asyncio.sleep(0.5)
        text = Path(item["log"]).read_text(errors="ignore") if Path(item["log"]).exists() else ""
        lines = redact(text).splitlines()
        return {k: item[k] for k in ("id", "argv", "cwd", "started", "ended", "status", "rc")} | {
            "lines": len(lines), "tail": "\n".join(lines[-tail:])}

    def cancel(self, xid: str) -> bool:
        item = self.items.get(xid)
        if not item or item["status"] != "running":
            return False
        with contextlib.suppress(ProcessLookupError):
            os.killpg(item["proc"].pid, signal.SIGTERM)
        item.update(status="cancelled")
        return True

    def cancel_all(self) -> None:
        for x in list(self.items):
            self.cancel(x)


EXECS = Execs()


# ════════════════════════════════════════════════════════════════════════════
#  The hub — chat-first front door: PM + the CV crew's role agents on the three engines
# ════════════════════════════════════════════════════════════════════════════
def reload_skills() -> None:
    global SKILLS
    SKILLS = load_skills()


from types import SimpleNamespace  # noqa: E402

import hub as hub_mod  # noqa: E402

HUB = hub_mod.Hub(SimpleNamespace(CFG=CFG, DBI=DBI, VAULT=VAULT, JOBS=JOBS, EXECS=EXECS, CREW=CREW, agent_oneshot=agent_oneshot,
                                  redact=redact, route=route, tier2=tier2, fleet_probe=fleet_probe, agents_available=agents_available,
                                  run=run, reload_skills=reload_skills, gpu_status=gpu_status, npu_status=npu_status))


# ════════════════════════════════════════════════════════════════════════════
#  The bridge — one brain for the dashboard, the Obsidian plugin and the CLI
# ════════════════════════════════════════════════════════════════════════════
from pydantic import BaseModel  # noqa: E402


class Ask(BaseModel):
    text: str
    agent: str | None = None
    source: str = "dashboard"
    cwd: str | None = None


class RunSkill(BaseModel):
    args: str = ""
    agent: str | None = None
    source: str = "dashboard"
    cwd: str | None = None


class Text(BaseModel):
    text: str
    title: str | None = None


class HubSend(BaseModel):
    run_id: str | None = None
    text: str


class AgentSay(BaseModel):
    text: str


class AgentAsk(BaseModel):
    question: str
    options: list[str] = []


class ExecReq(BaseModel):
    argv: list[str]
    cwd: str = "~"
    timeout_min: float = 360


def build_app():
    from fastapi import FastAPI, File, HTTPException, Request, UploadFile
    # `from __future__ import annotations` turns the `audio: UploadFile` hint into a string that pydantic resolves
    # against module globals, so it must live there or /api/voice/stt answers 500.
    globals()["UploadFile"], globals()["Request"] = UploadFile, Request
    from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse, Response, StreamingResponse

    @contextlib.asynccontextmanager
    async def lifespan(_app):
        VAULT.ensure()
        DBI.mark_interrupted()
        HUB.recover()

        async def fleet_loop():
            while True:
                with contextlib.suppress(Exception):
                    if CFG.fleet:
                        await asyncio.to_thread(fleet_probe)
                await asyncio.sleep(30)

        tasks = [asyncio.create_task(SCHED.loop()), asyncio.create_task(fleet_loop())]
        yield
        for t in tasks:
            t.cancel()
        for jid in list(JOBS.procs):
            JOBS._kill(jid)

    app = FastAPI(title="Drishti bridge", version=VERSION, lifespan=lifespan)

    @app.middleware("http")
    async def auth(request: Request, call_next):
        token = CFG.system.get("auth_token") or ""
        if token and request.url.path.startswith("/api/"):
            got = request.headers.get("x-drishti-token") or request.query_params.get("token")
            if got != token:
                return JSONResponse({"error": "unauthorized"}, status_code=401)
        return await call_next(request)

    @app.get("/")
    def index():
        return FileResponse(HERE / "web" / "index.html")

    @app.get("/api/state")
    async def state():
        fleet = (_cache.get("fleet") or (0, []))[1] if CFG.fleet else []
        jobs = DBI.all("SELECT id,created,started,ended,agent,skill,prompt,status,report,summary,source "
                       "FROM jobs WHERE tier=3 ORDER BY created DESC LIMIT 12")
        return {
            "name": CFG.system.get("name", "DRISHTI"), "tagline": CFG.system.get("tagline", ""),
            "version": VERSION, "now": CFG.now().isoformat(), "timezone": str(CFG.tz),
            "active_agent": DBI.get("active_agent") or CFG.agents.get("default", "claude"),
            "agents": agents_available(), "gpu": await asyncio.to_thread(gpu_status), "npu": await asyncio.to_thread(npu_status), "disk": disk_status(),
            "ollama": await asyncio.to_thread(ollama_status), "usage": usage_status(),
            "directives": VAULT.directives(),
            "skills": [s.public() for s in SKILLS.values() if s.name not in GRILL_NAMES],
            "quick_skills": CFG.dashboard.get("quick_skills", []), "schedule": SCHED.public(),
            "jobs": jobs, "outputs": VAULT.latest_outputs(int(CFG.dashboard.get("latest_outputs", 8))),
            "fleet": fleet, "voice": VOICE.status(), "terminals": list_terminals(), "vault": str(CFG.vault),
        }

    @app.post("/api/ask")
    async def ask(body: Ask):
        d = await route(body.text, body.agent)
        if d.skill in ("__grill__", "__crew__"):
            r = await HUB.send(None, body.text)
            return {"tier": 3, "hub_run_id": r["run_id"], "reason": d.reason, "answer": f"Started hub run {r['run_id']}. Open the dashboard to talk with the PM."}
        if d.tier == 1:
            reply = d.handler(None)
            VAULT.log_turn(body.source, body.text, 1, reply)
            return {"tier": 1, "answer": reply, "reason": d.reason}
        if d.tier == 2:
            reply, escalate = await tier2(d.text)
            if not escalate:
                VAULT.log_turn(body.source, body.text, 2, reply)
                return {"tier": 2, "answer": reply, "reason": d.reason}
            d.reason += " → escalated by tier 2"
        if not agents_available().get(d.agent, {}).get("installed", False):
            msg = f"{d.agent} CLI is not installed; cannot run Tier-3 work."
            return {"tier": 3, "answer": msg, "reason": d.reason, "error": True}
        jid = await JOBS.submit(d.text, d.agent, skill=d.skill, args=d.args, source=body.source, cwd=body.cwd)
        ack = f"On it — {CFG.agents[d.agent].get('label', d.agent)} job {jid}" + (f" running /{d.skill}" if d.skill else "")
        VAULT.log_turn(body.source, body.text, 3, ack + ". Report will land in outputs/.", d.agent)
        return {"tier": 3, "job_id": jid, "answer": ack, "agent": d.agent, "skill": d.skill, "reason": d.reason}

    @app.post("/api/skills/{name}/run")
    async def run_skill(name: str, body: RunSkill):
        if name not in SKILLS:
            raise HTTPException(404, "unknown skill")
        if name in GRILL_NAMES:
            raise HTTPException(400, "grilling is interactive: use /grill <idea> or the grill tab")
        agent = body.agent or SKILLS[name].meta.get("agent") or DBI.get("active_agent") or CFG.agents.get("default")
        jid = await JOBS.submit(f"/{name} {body.args}".strip(), agent, skill=name, args=body.args,
                                source=body.source, cwd=body.cwd)
        return {"job_id": jid, "agent": agent}

    @app.get("/api/skills")
    def skills():
        return [s.public() for s in SKILLS.values() if s.name not in GRILL_NAMES]

    @app.get("/api/jobs")
    def jobs(limit: int = 30):
        return DBI.all("SELECT * FROM jobs ORDER BY created DESC LIMIT ?", (limit,))

    @app.get("/api/jobs/{job_id}")
    def job(job_id: str):
        r = DBI.one("SELECT * FROM jobs WHERE id=?", (job_id,))
        if not r:
            raise HTTPException(404)
        return {**r, "log": list(JOBS.logs.get(job_id, []))[-400:]}

    @app.get("/api/jobs/{job_id}/stream")
    async def stream(job_id: str):
        if not DBI.one("SELECT id FROM jobs WHERE id=?", (job_id,)):
            raise HTTPException(404)

        async def gen():
            q: asyncio.Queue = asyncio.Queue()
            JOBS.subs[job_id].append(q)
            try:
                for item in list(JOBS.logs.get(job_id, [])):
                    yield f"data: {json.dumps(item)}\n\n"
                    if item["kind"] == "end":
                        return
                row = DBI.one("SELECT status FROM jobs WHERE id=?", (job_id,))
                if row["status"] not in ("queued", "running"):
                    yield f"data: {json.dumps({'kind': 'end', 'text': row['status'], 't': time.time()})}\n\n"
                    return
                while True:
                    try:
                        item = await asyncio.wait_for(q.get(), timeout=15)
                    except asyncio.TimeoutError:
                        yield ": ping\n\n"
                        continue
                    yield f"data: {json.dumps(item)}\n\n"
                    if item["kind"] == "end":
                        return
            finally:
                JOBS.subs[job_id].remove(q)
        return StreamingResponse(gen(), media_type="text/event-stream", headers={"Cache-Control": "no-cache"})

    @app.post("/api/jobs/{job_id}/cancel")
    def cancel(job_id: str):
        return {"cancelled": JOBS.cancel(job_id)}

    @app.post("/api/agent/{name}")
    def set_agent(name: str):
        if name not in CFG.agent_names:
            raise HTTPException(404)
        DBI.set("active_agent", name)
        return {"active_agent": name}

    @app.post("/api/directives/toggle/{line}")
    def toggle(line: int):
        VAULT.toggle_directive(line)
        return VAULT.directives()

    @app.post("/api/directives")
    def add_directive(body: Text):
        VAULT.add_directive(body.text)
        return VAULT.directives()

    @app.post("/api/capture")
    def capture(body: Text):
        return {"path": VAULT.rel(VAULT.capture(body.text, body.title))}

    @app.get("/api/report")
    def report(path: str):
        try:
            p = VAULT.safe(path)
        except ValueError:
            raise HTTPException(400)
        if not p.exists():
            raise HTTPException(404)
        return PlainTextResponse(p.read_text(errors="ignore"))

    @app.post("/api/terminal/{agent}")
    def terminal(agent: str, cwd: str | None = None):
        if agent not in CFG.agent_names:
            raise HTTPException(404)
        try:
            return open_terminal(agent, cwd)
        except RuntimeError as e:
            raise HTTPException(500, str(e))

    @app.post("/api/voice/stt")
    async def stt(audio: UploadFile = File(...)):
        if not VOICE.status()["stt"]:
            raise HTTPException(503, "faster-whisper not installed")
        data = await audio.read()
        suffix = Path(audio.filename or "a.webm").suffix or ".webm"
        return {"text": await asyncio.to_thread(VOICE.transcribe, data, suffix)}

    @app.post("/api/voice/tts")
    async def tts(body: Text):
        if not VOICE.status()["tts"]:
            raise HTTPException(503, "kokoro model files missing")
        return Response(await asyncio.to_thread(VOICE.speak, body.text), media_type="audio/wav")

    # ── CV crew ──
    # ── hardware broker (build agents only) ──
    def need_build_pass(request: Request) -> None:
        import hmac
        got = request.headers.get("x-drishti-build", "")
        if not HUB.exec_pass or not hmac.compare_digest(got, HUB.exec_pass):
            raise HTTPException(403, "hardware commands are only available to a running pipeline build")

    @app.post("/api/exec")
    async def exec_start(body: ExecReq, request: Request):
        need_build_pass(request)
        try:
            xid = await EXECS.start(body.argv, body.cwd, min(max(body.timeout_min, 1), 480))
        except ValueError as e:
            raise HTTPException(403, str(e))
        return await EXECS.snapshot(xid, tail=20)

    @app.get("/api/exec/{xid}")
    async def exec_get(xid: str, request: Request, tail: int = 200, wait: float = 0):
        need_build_pass(request)
        try:
            return await EXECS.snapshot(xid, tail=min(max(tail, 1), 2000), wait=wait)
        except KeyError:
            raise HTTPException(404, "no such command")

    @app.post("/api/exec/{xid}/cancel")
    async def exec_cancel(xid: str, request: Request):
        need_build_pass(request)
        return {"cancelled": EXECS.cancel(xid)}

    # ── hub ──
    @app.get("/api/hub")
    async def hub_index():
        return {"roster": HUB.roster(), "runs": HUB.list(), "projects": {k: v.get("title", k) for k, v in HUB.projects().items()},
                "skills": len(HUB.skills_index()), "engines": {k: agents_available().get(k, {}) for k in CFG.agent_names}}

    @app.post("/api/hub/send")
    async def hub_send(body: HubSend):
        try:
            return await HUB.send(body.run_id, body.text)
        except KeyError:
            raise HTTPException(404, "no such run")
        except ValueError as e:
            raise HTTPException(400, str(e))

    @app.get("/api/hub/runs/{rid}")
    async def hub_run(rid: str, since: int = 0):
        try:
            return HUB.snapshot(rid, since)
        except KeyError:
            raise HTTPException(404, "no such run")

    @app.post("/api/hub/runs/{rid}/cancel")
    async def hub_cancel(rid: str):
        try:
            HUB.cancel_run(rid)
        except KeyError:
            raise HTTPException(404, "no such run")
        return HUB.snapshot(rid)

    @app.get("/api/hub/skills")
    async def hub_skills(q: str = ""):
        items = HUB.pick_skills(q, 60) if q else HUB.skills_index()
        return [{"name": k["name"], "desc": k["desc"], "source": k["source"]} for k in items]

    @app.post("/api/hub/agent/say")
    async def hub_agent_say(body: AgentSay, request: Request):
        try:
            return HUB.agent_say(request.headers.get("x-drishti-build", ""), body.text)
        except PermissionError as e:
            raise HTTPException(403, str(e))

    @app.post("/api/hub/agent/ask")
    async def hub_agent_ask(body: AgentAsk, request: Request):
        try:
            return HUB.agent_ask(request.headers.get("x-drishti-build", ""), body.question, body.options)
        except PermissionError as e:
            raise HTTPException(403, str(e))

    @app.get("/api/hub/agent/answer/{qid}")
    async def hub_agent_answer(qid: str, request: Request, wait: float = 30):
        need_build_pass(request)
        return await HUB.agent_answer(qid, wait)

    @app.post("/api/reload")
    def reload():
        global SKILLS
        CFG.reload()
        SKILLS = load_skills()
        SCHED.load()
        CREW.apply()
        _cache.clear()
        return {"skills": len(SKILLS), "schedule": len(SCHED.entries)}

    return app


# ════════════════════════════════════════════════════════════════════════════
#  CLI
# ════════════════════════════════════════════════════════════════════════════
def _client():
    import httpx
    h = {"x-drishti-token": CFG.system.get("auth_token", "")} if CFG.system.get("auth_token") else {}
    return httpx.Client(base_url=f"http://{CFG.system.get('host', '127.0.0.1')}:{CFG.system.get('port', 8765)}",
                        headers=h, timeout=60)


def _follow(c, job_id: str) -> None:
    with c.stream("GET", f"/api/jobs/{job_id}/stream", timeout=None) as r:
        for line in r.iter_lines():
            if line.startswith("data: "):
                ev = json.loads(line[6:])
                tag = {"tool": "  ⚙ ", "status": "• ", "error": "✖ ", "end": "■ "}.get(ev["kind"], "")
                print(tag + ev["text"])
                if ev["kind"] == "end":
                    break


def doctor() -> int:
    ok = True

    def check(label: str, cond: bool, fix: str = "") -> None:
        nonlocal ok
        ok &= cond
        print(f"  {'✔' if cond else '✖'} {label}" + ("" if cond else f"   → {fix}"))

    print(f"DRISHTI {VERSION} · config {CFG.path}")
    check(f"vault {CFG.vault}", (CFG.vault / "CLAUDE.md").exists(), "run ./install.sh (copies vault_template/)")
    check(f"repos {CFG.repos}", CFG.repos.exists(), "create it or set paths.repos")
    check(f"{len(SKILLS)} skills loaded", len(SKILLS) > 0, "check paths.skills")
    o = ollama_status()
    check("ollama running", o["online"], "curl -fsSL https://ollama.com/install.sh | sh")
    if o["online"]:
        check("router/answer models pulled", not o["missing"], "ollama pull " + " ".join(o["missing"]))
    for n, a in agents_available().items():
        check(f"{a['label']} on PATH", a["installed"], {"claude": "npm i -g @anthropic-ai/claude-code",
                                                    "antigravity": "install Antigravity (agy), run agy once to log in",
                                                    "codex": "npm i -g @openai/codex"}.get(n, "install it"))
    check("nvidia-smi" if gpu_status() else "no NVIDIA GPU (fine: runs in CPU mode)", True)
    check("no credentials in the vault", not secrets_scan(), "run `drishti ask /secrets`, replace them with <rtsp-url>")
    if (CFG.raw.get("npu") or {}).get("enabled"):
        check("DeepX NPU (dxrt-cli)", bool(npu_status().get("online")), "install dxrt + driver, then `dxrt-cli -s`")
        check("dxcom compiler", bool(shutil.which(CFG.raw["npu"].get("compiler", "dxcom"))), "pip install dx-com")
    check("tmux", bool(shutil.which("tmux")), "sudo apt install tmux")
    v = VOICE.status()
    if v["enabled"]:
        check("faster-whisper", v["stt"], "pip install -r requirements-voice.txt")
        check("kokoro model files", v["tts"], "./install.sh downloads them into models/")
    if (CFG.raw.get("crew") or {}).get("enabled", True):
        ok_crew, err = CREW.available()
        check("CV crew (langgraph)", ok_crew, err or "pip install -r requirements-crew.txt")
        sens = (CFG.raw.get("crew") or {}).get("sensitive") or {}
        if sens.get("provider") == "ollama" and o["online"]:
            have = run(["ollama", "list"], 5)[1]
            check(f"crew sensitive model {sens.get('model')} pulled", sens.get("model", "").split(":")[0] in have,
                  f"ollama pull {sens.get('model')}")
    check("hallmark skill", "hallmark" in SKILLS, "skills/hallmark missing")
    for e in CFG.schedule:
        check(f"schedule '{e.get('name')}' → /{e.get('skill')}", e.get("skill") in SKILLS, "fix skill name")
    return 0 if ok else 1


def main() -> None:
    ap = argparse.ArgumentParser(prog="drishti", description="DRISHTI agentic OS")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("serve")
    p = sub.add_parser("ask"); p.add_argument("text", nargs="+"); p.add_argument("--agent"); p.add_argument("--no-follow", action="store_true")
    p = sub.add_parser("skill"); p.add_argument("name"); p.add_argument("args", nargs="*"); p.add_argument("--agent"); p.add_argument("--cwd")
    sub.add_parser("jobs"); sub.add_parser("doctor"); sub.add_parser("reload")
    p = sub.add_parser("capture"); p.add_argument("text", nargs="+")
    p = sub.add_parser("exec", help="run an allowlisted GPU/NPU command outside the agent sandbox (pipeline builds only)")
    p.add_argument("--cwd", default=os.getcwd()); p.add_argument("--detach", action="store_true"); p.add_argument("--timeout-min", type=float, default=360)
    p.add_argument("argv", nargs=argparse.REMAINDER)
    p = sub.add_parser("say", help="(build agents) post a message to the user in the hub thread"); p.add_argument("text", nargs="+")
    p = sub.add_parser("ask-user", help="(build agents) ask the user a question in the hub thread and wait for the answer")
    p.add_argument("question", nargs="+"); p.add_argument("--options", default="")
    p = sub.add_parser("exec-status"); p.add_argument("id"); p.add_argument("--tail", type=int, default=60)
    p.add_argument("--wait", type=float, default=0); p.add_argument("--cancel", action="store_true")
    a = ap.parse_args()

    if a.cmd == "serve":
        import uvicorn
        uvicorn.run(build_app(), host=CFG.system.get("host", "127.0.0.1"), port=int(CFG.system.get("port", 8765)),
                    log_level="warning")
    elif a.cmd == "doctor":
        sys.exit(doctor())
    else:
        with _client() as c:
            if a.cmd == "ask":
                r = c.post("/api/ask", json={"text": " ".join(a.text), "agent": a.agent, "source": "cli"}).json()
                print(f"[T{r['tier']}] {r['answer']}")
                if r.get("job_id") and not a.no_follow:
                    _follow(c, r["job_id"])
            elif a.cmd == "skill":
                r = c.post(f"/api/skills/{a.name}/run", json={"args": " ".join(a.args), "agent": a.agent,
                                                              "source": "cli", "cwd": a.cwd}).json()
                print(f"job {r['job_id']} on {r['agent']}")
                _follow(c, r["job_id"])
            elif a.cmd == "jobs":
                for j in c.get("/api/jobs").json():
                    print(f"{j['id']} {j['status']:<11} {j['agent'] or '':<7} {(j['skill'] or j['prompt'])[:60]}")
            elif a.cmd == "reload":
                print(c.post("/api/reload").json())
            elif a.cmd == "capture":
                print(c.post("/api/capture", json={"text": " ".join(a.text)}).json()["path"])
            elif a.cmd in ("say", "ask-user"):
                pf = CFG.state_dir / "build.pass"
                hdr = {"x-drishti-build": os.environ.get("DRISHTI_BUILD_PASS") or (pf.read_text().strip() if pf.exists() else "")}
                if a.cmd == "say":
                    r = c.post("/api/hub/agent/say", json={"text": " ".join(a.text)}, headers=hdr)
                    print("sent" if r.status_code == 200 else "refused: " + r.json().get("detail", r.text)); sys.exit(0 if r.status_code == 200 else 2)
                r = c.post("/api/hub/agent/ask", json={"question": " ".join(a.question), "options": [o for o in a.options.split(",") if o]}, headers=hdr)
                if r.status_code != 200:
                    print("refused:", r.json().get("detail", r.text)); sys.exit(2)
                qid = r.json()["qid"]
                while True:
                    ans = c.get(f"/api/hub/agent/answer/{qid}", params={"wait": 50}, headers=hdr, timeout=70).json()
                    if ans.get("answered"):
                        print(ans["text"]); sys.exit(0)
                    if ans.get("error"):
                        print(ans["error"]); sys.exit(1)
            elif a.cmd in ("exec", "exec-status"):
                pf = CFG.state_dir / "build.pass"
                hdr = {"x-drishti-build": os.environ.get("DRISHTI_BUILD_PASS") or (pf.read_text().strip() if pf.exists() else "")}

                def show(s: dict, full: bool) -> None:
                    print(f"[{s['status']}{'' if s['rc'] is None else ' rc=' + str(s['rc'])}] {' '.join(s['argv'])}  (id {s['id']}, {s['lines']} log lines)")
                    if full and s["tail"]:
                        print(s["tail"])
                if a.cmd == "exec":
                    argv = a.argv[1:] if a.argv[:1] == ["--"] else a.argv
                    r = c.post("/api/exec", json={"argv": argv, "cwd": a.cwd, "timeout_min": a.timeout_min}, headers=hdr)
                    if r.status_code != 200:
                        print("refused:", r.json().get("detail", r.text)); sys.exit(2)
                    s = r.json()
                    if a.detach:
                        show(s, False); print(f"poll with: drishti exec-status {s['id']} --wait 60"); sys.exit(0)
                    while s["status"] == "running":
                        s = c.get(f"/api/exec/{s['id']}", params={"wait": 60, "tail": 40}, headers=hdr, timeout=90).json()
                    s = c.get(f"/api/exec/{s['id']}", params={"tail": 400}, headers=hdr).json()
                    show(s, True); sys.exit(0 if s["rc"] == 0 else 1)
                else:
                    if a.cancel:
                        print(c.post(f"/api/exec/{a.id}/cancel", headers=hdr).json()); sys.exit(0)
                    r = c.get(f"/api/exec/{a.id}", params={"tail": a.tail, "wait": a.wait}, headers=hdr, timeout=max(60, a.wait + 30))
                    if r.status_code != 200:
                        print("refused:", r.json().get("detail", r.text)); sys.exit(2)
                    show(r.json(), True)


if __name__ == "__main__":
    main()
