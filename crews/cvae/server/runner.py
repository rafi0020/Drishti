"""
server/runner.py — drives the LangGraph CV crew for a UI (Drishti or server/app.py).

One run = one RunSession on a worker thread. The graph pauses at interrupt()
points (PM gates); the UI answers with reply(). The session is also the graph's
OBSERVER (see graph._observed), so it knows, live:

  * which agent is working right now, and which are done / waiting / failed
  * every model call each agent made (provider, model, sensitive, latency, degraded)
  * the files each agent wrote, its latest decision, the escalations it raised

Finished runs are persisted as JSON so the run history survives restarts.
"""

from __future__ import annotations

import json
import os
import threading
import time
import traceback
import uuid
from pathlib import Path
from typing import Any, Callable, Optional

from langgraph.types import Command

import config
from graph import build_graph
from state import new_state

PHASE_LABELS = {
    "intake": "Intake", "architecture": "Architecture", "data": "Data engineering",
    "curation": "Dataset curation", "mlops": "MLOps", "codegen": "Code generation",
    "optimize": "Optimization", "review": "Review", "testing": "Test generation",
    "deploy": "Deploy plan", "documentation": "Documentation", "monitor": "Monitoring", "done": "Done",
}

# The crew, in plain words: what each agent is for, what it reads and writes,
# how it uses a model, and what it is NOT allowed to do.
AGENTS = [
    {"key": "product_manager", "name": "Product manager", "phase": "intake", "node": "intake",
     "job": "Turns your brief into a PRD with concrete targets, says what it assumed, asks at most "
            "4 questions, and decides at every gate whether the crew may go on.",
     "reads": ["your brief", "your replies", "escalations from the other agents"],
     "writes": ["PRD: success metrics, constraints, assumptions, confidence"],
     "model": "reasoning", "sensitive": False,
     "asks_you": "At intake, architecture and review sign-off, and whenever confidence is under the floor "
                 "or a specialist escalates.",
     "never": "Never asks something it can infer; never lets the crew past a gate below the confidence floor."},
    {"key": "cv_architect", "name": "CV architect", "phase": "architecture", "node": "architect",
     "job": "Chooses the task type, model family, training strategy, export path and class list, "
            "and reuses your in-house patterns (TrackAlertVoter, per-camera SQLite WAL, …).",
     "reads": ["PRD", "pattern library"], "writes": ["architecture spec"],
     "model": "reasoning", "sensitive": False,
     "asks_you": "Escalates a metric trade-off, e.g. a smaller backbone to hold FPS on an edge target.",
     "never": "Never changes a PM-owned metric on its own."},
    {"key": "data_engineer", "name": "Data engineer", "phase": "data", "node": "data",
     "job": "Writes data.yaml and the data card: leakage-safe splits by site or camera, CVAT annotation, "
            "DVC versioning.",
     "reads": ["architecture spec"], "writes": ["data plan"], "model": None, "sensitive": False,
     "asks_you": "Doesn't.", "never": "Doesn't call a model. Template-driven, so it's deterministic."},
    {"key": "dataset_curator", "name": "Dataset curator", "phase": "curation", "node": "curation",
     "job": "Checks that annotators can tell the classes apart and that splits can't leak, then writes the "
            "annotation guide and quality checklist.",
     "reads": ["architecture spec", "data plan", "PRD"], "writes": ["curation report"],
     "model": "reasoning", "sensitive": False,
     "asks_you": "Escalates an ambiguous taxonomy, or too few classes for the mAP target.",
     "never": "Never relabels or touches real data."},
    {"key": "mlops_engineer", "name": "MLOps engineer", "phase": "mlops", "node": "mlops",
     "job": "Writes CI, the DVC pipeline, ZenML, Prometheus and Grafana config, Kubernetes and compose files.",
     "reads": ["PRD", "architecture spec"], "writes": ["MLOps plan"], "model": None, "sensitive": False,
     "asks_you": "Doesn't.", "never": "Never deploys. Manifests only."},
    {"key": "code_generation", "name": "Code generation", "phase": "codegen", "node": "codegen",
     "job": "Writes train.py, infer.py (TrackAlertVoter, per-camera SQLite WAL, atomic state), export.py, "
            "drift_check.py, Dockerfile and params.yaml.",
     "reads": ["architecture spec", "PRD"], "writes": ["generated code"],
     "model": "code", "sensitive": True,
     "asks_you": "Doesn't.",
     "never": "Never sends code to an external model. Refinement runs on the local sensitive route, "
              "and falls back to the template if the model output is unusable."},
    {"key": "optimizer", "name": "Optimizer", "phase": "optimize", "node": "optimize",
     "job": "Picks INT8 or FP16 and the export format for the target, then writes optimize.sh and the "
            "optimization spec.",
     "reads": ["PRD", "architecture spec"], "writes": ["optimization spec"],
     "model": "reasoning", "sensitive": False,
     "asks_you": "Escalates when INT8 is estimated to cost more mAP than the budget allows.",
     "never": "Never runs optimize.sh. You run it on the target device."},
    {"key": "reviewer", "name": "Reviewer", "phase": "review", "node": "review",
     "job": "Runs ruff, mypy and bandit on the generated project plus a synthetic latency probe. Blocks "
            "only on security findings or missing code; lint is advisory.",
     "reads": ["generated project"], "writes": ["review report", "quality + benchmark results"],
     "model": None, "sensitive": False,
     "asks_you": "Raises a conflict when code is missing or the security scan fails.",
     "never": "The latency probe is synthetic. Real latency comes from trt-export on the device."},
    {"key": "test_gen", "name": "Test generator", "phase": "testing", "node": "testgen",
     "job": "Writes a pytest suite: TrackAlertVoter unit tests, a mocked worker integration test, a "
            "latency benchmark.",
     "reads": ["architecture spec", "PRD"], "writes": ["test suite"], "model": "code", "sensitive": True,
     "asks_you": "Doesn't.", "never": "Never sends test code to an external model."},
    {"key": "doc_gen", "name": "Doc generator", "phase": "documentation", "node": "docgen",
     "job": "Writes architecture, deployment and API docs from everything the crew decided.",
     "reads": ["all plans and reports"], "writes": ["docs"], "model": "drafting", "sensitive": False,
     "asks_you": "Doesn't.", "never": "Never removes a heading or factual claim when enriching a template."},
    {"key": "sre", "name": "SRE", "phase": "monitor", "node": "sre",
     "job": "Writes RUNBOOK.md with the exact deploy and monitor commands, plus the drift-watch plan.",
     "reads": ["PRD", "review report"], "writes": ["monitoring plan"], "model": None, "sensitive": False,
     "asks_you": "After a passing review, asks whether drift should trigger retraining. That's a cost "
                 "decision, and it's yours.",
     "never": "Never deploys and never retrains on its own."},
]
AGENT_BY_KEY = {a["key"]: a for a in AGENTS}
NO_AGENT_PHASES = {"deploy": "Deliberately not automated: the SRE runbook carries the exact deploy "
                             "commands for you to run."}


