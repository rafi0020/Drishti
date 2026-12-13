"""hub.py: the chat-first assistant hub.

You type one request. A PM (the CV crew's Product Manager, on Claude Code) talks with you, plans tasks and
routes them to the crew's role agents, which run on engines (Claude Code, Antigravity, Codex). Everything is a
message in one thread; agent blocks show who works on what. The PM follows the protocols in
crews/cvae/process/development-protocols (intent clarification, status protocol, parallel only when independent).

drishti.py owns the process-wide singletons and hands them in through `ctx` so this module has no import cycle.
"""
from __future__ import annotations

import asyncio
import contextlib
import json
import os
import re
import shutil
import subprocess
import time
import uuid
from pathlib import Path

import yaml

YES = re.compile(r"^\s*(y|yes|yep|yeah|go|go ahead|ok|okay|approve|approved|do it|proceed|confirm|sure|start|run it|install it)\b", re.I)
NO = re.compile(r"^\s*(n|no|nope|stop|cancel|don'?t|abort|not now|wait|skip)\b", re.I)
HEAVY = re.compile(r"\b(train(ing)?|fine-?tun\w*|run\.sh\s+--(train|convert|resume)|dxcom|quantiz\w*|compile|run_model|modalix\s+(compile|bench|eval-det|run))\b", re.I)
STATUS_RX = re.compile(r"\*\*Status:\*\*\s*(DONE_WITH_CONCERNS|DONE|BLOCKED|NEEDS_CONTEXT)", re.I)
ASK_RX = re.compile(r"<ask>(.*?)</ask>", re.S)
GITHUB_RX = re.compile(r"^https://github\.com/[\w.-]+/[\w.-]+(?:/tree/[\w./-]+)?/?$")

PM_PROTOCOL = """You are the PM of the user's computer-vision engineering hub (the CV crew's Product Manager). You are the only agent that talks to the user.
You plan, route work to role agents, and report. You never do the engineering yourself.

How you behave (the user's own protocols):
1. Intent clarification. Score the request 0-4: ambiguous scope, no explicit path/project, multiple possible intents, first interaction.
   0-1: proceed, say what you will do in one or two sentences. 2: show a short routing summary (intent, scope, which roles) and ask for a quick OK.
   3+: ask 2-4 multiple-choice questions (each with your recommended answer). Never more than two clarification rounds; after that state your assumptions and proceed.
   If the user says "go", "just do it", "you decide", skip questions. Never ask what you can find out yourself (files, devices, skills, the vault).
2. Approvals. No approvals for read-only work (research, reading, planning, reviewing). Ask in chat (set "confirm") only before: GPU/NPU-heavy work (training, long compiles),
   anything that writes to a device or to deepx-aiplayer, anything irreversible (deleting data, git beyond new branches), and installing skills. Never git push.
3. Delegation. Each task goes to ONE role agent and must stand alone: a specific brief, the exact files/paths to read, acceptance criteria, constraints. Give only the context the task needs.
   Chain tasks that depend on each other (research -> design -> plan; plan -> build -> test -> review) with depends_on. Run tasks in parallel only if they are independent.
   Limits: one GPU job and one NPU job at a time, one build-mode (Codex) task at a time, three agents active at most.
4. Status protocol. Role agents end with DONE, DONE_WITH_CONCERNS, BLOCKED or NEEDS_CONTEXT. You never ignore BLOCKED or NEEDS_CONTEXT; you never retry the same blocked approach three times.
5. Closeout. When the work is finished, say what was done, what was verified and what was not, what artifacts/branches exist, and the single best next step.
6. Be brief. Plain language, no hype. Keep the user informed in short messages. Evidence over vibes: cite files and numbers; say "not verified" when you did not check.
7. Skills. Pick skills per task from the candidate list (use the exact names). Only list skills in the role's allowed list. If a needed skill is not installed and you know a public GitHub repo for it, propose installing it ("install"); the user must say yes first.
8. Never put credentials or credentialed URLs in anything. Jetson/TensorRT is parked.

Reply with ONE JSON object and nothing else:
{
  "say": "markdown message to the user (short)",
  "questions": [{"id": "q1", "text": "...", "options": ["...", "..."], "rec": "your recommended answer"}],
  "confirm": {"text": "what will happen and why you need a yes", "task_ids": ["t3"]} | null,
  "tasks": [{"id": "t1", "role": "<role key>", "title": "...", "brief": "...", "skills": ["..."], "depends_on": [], "needs": ["gpu"|"npu"|"device"], "engine": "optional override"}],
  "cancel": ["task ids to cancel"], "retry": ["task ids to run again with the new context"],
  "install": [{"name": "skill-name", "url": "https://github.com/owner/repo[/tree/branch/path]", "why": "..."}],
  "project": "project key from the registry or null",
  "status": "working" | "waiting" | "done"
}
Use "questions" or "confirm" only when you truly need the user; then set status "waiting". Task ids must be new and unique within the run (t1, t2, ...)."""


def _jparse(raw: str) -> dict | None:
    if not raw:
        return None
    t = raw.strip()
    m = re.search(r"```(?:json)?\s*(\{.*\})\s*```", t, re.S)
    if m:
        t = m.group(1)
    for cand in (t, t[t.find("{"): t.rfind("}") + 1] if "{" in t else ""):
        with contextlib.suppress(Exception):
            d = json.loads(cand)
            if isinstance(d, dict):
                return d
    return None