def agent_files() -> dict[str, list[str]]:
    """Which generated files each agent owns, from templates.for_owner()."""
    import templates
    spec = {"model_family": "YOLO26", "classes": ["object"]}
    prd = {"success_metrics": {}, "constraints": {"deploy_target": config.DEFAULT_DEPLOY_TARGET}}
    owners = {"data_engineer": "data", "mlops_engineer": "mlops", "code_generation": "codegen",
              "dataset_curator": "curation", "optimizer": "optimizer", "test_gen": "testgen", "doc_gen": "docgen"}
    out = {k: sorted(templates.for_owner(spec, prd, "example", o)) for k, o in owners.items()}
    out["sre"] = ["RUNBOOK.md"]
    return out


def catalog() -> dict:
    files = agent_files()
    routes = {}
    import router
    for a in AGENTS:
        if a["model"]:
            try:
                routes[a["key"]] = router.describe(router._resolve(a["model"], a["sensitive"]))
            except Exception as e:  # residency violation etc.
                routes[a["key"]] = f"blocked: {e}"
    return {
        "agents": [{**a, "files": files.get(a["key"], []), "route": routes.get(a["key"])} for a in AGENTS],
        "phases": [{"key": p, "label": PHASE_LABELS[p],
                    "agent": next((a["key"] for a in AGENTS if a["phase"] == p), None),
                    "gate": p in config.SIGN_OFF_GATES, "note": NO_AGENT_PHASES.get(p)}
                   for p in config.PHASE_ORDER],
        "execution": dict(config.EXECUTION), "dry_run": config.DRY_RUN,
        "confidence_floor": config.PRD_CONFIDENCE_FLOOR, "max_questions": config.MAX_QUESTIONS_PER_GATE,
        "workspace_root": config.WORKSPACE_ROOT,
        "sensitive_route": router.describe(dict(config.SENSITIVE_ROUTE)),
    }


def now_ms() -> int:
    return int(time.time() * 1000)


class RunCancelled(Exception):
    pass


class RunSession:
    """One project run, driven by a worker thread; also the graph observer."""

    def __init__(self, brief: str, *, auto_approve: bool = False, source: str = "ui",
                 on_finish: Optional[Callable[[dict], None]] = None) -> None:
        self.id = uuid.uuid4().hex[:10]
        self.brief = brief
        self.source = source
        self.auto_approve = auto_approve or config.AUTO_APPROVE
        self.thread_id = str(uuid.uuid4())
        self.status = "starting"        # starting|running|awaiting_input|completed|error|cancelled
        self.created_at = now_ms()
        self.updated_at = now_ms()
        self.finished_at: Optional[int] = None
        self.state: dict[str, Any] = {}
        self.interrupt: Optional[dict] = None
        self.error: Optional[str] = None
        self.events: list[dict] = []
        self.current: Optional[str] = None
        self.dry_run = config.DRY_RUN
        self.agents: dict[str, dict] = {
            a["key"]: {"status": "idle", "started": None, "ended": None, "runs": 0, "ms": 0,
                       "decision": None, "files": [], "escalations": [], "calls": [], "degraded": 0}
            for a in AGENTS}
        self._on_finish = on_finish
        self._app = build_graph(observer=self)
        self._cfg = {"configurable": {"thread_id": self.thread_id}, "recursion_limit": 100}
        self._lock = threading.Lock()
        self._resume_value: Optional[str] = None
        self._resume_event = threading.Event()
        self._cancel = False
        self._started = False

    # --- observer ---------------------------------------------------------- #
    def node_start(self, node: str, agent: str, state: dict) -> None:
        if self._cancel:
            raise RunCancelled()
        a = self.agents[agent]
        a.update(status="running", started=now_ms(), ended=None)
        a["runs"] += 1
        self.current = agent
        label = AGENT_BY_KEY[agent]["name"]
        msg = f"{label} is checking the gate" if node == "gate" else f"{label} started"
        self._event("agent_start", msg, {"agent": agent, "node": node})

    def node_end(self, node: str, agent: str, delta: dict) -> None:
        a = self.agents[agent]
        a["ended"] = now_ms()
        a["ms"] += a["ended"] - (a["started"] or a["ended"])
        files = list(dict.fromkeys(delta.get("generated_files", []) or []))
        a["files"] = sorted(set(a["files"]) | set(files))
        decs = delta.get("decisions_log") or []
        if decs:
            a["decision"] = decs[-1].get("decision")
        escs = delta.get("escalations") or []
        for e in escs:
            a["escalations"].append({"kind": e.get("kind"), "question": e.get("question"),
                                     "affects": e.get("affects_metric")})
            self._event("escalation", f"{AGENT_BY_KEY[agent]['name']} escalated ({e.get('kind')}): "
                                      f"{e.get('question')}", {"agent": agent, **e})
        waiting = bool(delta.get("pending_user_questions"))
        a["status"] = "waiting" if (agent == "product_manager" and waiting) else "done"
        if self.current == agent:
            self.current = None
        bits = [a["decision"] or "done"]
        if files:
            bits.append(f"{len(files)} files")
        self._event("agent_end", f"{AGENT_BY_KEY[agent]['name']}: " + ", ".join(bits),
                    {"agent": agent, "node": node, "files": files})

    def node_error(self, node: str, agent: str, exc: Exception) -> None:
        if isinstance(exc, RunCancelled):
            return
        self.agents[agent]["status"] = "error"
        self._event("error", f"{AGENT_BY_KEY[agent]['name']} failed: {exc}", {"agent": agent})

    def on_call(self, call: dict) -> None:
        a = self.agents.get(call["agent"])
        if a is None:
            return
        a["calls"] = (a["calls"] + [call])[-20:]
        if not call["ok"]:
            a["degraded"] += 1
        name = AGENT_BY_KEY[call["agent"]]["name"]
        where = call["route"] + (" (rerouted: sensitive)" if call.get("rerouted") else "")
        if call["ok"]:
            msg = f"{name} → {where}, {call['task_class']}, {call['ms']} ms" + (" (dry run)" if call["dry_run"] else "")
        else:
            msg = f"{name} → {where} failed, using its deterministic default ({call['error']})"
        self._event("call", msg, call)

    # --- timeline ---------------------------------------------------------- #
    def _event(self, kind: str, message: str, data: Any = None) -> None:
        self.events.append({"ts": now_ms(), "kind": kind, "message": message, "data": data})
        self.events = self.events[-600:]
        self.updated_at = now_ms()

    def _set_status(self, status: str) -> None:
        self.status = status
        self.updated_at = now_ms()

    # --- control ----------------------------------------------------------- #
    def start(self) -> None:
        if self._started:
            return
        self._started = True
        self._event("run", f"Run started: {self.brief}")
        threading.Thread(target=self._drive, daemon=True, name=f"crew-{self.id}").start()

    def submit_reply(self, text: str) -> bool:
        with self._lock:
            if self.status != "awaiting_input":
                return False
            self._resume_value = text
            self._event("user", f"You: {text}")
            self._set_status("running")
            self.interrupt = None
            self._resume_event.set()
            return True

    def cancel(self) -> bool:
        if self.status in ("completed", "error", "cancelled"):
            return False
        self._cancel = True
        self._resume_event.set()
        return True

    # --- worker ------------------------------------------------------------ #
    def _drive(self) -> None:
        try:
            self._set_status("running")
            result = self._app.invoke(new_state(self.brief), self._cfg)
            self._handle(result)
            auto_left = 30
            while self.status == "awaiting_input":
                if self.auto_approve and auto_left > 0:
                    auto_left -= 1
                    self.submit_reply("approve")
                else:
                    self._resume_event.wait()
                self._resume_event.clear()
                if self._cancel:
                    raise RunCancelled()
                reply = self._resume_value or "approve"
                self._resume_value = None
                result = self._app.invoke(Command(resume=reply), self._cfg)
                self._handle(result)
        except RunCancelled:
            self._event("cancelled", "Run cancelled")
            self._set_status("cancelled")
        except Exception as exc:
            self.error = f"{exc}\n{traceback.format_exc()}"
            self._event("error", str(exc))
            self._set_status("error")
        finally:
            self._refresh_state()
            if self.status in ("completed", "error", "cancelled"):
                self.finished_at = now_ms()
                for a in self.agents.values():
                    if a["status"] in ("running", "waiting"):
                        a["status"] = "stopped" if self.status != "completed" else "done"
                if self._on_finish:
                    try:
                        self._on_finish(self.snapshot())
                    except Exception:
                        traceback.print_exc()

    def _refresh_state(self) -> None:
        try:
            values = self._app.get_state(self._cfg).values
            if values:
                self.state = dict(values)
        except Exception:
            pass

    def _handle(self, result: dict) -> None:
        self._refresh_state()
        interrupts = result.get("__interrupt__") if isinstance(result, dict) else None
        if interrupts:
            first = interrupts[0]
            payload = getattr(first, "value", first)
            self.interrupt = payload
            phase = payload.get("phase", "gate")
            qs = payload.get("questions", [])
            self.agents["product_manager"]["status"] = "waiting"
            self._event("gate", f"PM gate at {PHASE_LABELS.get(phase, phase)}: "
                                f"{len(qs)} question{'s' if len(qs) != 1 else ''} for you",
                        {"phase": phase, "questions": qs})
            self._set_status("awaiting_input")
            return
        self._event("done", "Project complete", {"workspace": self.state.get("workspace")})
        self._set_status("completed")

    # --- serialization ----------------------------------------------------- #
    def snapshot(self) -> dict:
        st = self.state or {}
        rr = st.get("artifacts", {}).get("review_report", {})
        bench = st.get("exec_results", {}).get("benchmark", {})
        files = sorted(set(st.get("generated_files", [])))
        return {
            "id": self.id, "brief": self.brief, "source": self.source, "status": self.status,
            "dry_run": self.dry_run, "auto_approve": self.auto_approve,
            "phase": st.get("phase"), "phase_label": PHASE_LABELS.get(st.get("phase"), st.get("phase")),
            "current": self.current, "interrupt": self.interrupt, "error": self.error,
            "created_at": self.created_at, "updated_at": self.updated_at, "finished_at": self.finished_at,
            "workspace": st.get("workspace"), "project_slug": st.get("project_slug"),
            "generated_files": files, "file_count": len(files),
            "prd": st.get("prd", {}), "artifacts": st.get("artifacts", {}),
            "decisions_log": st.get("decisions_log", []), "escalations": st.get("escalations", []),
            "exec_results": st.get("exec_results", {}), "signed_off": st.get("signed_off", []),
            "review_verdict": rr.get("verdict"), "benchmark_p95": bench.get("p95_ms"),
            "agents": self.agents, "events": self.events[-300:],
        }

    def summary(self) -> dict:
        st = self.state or {}
        return {"id": self.id, "brief": self.brief, "status": self.status, "phase": st.get("phase"),
                "current": self.current, "file_count": len(set(st.get("generated_files", []))),
                "created_at": self.created_at, "updated_at": self.updated_at, "dry_run": self.dry_run,
                "review_verdict": st.get("artifacts", {}).get("review_report", {}).get("verdict")}