class Hub:
    def __init__(self, ctx) -> None:
        self.x = ctx
        self.runs: dict[str, dict] = {}
        self.pm_lock: dict[str, asyncio.Lock] = {}
        self.pm_again: set[str] = set()
        self.pm_task: dict[str, asyncio.Task] = {}
        self.sched: dict[str, asyncio.Task] = {}
        self.running: dict[str, asyncio.Task] = {}      # "run:task" -> asyncio task
        self.build_lock = asyncio.Lock()
        self.sem = asyncio.Semaphore(3)
        self.gpu_users = 0
        self._exec_pass = ""
        self.passes: dict[str, tuple[str, str]] = {}
        self._skills: tuple[float, list[dict]] = (0.0, [])
        self.waiters: dict[str, asyncio.Future] = {}

    def _prims(self) -> None:
        """asyncio locks bind to one event loop; recreate them if the loop changed (tests, reloads)."""
        loop = asyncio.get_running_loop()
        if getattr(self, "_loop", None) is not loop:
            self._loop = loop
            self.build_lock, self.sem = asyncio.Lock(), asyncio.Semaphore(3)
            self.pm_lock, self.pm_again, self.sched, self.running = {}, set(), {}, {}
            self.pm_task = {}

    # ── config ──
    @property
    def cfg(self) -> dict:
        return self.x.CFG.raw.get("hub") or {}

    def projects(self) -> dict:
        return self.cfg.get("projects") or {}

    def _p(self, v) -> Path:
        return Path(os.path.expanduser(str(v)))

    @property
    def exec_pass(self) -> str:
        return self._exec_pass

    @exec_pass.setter
    def exec_pass(self, v: str) -> None:
        """Mirrored to state/build.pass (0600): the Codex sandbox strips environment variables."""
        self._exec_pass = v
        f = self.x.CFG.state_dir / "build.pass"
        if v:
            f.write_text(v)
            f.chmod(0o600)
        else:
            f.unlink(missing_ok=True)

    # ── roster ──
    def roster(self) -> list[dict]:
        cat = {}
        with contextlib.suppress(Exception):
            ok, _ = self.x.CREW.available()
            if ok:
                cat = {a["key"]: a for a in self.x.CREW.runner.catalog()["agents"]}
        out = []
        for key, r in (self.cfg.get("roles") or {}).items():
            c = cat.get(key, {})
            out.append({"key": key, "name": c.get("name") or r.get("name") or key, "job": c.get("job", r.get("job", "")),
                        "reads": c.get("reads", []), "writes": c.get("writes", []), "asks_you": c.get("asks_you", ""),
                        "never": c.get("never", ""), "engine": r.get("engine", "claude"), "mode": r.get("mode", "readonly"),
                        "effort": r.get("effort"), "skills": r.get("skills", []), "web": bool(r.get("web"))})
        return out

    def role(self, key: str) -> dict | None:
        return next((r for r in self.roster() if r["key"] == key), None)

    # ── skills on this machine ──
    @staticmethod
    def _skill_meta(f: Path) -> tuple[str, str]:
        try:
            head = f.read_text(errors="ignore")[:3000]
        except OSError:
            return f.parent.name, ""
        m = re.match(r"^---\n(.*?)\n---", head, re.S)
        fm = {}
        if m:
            with contextlib.suppress(yaml.YAMLError):
                fm = yaml.safe_load(m.group(1)) or {}
            if not isinstance(fm, dict) or not fm:      # tolerate bad yaml: grab name/description by regex
                n = re.search(r"(?m)^name:\s*(.+)$", m.group(1))
                dsc = re.search(r"(?m)^description:\s*(.+)$", m.group(1))
                fm = {"name": n and n.group(1).strip(), "description": dsc and dsc.group(1).strip()}
        return str(fm.get("name") or f.parent.name), str(fm.get("description") or "")

    def skills_index(self, force: bool = False) -> list[dict]:
        """Every skill installed on this machine: Drishti's, ~/.claude/skills, ~/.codex/skills and enabled plugins."""
        if not force and time.time() - self._skills[0] < 300:
            return self._skills[1]
        seen: dict[str, dict] = {}
        dirs = [("drishti", self.x.CFG.skills_dir), ("claude", Path.home() / ".claude/skills"), ("codex", Path.home() / ".codex/skills")]
        for src, d in dirs:
            if not d.is_dir():
                continue
            for f in sorted(d.glob("*/SKILL.md")):
                name, desc = self._skill_meta(f)
                if name in seen and src != "drishti":
                    continue
                seen[name] = {"name": name, "desc": desc[:300], "path": str(f), "source": src}
        cache = Path.home() / ".claude/plugins/cache"       # installed plugins only (marketplace copies, docs and the trash are not skills in use)
        if cache.is_dir():
            latest: dict[tuple[str, str], tuple[str, Path]] = {}
            for f in cache.glob("*/*/*/skills/*/SKILL.md"):
                plugin, ver, key = f.parts[-5], f.parts[-4], (f.parts[-5], f.parent.name)
                if key not in latest or ver > latest[key][0]:
                    latest[key] = (ver, f)
            for (plugin, _), (_, f) in sorted(latest.items()):
                name, desc = self._skill_meta(f)
                full = f"{plugin}:{name}"
                if full not in seen:
                    seen[full] = {"name": full, "desc": desc[:300], "path": str(f), "source": f"plugin:{plugin}"}
        self._skills = (time.time(), list(seen.values()))
        return self._skills[1]

    def pick_skills(self, text: str, n: int = 30) -> list[dict]:
        toks = {t for t in re.findall(r"[a-z0-9][a-z0-9+-]{2,}", text.lower())}
        scored = []
        for s in self.skills_index():
            hay = set(re.findall(r"[a-z0-9][a-z0-9+-]{2,}", (s["name"] + " " + s["desc"]).lower()))
            sc = len(toks & hay) + (3 if s["source"] == "drishti" else 0)
            if sc:
                scored.append((sc, s))
        scored.sort(key=lambda p: -p[0])
        return [s for _, s in scored[:n]]

    def skill_text(self, name: str, cap: int = 6000) -> str:
        s = next((k for k in self.skills_index() if k["name"] == name), None)
        if not s:
            return ""
        t = Path(s["path"]).read_text(errors="ignore")
        return re.sub(r"\A---\n.*?\n---\n", "", t, flags=re.S).strip()[:cap]

    # ── runs ──
    def _dir(self) -> Path:
        d = self.x.CFG.state_dir / "hub"
        d.mkdir(parents=True, exist_ok=True)
        return d

    def save(self, run: dict) -> None:
        f = self._dir() / f"{run['id']}.json"
        tmp = f.with_suffix(".tmp")
        tmp.write_text(json.dumps(run, default=str))
        os.replace(tmp, f)

    def get(self, rid: str) -> dict:
        if rid in self.runs:
            return self.runs[rid]
        f = self._dir() / f"{rid}.json"
        if not re.fullmatch(r"[0-9a-z]{4,12}", rid) or not f.exists():
            raise KeyError(rid)
        self.runs[rid] = json.loads(f.read_text())
        return self.runs[rid]

    def home(self) -> dict:
        with contextlib.suppress(KeyError):
            return self.get("home")
        run = {"id": "home", "title": "Quick chat", "created": time.time(), "status": "idle", "project": None, "messages": [],
               "tasks": [], "pending": None, "rounds": 0, "kind": "home"}
        self.runs["home"] = run
        self.save(run)
        return run

    def new_run(self, title: str) -> dict:
        run = {"id": uuid.uuid4().hex[:8], "title": title[:80], "created": time.time(), "status": "planning", "project": None,
               "messages": [], "tasks": [], "pending": None, "rounds": 0, "kind": "run"}
        self.runs[run["id"]] = run
        self.save(run)
        return run

    def list(self) -> list[dict]:
        out = []
        for f in self._dir().glob("*.json"):
            with contextlib.suppress(Exception):
                r = self.get(f.stem)
                out.append({"id": r["id"], "title": r["title"], "created": r["created"], "status": r["status"], "kind": r.get("kind", "run"),
                            "waiting": bool(r.get("pending")), "tasks": len(r["tasks"]), "done": sum(t["status"] == "done" for t in r["tasks"])})
        return sorted(out, key=lambda r: (r["kind"] != "home", -r["created"]))

    def post(self, run: dict, frm: str, text: str, kind: str = "text", data=None) -> dict:
        m = {"i": len(run["messages"]), "ts": time.time(), "from": frm, "kind": kind, "text": text, "data": data}
        run["messages"].append(m)
        self.save(run)
        return m

    def hours(self, run: dict) -> float:
        return sum(max(0.0, (t.get("ended") or time.time()) - t["started"]) for t in run["tasks"] if t.get("started")) / 3600

    def snapshot(self, rid: str, since: int = 0) -> dict:
        if rid == "home":
            self.home()
        run = self.get(rid)
        agents = []
        for r in self.roster():
            ts = [t for t in run["tasks"] if t["role"] == r["key"]]
            cur = next((t for t in ts if t["status"] in ("running", "asking")), None) or (ts[-1] if ts else None)
            state = "idle"
            if cur:
                state = {"running": "working", "asking": "waiting", "done": "done", "failed": "failed", "blocked": "blocked",
                         "pending": "queued", "cancelled": "idle", "needs_ok": "waiting"}.get(cur["status"], "idle")
            last = ""
            if cur and cur.get("job_id"):
                logs = self.x.JOBS.logs.get(cur["job_id"])
                last = " | ".join(i["text"][:120] for i in list(logs)[-3:] if i["kind"] in ("text", "tool", "status")) if logs else ""
            agents.append({"key": r["key"], "name": r["name"], "engine": r["engine"], "mode": r["mode"], "state": state,
                           "task": cur and {"id": cur["id"], "title": cur["title"], "skills": cur.get("skills", []), "started": cur.get("started"),
                                            "ended": cur.get("ended"), "summary": cur.get("summary", ""), "last": last}})
        pm_busy = rid in self.pm_lock and self.pm_lock[rid].locked()
        return {**{k: v for k, v in run.items() if k != "messages"}, "messages": run["messages"][since:], "total": len(run["messages"]),
                "agents": agents, "pm_busy": pm_busy, "hours": round(self.hours(run), 2),
                "engines": {k: self.x.agents_available().get(k, {}).get("installed", False) for k in self.x.CFG.agent_names},
                "gpu_build": self.x.DBI.get("gpu_build") == "1"}

    # ── user input ──
    async def send(self, rid: str | None, text: str) -> dict:
        self._prims()
        text = (text or "").strip()
        if not text:
            raise ValueError("write something first")
        text = self.x.redact(text)
        if rid:
            run = self.get(rid)
        else:
            # one box: quick questions are answered inline, anything bigger becomes a run
            d = await self.x.route(text, None)
            if d.tier <= 2:
                run = self.home()
                self.post(run, "user", text)
                try:
                    if d.tier == 1:
                        reply = d.handler(None)
                    else:
                        reply, escalate = await self.x.tier2(d.text)
                        if escalate:
                            raise RuntimeError("escalate")
                    self.x.VAULT.log_turn("hub", text, d.tier, reply)
                    self.post(run, "pm", reply, data={"tier": d.tier})
                    return {"run_id": "home", "inline": True}
                except RuntimeError:
                    pass
            run = self.new_run(text)
        self.post(run, "user", text)
        if self.resolve_agent_question(run, text):
            return {"run_id": run["id"]}
        if run.get("pending") and run["pending"]["kind"] in ("confirm", "install"):
            if await self._answer_confirm(run, text):
                return {"run_id": run["id"]}
        elif run.get("pending"):
            run["pending"] = None          # a free-text answer to questions: the PM reads it from the thread
            self.save(run)
        if run["kind"] == "home":
            run = self.new_run(text)
            self.post(run, "user", text)
        asyncio.create_task(self._pm_turn(run["id"], "the user wrote a message"))
        return {"run_id": run["id"]}

    async def _answer_confirm(self, run: dict, text: str) -> bool:
        pend = run["pending"]
        if YES.match(text):
            run["pending"] = None
            self.save(run)
            if pend["kind"] == "install":
                for item in pend["items"]:
                    await asyncio.to_thread(self._install, run, item)
            for tid in pend.get("task_ids", []):
                t = next((t for t in run["tasks"] if t["id"] == tid), None)
                if t and t["status"] == "needs_ok":
                    t["status"] = "pending"
                    t["approved"] = True
            self.save(run)
            self.post(run, "system", "Confirmed. Going ahead.")
            self._kick(run["id"])
            asyncio.create_task(self._pm_turn(run["id"], "the user confirmed: " + pend["text"]))
            return True
        if NO.match(text):
            run["pending"] = None
            for tid in pend.get("task_ids", []):
                t = next((t for t in run["tasks"] if t["id"] == tid), None)
                if t and t["status"] == "needs_ok":
                    t["status"] = "cancelled"
            self.save(run)
            asyncio.create_task(self._pm_turn(run["id"], "the user declined: " + pend["text"]))
            return True
        return False                     # something else: the PM reads it and re-plans

    # ── PM ──
    def _hardware(self) -> str:
        x = self.x
        ram = 0
        with contextlib.suppress(Exception):
            ram = int(next(l for l in open("/proc/meminfo") if l.startswith("MemTotal")).split()[1]) // 1048576
        gpus = x.gpu_status() or []
        npu = (x.npu_status() or {}).get("online")
        return (f"This machine: {os.cpu_count()} CPU threads, {ram} GB RAM, "
                + (", ".join(f"{g.get('name', 'GPU')} {round(g.get('mem_total', 0) / 1024)} GB" for g in gpus) if gpus else "no NVIDIA GPU")
                + (", DeepX NPU online" if npu else ", no local NPU")
                + (" (Ollama is unloaded for GPU tasks)" if gpus else "") + ".")

    def _context(self, project: str | None) -> str:
        x, eng = self.x, self.cfg.get("engines") or {}
        engines = "; ".join(f"{k}: {self._p(v)}" for k, v in eng.items()) or "none configured"
        devs = "; ".join(f"{d['name']} {'online' if d['online'] else 'OFFLINE'}" + (f" disk {d['disk_pct']}%" if d.get("disk_pct") is not None else "") for d in x.fleet_probe()) or "none configured"
        lines = [f"Time: {x.CFG.now():%Y-%m-%d %H:%M %Z}. Vault: {x.CFG.vault} (CLAUDE.md is the map). Hardware work folders: {engines}.",
                 self._hardware() + " Devices: " + devs + ".",
                 "Registered projects: " + (", ".join(f"{k} ({v.get('title', k)})" for k, v in self.projects().items()) or "none") + "."]
        if project and project in self.projects():
            p = self.projects()[project]
            g = p.get("gates", {})
            lines += [f"Project {project}: repo {self._p(p['repo'])}; dataset {self._p(p['dataset'])}; baseline {p.get('baseline_weights', '-')}; targets {', '.join(p.get('targets', []))}; "
                      f"calibration frames from {p.get('calib_extra_video', '-')} (never for test metrics); gates: INT8-vs-FP32 mAP50-95 drop <= {g.get('max_primary_drop')}, class recall drop <= {g.get('max_class_recall_drop')}, FPS >= {g.get('min_fps')} per stream."]
        if self.cfg.get("facts"):
            lines.append("Facts: " + " ".join(str(f) for f in self.cfg["facts"]))
        return "\n".join(lines)

    def _facts(self, project: str, cap: int = 40_000) -> str:
        """Files read-only roles need, inlined with credentials stripped (they have no shell)."""
        x, proj, eng = self.x, self.projects()[project], self.cfg.get("engines") or {}
        repo, ds = self._p(proj["repo"]), self._p(proj["dataset"])
        deepx, sima = self._p(eng.get("deepx", "~")), self._p(eng.get("sima", "~"))
        parts: list[tuple[str, str]] = []

        def add(title: str, path: Path, limit: int) -> None:
            with contextlib.suppress(OSError):
                if path.is_file():
                    parts.append((f"{title} ({path})", x.redact(path.read_text(errors="ignore"))[:limit]))
        try:
            names = (yaml.safe_load((ds / "data.yaml").read_text()) or {}).get("names", [])
            lines = [f"data.yaml names: {names}"]
            for split in ("train", "valid", "val", "test"):
                imgs, labs = ds / split / "images", ds / split / "labels"
                if imgs.is_dir():
                    counts: dict[str, int] = {}
                    for lf in labs.glob("*.txt"):
                        for ln in lf.read_text(errors="ignore").splitlines():
                            if ln.strip():
                                counts[ln.split()[0]] = counts.get(ln.split()[0], 0) + 1
                    per = {names[int(k)] if names and int(k) < len(names) else k: v for k, v in sorted(counts.items(), key=lambda kv: int(kv[0]))}
                    lines.append(f"{split}: {sum(1 for _ in imgs.iterdir())} images, instances per class {per}")
            parts.append((f"Dataset summary ({ds})", "\n".join(lines)))
        except Exception as e:
            parts.append(("Dataset summary", f"could not read: {e}"))
        add("Project README", repo / "README.md", 4000)
        with contextlib.suppress(Exception):
            cfgy = yaml.safe_load((repo / "config.yml").read_text()) or {}
            cfgy.pop("cameras", None)
            parts.append(("Project config.yml without cameras", x.redact(yaml.safe_dump(cfgy, sort_keys=False))[:4000]))
        add("cv-lab README", deepx / "README.md", 7000)
        add("cv-lab config.yaml", deepx / "config.yaml", 4000)
        add("sima-lab README", sima / "README.md", 4000)
        add("sima-lab zoo baseline", sima / "docs" / "zoo_baseline.md", 3000)
        add("Vault stack", x.VAULT.root / "wiki" / "stack.md", 3000)
        out, used = [], 0
        for title, body in parts:
            block = f"## {title}\n{body.strip()}\n"
            block = block[: max(0, cap - used)]
            out.append(block)
            used += len(block)
        return "\n".join(out)

    def _transcript(self, run: dict, n: int = 40) -> str:
        lines = []
        for m in run["messages"][-n:]:
            who = {"user": "USER", "pm": "PM", "system": "SYSTEM"}.get(m["from"], m["from"].upper())
            body = m["text"] or (json.dumps(m["data"])[:600] if m.get("data") else "")
            t = body if len(body) < 1500 else body[:1500] + " …[truncated]"
            lines.append(f"[{who}] {t}")
        return "\n".join(lines)

    def _tasks_table(self, run: dict) -> str:
        if not run["tasks"]:
            return "(no tasks yet)"
        return "\n".join(f"- {t['id']} [{t['status']}] {t['role']}/{t.get('engine', '?')}: {t['title']}"
                         + (f" (depends on {', '.join(t['depends_on'])})" if t.get("depends_on") else "")
                         + (f" -> {t.get('summary', '')[:200]}" if t.get("summary") else "") for t in run["tasks"])

    async def _pm_turn(self, rid: str, reason: str) -> None:
        self._prims()
        run = self.get(rid)
        lock = self.pm_lock.setdefault(rid, asyncio.Lock())
        if lock.locked():
            self.pm_again.add(rid)
            return
        async with lock:
            self.pm_task[rid] = asyncio.current_task()
            try:
                await self._pm_once(run, reason)
            except asyncio.CancelledError:
                self.pm_again.discard(rid)
                run["status"] = "waiting"
                self.save(run)
            except Exception as e:
                self.post(run, "system", f"The PM hit a problem: {str(e)[:300]}", kind="error")
                run["status"] = "waiting"
                self.save(run)
        if rid in self.pm_again:
            self.pm_again.discard(rid)
            asyncio.create_task(self._pm_turn(rid, "more happened while you were thinking"))

    async def _pm_once(self, run: dict, reason: str) -> None:
        x, pmcfg = self.x, self.cfg.get("pm") or {}
        roles = self.roster()
        text_for_skills = " ".join(m["text"] for m in run["messages"][-6:])
        cands = self.pick_skills(text_for_skills)
        roster_txt = "\n".join(f"- {r['key']} ({r['name']}) on {r['engine']}, {r['mode']}: {r['job'][:160]} | allowed skills: {', '.join(r['skills']) or 'any relevant'}" for r in roles)
        skills_txt = "\n".join(f"- {s['name']}: {s['desc'][:110]}" for s in cands) or "(none matched)"
        pend = run.get("pending")
        prompt = "\n\n".join([
            PM_PROTOCOL,
            f"# This turn\nWhy you are being called: {reason}.\nClarification rounds used so far: {run.get('rounds', 0)}.\nPending question to the user: {json.dumps(pend)[:600] if pend else 'none'}.",
            f"# Context\n{self._context(run.get('project'))}",
            f"# Role agents (task roles)\n{roster_txt}",
            f"# Candidate skills (installed on this machine)\n{skills_txt}",
            f"# Task list\n{self._tasks_table(run)}",
            f"# Conversation\n{self._transcript(run)}",
            "Reply with the JSON object now."])
        run["status"] = "planning"
        self.save(run)
        raw = await x.agent_oneshot(pmcfg.get("engine", "claude"), prompt, timeout=float(pmcfg.get("timeout_min", 6)) * 60,
                                    effort=pmcfg.get("effort", "medium"), add_dirs=[str(x.CFG.vault)])
        d = _jparse(raw)
        if not d:
            self.post(run, "pm", (raw or "I could not structure my reply.")[:1500])
            run["status"] = "waiting"
            self.save(run)
            return
        self._apply(run, d)

    def _apply(self, run: dict, d: dict) -> None:
        x = self.x
        if d.get("project") in self.projects():
            run["project"] = d["project"]
        say = x.redact(str(d.get("say") or "").strip())
        if say:
            self.post(run, "pm", say)
        for tid in d.get("cancel") or []:
            self._cancel_task(run, str(tid))
        for tid in d.get("retry") or []:
            t = next((t for t in run["tasks"] if t["id"] == str(tid)), None)
            if t and t["status"] in ("failed", "blocked", "done", "cancelled"):
                t.update(status="pending", started=None, ended=None, summary="", job_id=None, reported=False)
        existing = {t["id"] for t in run["tasks"]}
        new_ids = []
        drishti_skills = {k["name"] for k in self.skills_index() if k["source"] == "drishti"}
        for t in d.get("tasks") or []:
            r = self.role(str(t.get("role", "")))
            tid = str(t.get("id") or f"t{len(run['tasks']) + 1}")
            if not r or tid in existing:
                continue
            allowed = set(r["skills"])
            skills = [s for s in (t.get("skills") or []) if not allowed or s in allowed or s in drishti_skills][:6]
            needs = set(t.get("needs") or [])
            if r["mode"] == "build" and HEAVY.search(f"{t.get('title', '')} {t.get('brief', '')}"):
                needs.add("gpu")           # engine-side safety net: heavy work is always confirmed
            engine = t.get("engine") if t.get("engine") in x.CFG.agent_names else r["engine"]
            run["tasks"].append({"id": tid, "role": r["key"], "engine": engine, "mode": r["mode"], "title": str(t.get("title", tid))[:120],
                                 "brief": x.redact(str(t.get("brief", ""))), "skills": skills, "depends_on": [str(i) for i in (t.get("depends_on") or [])],
                                 "needs": sorted(needs), "status": "pending", "approved": False, "created": time.time()})
            existing.add(tid)
            new_ids.append(tid)
        installs = [i for i in (d.get("install") or []) if isinstance(i, dict) and GITHUB_RX.match(str(i.get("url", "")))]
        heavy = [t for t in run["tasks"] if t["id"] in new_ids and t["needs"] and not t["approved"]]
        conf = d.get("confirm") or {}
        run["pending"] = None
        if d.get("questions"):
            run["rounds"] = run.get("rounds", 0) + 1
            qs = [{"id": str(q.get("id", f"q{i + 1}")), "text": x.redact(str(q.get("text", ""))), "options": [str(o) for o in (q.get("options") or [])][:5],
                   "rec": str(q.get("rec", ""))} for i, q in enumerate(d["questions"][:4]) if isinstance(q, dict)]
            run["pending"] = {"kind": "questions", "items": qs, "text": "questions"}
            self.post(run, "pm", "", kind="questions", data={"items": qs})
        elif installs:
            run["pending"] = {"kind": "install", "items": installs, "text": "install skills: " + ", ".join(i.get("name", "?") for i in installs),
                              "task_ids": [t["id"] for t in heavy]}
            self.post(run, "pm", "", kind="confirm", data={"text": "I'd like to install " + ", ".join(f"**{i.get('name', '?')}** from {i['url']}" for i in installs) + ". Skills are instructions the agents will follow, so only say yes if you trust the source.",
                                                            "options": ["yes, install", "no"]})
        elif heavy or conf:
            ids = [t["id"] for t in heavy] or [str(i) for i in (conf.get("task_ids") or [])]
            for t in run["tasks"]:
                if t["id"] in ids and t["status"] == "pending":
                    t["status"] = "needs_ok"
            msg = conf.get("text") or ("These tasks use the GPU/NPU or change devices: " + ", ".join(f"{t['id']} {t['title']}" for t in run["tasks"] if t["id"] in ids) + ". OK to run them?")
            run["pending"] = {"kind": "confirm", "text": msg, "task_ids": ids}
            self.post(run, "pm", "", kind="confirm", data={"text": msg, "options": ["go", "not now"]})
        status = d.get("status") if d.get("status") in ("working", "waiting", "done") else "working"
        if run["pending"]:
            status = "waiting"
        busy = any(t["status"] in ("pending", "running") for t in run["tasks"])
        run["status"] = status if (status != "working" or busy) else "waiting"
        if status == "done" and not any(t["status"] in ("pending", "running", "asking", "needs_ok") for t in run["tasks"]):
            run["status"] = "done"
        self._write_note(run)
        self.save(run)
        self._kick(run["id"])

    # ── task scheduling ──
    def _kick(self, rid: str) -> None:
        self._prims()
        t = self.sched.get(rid)
        if t and not t.done():
            return
        self.sched[rid] = asyncio.create_task(self._schedule(rid))

    def _cancel_task(self, run: dict, tid: str) -> None:
        t = next((t for t in run["tasks"] if t["id"] == tid), None)
        if not t or t["status"] in ("done", "failed", "cancelled"):
            return
        if t["status"] == "running":
            task = self.running.get(f"{run['id']}:{tid}")
            if t.get("job_id"):
                self.x.JOBS.cancel(t["job_id"])
            if task:
                task.cancel()
        t.update(status="cancelled", ended=time.time())
        self.save(run)

    async def _schedule(self, rid: str) -> None:
        run = self.get(rid)
        while True:
            runnable = []
            for t in run["tasks"]:
                if t["status"] != "pending":
                    continue
                deps = [next((d for d in run["tasks"] if d["id"] == i), None) for i in t["depends_on"]]
                if any(d is None or d["status"] in ("failed", "cancelled", "blocked") for d in deps):
                    t.update(status="blocked", summary="a task it depends on did not finish")
                    continue
                if all(d["status"] == "done" for d in deps):
                    runnable.append(t)
            started = False
            for t in runnable:
                key = f"{rid}:{t['id']}"
                if key in self.running:
                    continue
                if t["needs"] and not t["approved"]:
                    t["status"] = "needs_ok"
                    if not run.get("pending"):
                        run["pending"] = {"kind": "confirm", "text": f"{t['title']} uses {', '.join(t['needs'])}. OK to run it?", "task_ids": [t["id"]]}
                        self.post(run, "pm", "", kind="confirm", data={"text": run["pending"]["text"], "options": ["go", "not now"]})
                    self.save(run)
                    continue
                if t["mode"] == "build" and any(r["mode"] == "build" and r["status"] == "running" for r in run["tasks"]):
                    continue                     # one build-mode (Codex) task at a time
                if t["needs"] and any(r["needs"] and r["status"] == "running" and set(r["needs"]) & set(t["needs"]) for r in run["tasks"]):
                    continue                     # one GPU job and one NPU job at a time
                t["status"] = "running"
                t["started"] = time.time()
                self.save(run)
                self.running[key] = asyncio.create_task(self._run_task(rid, t["id"]))
                started = True
            self.save(run)
            if any(k.startswith(rid + ":") for k in self.running):
                await asyncio.sleep(1.5)
                continue
            if started:
                continue
            break
        await self._after_tasks(run)

    async def _after_tasks(self, run: dict) -> None:
        """No task is running: the PM reports, plans the next step, or hands the thread back to the user."""
        interesting = [t for t in run["tasks"] if not t.get("reported") and t["status"] in ("done", "failed", "blocked", "asking", "cancelled")]
        if not interesting or run.get("pending"):
            return
        for t in interesting:
            t["reported"] = True
        self.save(run)
        names = ", ".join(f"{t['id']} {t['status']}" for t in interesting)
        await self._pm_turn(run["id"], f"tasks finished: {names}. Report briefly, then plan the next step (or close out if everything is done)")

    async def _run_task(self, rid: str, tid: str) -> None:
        x = self.x
        run = self.get(rid)
        t = next(t for t in run["tasks"] if t["id"] == tid)
        r = self.role(t["role"]) or {}
        self.post(run, t["role"], f"Starting: **{t['title']}**" + (f" (skills: {', '.join(t['skills'])})" if t["skills"] else ""), kind="event", data={"task": tid})
        try:
            prompt = self._task_prompt(run, t, r)
            if t["mode"] == "build":
                result, state = await self._run_build(run, t, prompt)
            else:
                jid = uuid.uuid4().hex[:8]
                x.DBI.exec("INSERT INTO jobs(id,created,started,tier,agent,skill,prompt,status,report,source) VALUES(?,?,?,?,?,?,?,?,?,?)",
                           (jid, time.time(), time.time(), 3, t["engine"], "hub:" + t["role"], t["title"][:300], "running", "", "hub"))
                try:
                    async with self.sem:
                        out = await x.agent_oneshot(t["engine"], prompt, timeout=float(self.cfg.get("task_timeout_min", 40)) * 60,
                                                    effort=r.get("effort"), add_dirs=self._add_dirs(run))
                    result, state = x.redact(out).strip(), "done"
                    x.DBI.exec("UPDATE jobs SET status='done', ended=? WHERE id=?", (time.time(), jid))
                except BaseException:
                    x.DBI.exec("UPDATE jobs SET status='failed', ended=? WHERE id=?", (time.time(), jid))
                    raise
            m = STATUS_RX.search(result or "")
            tag = m.group(1).upper() if m else "DONE"
            status = state if state == "failed" else {"DONE": "done", "DONE_WITH_CONCERNS": "done", "BLOCKED": "blocked", "NEEDS_CONTEXT": "blocked"}[tag]
            ask = ASK_RX.search(result or "")
            clean = ASK_RX.sub("", result or "").strip()
            summary = re.sub(r"\s+", " ", clean)[:240] if clean else ""
            if not result:
                status, summary = "failed", "the agent returned nothing"
            t.update(status=status, ended=time.time(), summary=summary, result=clean[:60000])
            self._save_result(run, t, clean)
            self.post(run, t["role"], clean[:20000] or "(no output)", kind="result", data={"task": tid, "status": tag if m else status, "title": t["title"]})
            if ask and status != "failed":
                qs = self._ask_items(ask.group(1))
                run["pending"] = {"kind": "questions", "items": qs, "text": "agent question", "from": t["role"]}
                t["status"] = "asking"
                self.post(run, t["role"], "", kind="questions", data={"items": qs, "from": t["role"]})
        except asyncio.CancelledError:
            t.update(status="cancelled", ended=time.time())
        except Exception as e:
            t.update(status="failed", ended=time.time(), summary=str(e)[:300])
            self.post(run, t["role"], f"Failed: {str(e)[:400]}", kind="error", data={"task": tid})
        finally:
            self.running.pop(f"{rid}:{tid}", None)
            self.save(run)

    def _ask_items(self, body: str) -> list[dict]:
        raw = body.strip()
        items = None
        with contextlib.suppress(Exception):
            v = json.loads(raw)
            items = v.get("questions") if isinstance(v, dict) else v
        if not isinstance(items, list) or not items:
            items = [{"text": raw}]
        out = []
        for i, q in enumerate(items[:4]):
            q = q if isinstance(q, dict) else {"text": str(q)}
            out.append({"id": f"a{i + 1}", "text": str(q.get("text", "")), "options": [str(o) for o in (q.get("options") or [])][:5], "rec": str(q.get("rec", ""))})
        return out

    def _add_dirs(self, run: dict) -> list[str]:
        out = [str(self.x.CFG.vault), str(Path(__file__).resolve().parent), str(Path.home() / ".claude/skills"), str(Path.home() / ".codex/skills")]
        p = self.projects().get(run.get("project") or "")
        eng = self.cfg.get("engines") or {}
        for v in ([p["repo"], p["dataset"]] if p else []) + list(eng.values()):
            out.append(str(self._p(v)))
        return out

    def _task_prompt(self, run: dict, t: dict, r: dict) -> str:
        deps = []
        for i in t["depends_on"]:
            d = next((d for d in run["tasks"] if d["id"] == i), None)
            if d and d.get("result"):
                deps.append(f"## Result of {d['id']} ({d['role']}): {d['title']}\n{d['result'][:12000]}")
        skills = []
        for name in t["skills"]:
            body = self.skill_text(name)
            s = next((k for k in self.skills_index() if k["name"] == name), None)
            if body and s:
                skills.append(f'<skill name="{name}" path="{s["path"]}">\n{body}\n</skill>')
        card = (f"Role card: {r.get('job', '')}\nReads: {', '.join(r.get('reads', []))}\nWrites: {', '.join(r.get('writes', []))}\n"
                f"Asks the user: {r.get('asks_you', '')}\nNever: {r.get('never', '')}")
        out = [f"You are the {r.get('name', t['role'])} of the user's CV engineering crew, working on engine {t['engine']} for task {t['id']}: {t['title']}.",
               f"Vault (shared memory): {self.x.CFG.vault}. Read {self.x.CFG.vault}/CLAUDE.md first when you can open files.",
               f"<role_card>\n{card}\n</role_card>", f"<context>\n{self._context(run.get('project'))}\n</context>"]
        if t["mode"] != "build" and run.get("project") in self.projects():
            out.append("# Facts already read for you (credentials removed). You have no shell here: do not try to run commands; use web search/fetch only for external facts.\n<facts>\n"
                       + self._facts(run["project"]) + "\n</facts>")
        out += skills + deps + [f"# Your task\n{t['brief']}"]
        rules = ["No credentials or credentialed URLs anywhere; write <rtsp-url> / <redacted>.", "Never git push, never delete data, never touch the parked Jetson fleet.",
                 "deepx-aiplayer: read-only (one small .dxnn benchmark into ~/drishti-bench/ at most). No device passwords or firmware."]
        if t["mode"] == "build":
            rules += [f"Work on a git branch named drishti/{run['id']} in every repo you change.", "GPU/NPU/Docker are invisible in your sandbox: use `drishti exec -- <command>` (see the build-cv-project skill).",
                      "To talk to the user run `drishti say \"...\"` (info) or `drishti ask-user \"question\" --options a,b` (it waits for the answer).",
                      "Tests first for new code (tdd). Every number you report must come from a command you ran."]
        else:
            rules += ["You are read-only: do not create or edit files; your whole final reply is your deliverable.",
                      "If you genuinely need the user, end with <ask>[{\"text\": \"...\", \"options\": [\"..\"], \"rec\": \"..\"}]</ask> (max 3 questions)."]
        out.append("# Rules\n" + "\n".join(f"- {line}" for line in rules))
        out.append("# Finish\nEnd with: **Status:** DONE | DONE_WITH_CONCERNS | BLOCKED | NEEDS_CONTEXT, then **Summary:** one or two sentences.")
        return "\n\n".join(out)

    async def _run_build(self, run: dict, t: dict, prompt: str) -> tuple[str, str]:
        x = self.x
        async with self.build_lock:
            gpu = "gpu" in t["needs"] or "npu" in t["needs"]
            token = uuid.uuid4().hex
            self.passes[token] = (run["id"], t["id"])
            self.exec_pass = token
            free = gpu and self.cfg.get("free_gpu", True)
            if free:
                self.gpu_users += 1
                x.DBI.set("gpu_build", "1")
                for m in {x.CFG.router.get("router_model"), x.CFG.router.get("answer_model")} - {None}:
                    await asyncio.to_thread(x.run, ["ollama", "stop", str(m)], 15)
            try:
                eng = self.cfg.get("engines") or {}
                extra = ["-c", "sandbox_workspace_write.network_access=true"] if t["engine"] == "codex" else []
                jid = await x.JOBS.submit(prompt, t["engine"], source="hub", cwd=str(self._p(eng.get("deepx", "~"))),
                                          timeout_min=float(self.cfg.get("build_timeout_min", 360)), effort=(self.role(t["role"]) or {}).get("effort"),
                                          add_dirs=self._add_dirs(run) + [str(Path.home() / "sima-dev"), str(Path.home() / "work/repos")], extra_args=extra,
                                          env={"DRISHTI_BUILD_PASS": token})
                t["job_id"] = jid
                self.save(run)
                await x.JOBS.done_events[jid].wait()
                row = x.DBI.one("SELECT status, report, summary FROM jobs WHERE id=?", (jid,)) or {}
                body = ""
                if row.get("report"):
                    f = x.VAULT.root / row["report"]
                    if f.exists():
                        body = re.sub(r"\A---\n.*?\n---\n", "", f.read_text(errors="ignore"), flags=re.S)
                return body, ("done" if row.get("status") == "done" else "failed")
            finally:
                self.exec_pass = ""
                self.passes.pop(token, None)
                x.EXECS.cancel_all()
                if free:
                    self.gpu_users = max(0, self.gpu_users - 1)
                    if not self.gpu_users:
                        x.DBI.set("gpu_build", "0")

    def _save_result(self, run: dict, t: dict, text: str) -> None:
        d = self.x.VAULT.root / "wiki" / "projects" / (run.get("project") or "hub") / "runs" / run["id"]
        d.mkdir(parents=True, exist_ok=True)
        (d / f"{t['id']}-{t['role']}.md").write_text(
            f"---\ntype: hub-task\nrun: {run['id']}\ntask: {t['id']}\nrole: {t['role']}\nengine: {t['engine']}\nstatus: {t['status']}\n---\n# {t['title']}\n\n{text}\n")

    def _write_note(self, run: dict) -> None:
        d = self.x.VAULT.root / "wiki" / "projects" / (run.get("project") or "hub") / "runs"
        d.mkdir(parents=True, exist_ok=True)
        body = "\n\n".join(f"**{m['from']}**: {m['text']}" for m in run["messages"] if m["kind"] in ("text", "result") and m["text"])
        (d / f"{run['id']}.md").write_text(f"---\ntype: hub-run\nid: {run['id']}\nstatus: {run['status']}\n---\n# {run['title']}\n\n{self.x.redact(body)}\n")

    # ── skill installation (only after the user said yes) ──
    def _install(self, run: dict, item: dict) -> None:
        url = str(item.get("url", ""))
        if not GITHUB_RX.match(url):
            self.post(run, "system", f"Refused to install from {url}: only https://github.com/ repositories are allowed.", kind="error")
            return
        tmp = Path(os.environ.get("TMPDIR", "/tmp")) / f"drishti-skill-{uuid.uuid4().hex[:6]}"
        try:
            m = re.match(r"https://github\.com/([\w.-]+/[\w.-]+)(?:/tree/([\w./-]+))?/?$", url)
            repo, tree = m.group(1), m.group(2) or ""
            r = subprocess.run(["git", "clone", "--depth", "1", f"https://github.com/{repo}.git", str(tmp)], capture_output=True, text=True, timeout=120)
            if r.returncode != 0:
                raise RuntimeError(r.stderr.strip()[-200:])
            parts = tree.split("/", 1)
            sub = parts[1] if len(parts) > 1 else ""
            root = (tmp / sub).resolve() if sub else tmp.resolve()
            if tmp.resolve() not in root.parents and root != tmp.resolve():
                raise RuntimeError("path escapes the repository")
            found = [p.parent for p in root.rglob("SKILL.md") if ".git" not in p.parts][:10]
            if not found:
                raise RuntimeError("no SKILL.md found in that repository path")
            names = []
            for d in found:
                dest = self.x.CFG.skills_dir / re.sub(r"[^a-z0-9._-]+", "-", d.name.lower())
                if dest.exists():
                    continue
                shutil.copytree(d, dest, ignore=shutil.ignore_patterns(".git", "node_modules", "__pycache__"), symlinks=False)
                names.append(dest.name)
            self.x.reload_skills()
            self._skills = (0.0, [])
            self.post(run, "system", f"Installed skill(s): {', '.join(names) or 'none new (already present)'} from {url}. Scripts inside were copied but not run.")
        except Exception as e:
            self.post(run, "system", f"Install failed: {str(e)[:300]}", kind="error")
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    # ── agents talking to the user from inside a build ──
    def agent_say(self, token: str, text: str) -> dict:
        rid, tid = self.passes.get(token, (None, None))
        if not rid:
            raise PermissionError("no running build for this pass")
        run = self.get(rid)
        t = next((t for t in run["tasks"] if t["id"] == tid), {})
        self.post(run, t.get("role", "agent"), self.x.redact(text)[:4000], kind="text", data={"task": tid})
        return {"ok": True}

    def agent_ask(self, token: str, question: str, options: list[str]) -> dict:
        rid, tid = self.passes.get(token, (None, None))
        if not rid:
            raise PermissionError("no running build for this pass")
        run = self.get(rid)
        t = next((t for t in run["tasks"] if t["id"] == tid), {})
        qid = uuid.uuid4().hex[:6]
        item = {"id": qid, "text": self.x.redact(question)[:1000], "options": options[:5], "rec": ""}
        run["pending"] = {"kind": "agent_question", "items": [item], "text": question[:200], "from": t.get("role"), "qid": qid}
        self.post(run, t.get("role", "agent"), "", kind="questions", data={"items": [item], "from": t.get("role")})
        self.waiters[qid] = asyncio.get_event_loop().create_future()
        return {"qid": qid}

    async def agent_answer(self, qid: str, wait: float) -> dict:
        fut = self.waiters.get(qid)
        if not fut:
            return {"answered": False, "error": "unknown question"}
        with contextlib.suppress(asyncio.TimeoutError):
            await asyncio.wait_for(asyncio.shield(fut), timeout=min(wait, 60))
        if fut.done():
            self.waiters.pop(qid, None)          # kept until the agent has read it, so a late poll still gets the answer
            return {"answered": True, "text": fut.result()}
        return {"answered": False}

    def resolve_agent_question(self, run: dict, text: str) -> bool:
        p = run.get("pending")
        fut = self.waiters.get(p.get("qid")) if p and p["kind"] == "agent_question" else None
        if fut is None:
            return False
        if not fut.done():
            fut.set_result(text)
        run["pending"] = None
        self.save(run)
        return True

    def cancel_run(self, rid: str) -> None:
        run = self.get(rid)
        pm = self.pm_task.get(rid)
        thinking = bool(pm and not pm.done())
        if thinking:
            pm.cancel()
        self.pm_again.discard(rid)
        for t in run["tasks"]:
            self._cancel_task(run, t["id"])
        run["pending"] = None
        run["status"] = "waiting"
        self.post(run, "system", "Stopped the PM's thinking and all running tasks." if thinking else "Cancelled all running tasks.")
        self.save(run)

    def recover(self) -> None:
        """A restart kills running tasks; mark them failed so the thread does not wait forever."""
        for f in self._dir().glob("*.json"):
            with contextlib.suppress(Exception):
                r = json.loads(f.read_text())
                changed = False
                for t in r["tasks"]:
                    if t["status"] in ("running", "asking"):
                        t.update(status="failed", ended=time.time(), summary="interrupted by a Drishti restart")
                        changed = True
                if changed:
                    r["status"] = "waiting"
                    r["messages"].append({"i": len(r["messages"]), "ts": time.time(), "from": "system", "kind": "error",
                                          "text": "Drishti restarted: running tasks were interrupted. Ask the PM to retry them.", "data": None})
                    f.write_text(json.dumps(r, default=str))
        self.x.DBI.set("gpu_build", "0")
        self.exec_pass = ""