class RunRegistry:
    def __init__(self, persist_dir: Optional[str] = None) -> None:
        self._runs: dict[str, RunSession] = {}
        self._lock = threading.Lock()
        self.persist_dir = Path(persist_dir) if persist_dir else None
        self.on_finish: Optional[Callable[[dict], None]] = None

    def _finished(self, snap: dict) -> None:
        if self.persist_dir:
            self.persist_dir.mkdir(parents=True, exist_ok=True)
            tmp = self.persist_dir / f"{snap['id']}.json.tmp"
            tmp.write_text(json.dumps(snap, default=str))
            os.replace(tmp, self.persist_dir / f"{snap['id']}.json")
        if self.on_finish:
            self.on_finish(snap)

    def create(self, brief: str, *, auto_approve: bool = False, source: str = "ui") -> RunSession:
        run = RunSession(brief, auto_approve=auto_approve, source=source, on_finish=self._finished)
        with self._lock:
            self._runs[run.id] = run
        run.start()
        return run

    def get(self, run_id: str) -> Optional[RunSession]:
        return self._runs.get(run_id)

    def snapshot(self, run_id: str) -> Optional[dict]:
        run = self._runs.get(run_id)
        if run:
            return run.snapshot()
        if self.persist_dir and (self.persist_dir / f"{run_id}.json").exists():
            return json.loads((self.persist_dir / f"{run_id}.json").read_text())
        return None

    def list(self) -> list[dict]:
        out = {r.id: r.summary() for r in self._runs.values()}
        if self.persist_dir and self.persist_dir.exists():
            for f in self.persist_dir.glob("*.json"):
                if f.stem not in out:
                    try:
                        s = json.loads(f.read_text())
                    except Exception:
                        continue
                    out[f.stem] = {k: s.get(k) for k in ("id", "brief", "status", "phase", "current", "file_count",
                                                         "created_at", "updated_at", "dry_run", "review_verdict")}
        return sorted(out.values(), key=lambda x: x.get("created_at") or 0, reverse=True)

    def delete(self, run_id: str) -> bool:
        with self._lock:
            gone = self._runs.pop(run_id, None) is not None
        if self.persist_dir and (self.persist_dir / f"{run_id}.json").exists():
            (self.persist_dir / f"{run_id}.json").unlink()
            gone = True
        return gone


REGISTRY = RunRegistry(os.getenv("CVAE_RUNS_DIR") or None)
