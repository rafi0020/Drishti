"""End-to-end tests with fake agent CLIs and Ollama deliberately offline (exercises the fallback router)."""
import asyncio
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
FAKE = ROOT / "tests" / "fake_agents"


@pytest.fixture(scope="session")
def env(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("drishti")
    cfg = yaml.safe_load((ROOT / "config.yaml").read_text())
    cfg["paths"] = {"vault": str(tmp / "vault"), "repos": str(tmp / "repos"), "skills": str(ROOT / "skills"),
                    "models": str(tmp / "models"), "state": str(tmp / "state")}
    cfg["router"]["ollama_url"] = "http://127.0.0.1:9"          # nothing listens → fallback path
    cfg["router"]["timeout_s"] = 1
    cfg["fleet"] = []
    cfg["voice"]["enabled"] = False
    for name, fake in [("claude", "fake_claude"), ("antigravity", "fake_text"), ("codex", "fake_text")]:
        cfg["agents"][name]["bin"] = str(FAKE / fake)
        cfg["agents"][name]["cmd"][0] = str(FAKE / fake)
        cfg["agents"][name]["oneshot"] = [str(FAKE / "fake_hub"), "-p", "{prompt}"]
    cfg["crew"]["dry_run"] = True
    cfg["crew"]["workspace"] = str(tmp / "repos" / "cv-crew")
    cfg["hub"]["pm"]["engine"] = "claude"
    (tmp / "repos").mkdir()
    shutil.copytree(ROOT / "vault_template", tmp / "vault")
    p = tmp / "config.yaml"
    p.write_text(yaml.safe_dump(cfg))
    os.environ["DRISHTI_CONFIG"] = str(p)
    sys.path.insert(0, str(ROOT))
    import drishti
    return drishti, tmp


def run(coro):
    return asyncio.run(coro)


def test_skills_loaded(env):
    d, _ = env
    assert {"cv-model-radar", "dataset-audit", "trt-export", "jetson-deploy", "fleet-health",
            "weekly-review"} <= set(d.SKILLS)
    assert {"hallmark", "grilling", "research-approach", "build-cv-project"} <= set(d.SKILLS)
    for s in d.SKILLS.values():
        assert s.description, s.name
        if s.name != "grill-me":                     # upstream pointer skill: "Call the Skill tool with grilling"
            assert len(s.body) > 200, s.name


def test_router(env):
    d, _ = env
    assert run(d.route("/gpu")).tier == 1
    assert run(d.route("what are my priorities")).tier == 1
    assert run(d.route("fleet status")).tier == 1
    r = run(d.route("/dataset-audit ~/datasets/ppe"))
    assert (r.tier, r.skill, r.args) == (3, "dataset-audit", "~/datasets/ppe")
    r = run(d.route("@codex /train-run-review runs/detect"))
    assert (r.tier, r.agent, r.skill) == (3, "codex", "train-run-review")
    r = run(d.route("@antigravity implement a re-id gallery"))
    assert (r.tier, r.agent) == (3, "antigravity")
    assert run(d.route("implement NVDEC decode in the gate pipeline")).tier == 3   # hint fallback
    assert run(d.route("what is the difference between mAP50 and mAP50-95")).tier == 2
    assert run(d.route("!quick thing")).tier == 3


def test_tier1_and_directives(env):
    d, _ = env
    d.VAULT.ensure()
    assert "repo-onboard" in d.t1_priorities(None)
    d.VAULT.add_directive("Export Orin engine")
    items = d.VAULT.directives()
    assert items[-1]["text"] == "Export Orin engine" and not items[-1]["done"]
    d.VAULT.toggle_directive(items[-1]["line"])
    assert d.VAULT.directives()[-1]["done"]


def test_vault_search(env):
    d, _ = env
    hits = d.VAULT.search("PaddleOCR PP-OCRv5 stack")
    assert hits and hits[0]["path"] == "wiki/stack.md"


def _wait(c, jid, timeout=20):
    t0 = time.time()
    while time.time() - t0 < timeout:
        j = c.get(f"/api/jobs/{jid}").json()
        if j["status"] not in ("queued", "running"):
            return j
        time.sleep(0.2)
    raise AssertionError("job did not finish")


def test_api_end_to_end(env):
    d, tmp = env
    from fastapi.testclient import TestClient
    with TestClient(d.build_app()) as c:
        s = c.get("/api/state").json()
        assert s["active_agent"] == "claude" and len(s["skills"]) >= 13
        assert all(a["installed"] for a in s["agents"].values())
        assert {e["skill"] for e in s["schedule"]} == {"cv-model-radar", "weekly-review"}   # fleet-health is off while Jetson is parked

        r = c.post("/api/ask", json={"text": "what are my priorities"}).json()
        assert r["tier"] == 1 and "Open directives" in r["answer"]

        # Tier 3 skill on claude (stream-json path, agent writes its own report)
        r = c.post("/api/ask", json={"text": "/dataset-audit ~/datasets/ppe"}).json()
        assert r["tier"] == 3 and r["skill"] == "dataset-audit"
        j = _wait(c, r["job_id"])
        assert j["status"] == "done", j["log"]
        assert j["cost"] == pytest.approx(0.42)
        assert j["summary"].startswith("Dataset is ready")
        kinds = {e["kind"] for e in j["log"]}
        assert {"tool", "text", "status", "end"} <= kinds
        rep = (tmp / "vault" / j["report"]).read_text()
        assert rep.startswith("---\ntype: report") and '<skill name="dataset-audit">' in rep

        # SSE replays the finished job and terminates
        body = c.get(f"/api/jobs/{r['job_id']}/stream").text
        assert '"kind": "end"' in body

        # Tier 3 on a text agent that does NOT write the report → Drishti writes it
        r = c.post("/api/ask", json={"text": "@codex add a pytest for the OCR voter"}).json()
        j = _wait(c, r["job_id"])
        assert j["status"] == "done" and j["agent"] == "codex"
        rep = (tmp / "vault" / j["report"]).read_text()
        assert "3 tests pass" in rep and "agent did not write the file" in rep

        # cancel a slow job
        r = c.post("/api/skills/cv-model-radar/run", json={"args": "SLOW"}).json()
        time.sleep(1.0)
        assert c.post(f"/api/jobs/{r['job_id']}/cancel").json()["cancelled"]
        assert _wait(c, r["job_id"])["status"] == "cancelled"

        # agent switch, usage, conversation log, capture, report endpoint guard
        assert c.post("/api/agent/antigravity").json()["active_agent"] == "antigravity"
        assert c.get("/api/state").json()["usage"]["jobs"] >= 3
        logs = list((tmp / "vault/raw/conversations").glob("*.md"))
        assert logs and "/dataset-audit" in logs[0].read_text()
        assert c.post("/api/capture", json={"text": "fan noisy on orin 2"}).json()["path"].startswith("raw/inbox/")
        assert c.get("/api/report", params={"path": "../../etc/passwd"}).status_code == 400
        assert c.get("/").status_code == 200


def test_auth_token(env):
    d, _ = env
    from fastapi.testclient import TestClient
    d.CFG.system["auth_token"] = "s3cret"
    try:
        with TestClient(d.build_app()) as c:
            assert c.get("/api/state").status_code == 401
            assert c.get("/api/state", headers={"x-drishti-token": "s3cret"}).status_code == 200
            assert c.get("/").status_code == 200
    finally:
        d.CFG.system["auth_token"] = ""


def _wait_for(fn, ok, timeout=60):
    t0 = time.time()
    while time.time() - t0 < timeout:
        v = fn()
        if ok(v):
            return v
        time.sleep(0.2)
    raise AssertionError(f"timed out; last={v}")








# ── pipeline, devices, secrets ──────────────────────────────────────────────
def test_redact_and_secrets_scan(env):
    d, tmp = env
    assert d.redact("cam rtsp://admin:hik@1212@192.168.0.2:554/x ok") == "cam rtsp://<redacted>@192.168.0.2:554/x ok"
    assert d.redact("rtsp://192.168.0.2/x") == "rtsp://192.168.0.2/x"            # no credentials: untouched
    assert d.CRED_RX.search("password: abc12345xyz") and not d.CRED_RX.search("password: required")
    assert d.secrets_scan() == []                                                 # the vault template is clean
    bad = tmp / "vault" / "wiki" / "leak.md"
    bad.write_text("camera: rtsp://admin:hunter22@10.0.0.5/ch1\n")
    assert d.secrets_scan() == ["wiki/leak.md:1"]
    bad.unlink()


def test_effort_args_and_probe_sections(env):
    d, _ = env
    assert d.effort_args("claude", "high") == ["--effort", "high"]
    assert d.effort_args("antigravity", "max") == ["--effort", "max"]
    assert d.effort_args("codex", "medium") == ["-c", 'model_reasoning_effort="medium"']
    assert d.effort_args("codex", None) == []
    s = d._sections("DXRT v3.4.2\n#LOAD\n1.0 2.0 3.0\n#MEM\n10/20 MB\n#DISK\n97%\n")
    assert s["head"].startswith("DXRT") and s["LOAD"] == "1.0 2.0 3.0" and s["DISK"] == "97%"






def test_hardware_broker_allowlist(env):
    d, tmp = env
    lab = d.HUB._p(d.HUB.cfg["engines"]["deepx"])
    ok = lambda argv, cwd=lab: d.EXECS.allowed(argv, cwd)           # noqa: E731
    assert ok(["./run.sh", "--doctor"]) is None
    assert ok(["./run.sh", "--train", "--data", "x.yaml", "--project", "p", "--yes"]) is None
    assert "must be one of" in ok(["./run.sh", "--rm-everything"])
    assert "only allowed for the cv-lab" in ok(["./run.sh", "--doctor"], Path.home())
    assert ok(["dxrt-cli", "-s"], Path.home()) is None
    assert ok(["dxrt-cli", "-m", "5"], Path.home()) is None
    for bad in (["dxrt-cli", "-r"], ["dxrt-cli", "--reset"], ["dxrt-cli", "-u", "fw.bin"], ["dxrt-cli"]):
        assert "no reset, no firmware" in ok(bad, Path.home()), bad
    assert ok(["modalix", "status"], Path.home()) is None and "interactive shell" in ok(["modalix", "shell"], Path.home())
    assert ok(["run_model", "-m", "a.dxnn"], Path.home()) is None and ok(["nvidia-smi"], Path.home()) is None
    for bad in (["rm", "-rf", "x"], ["python3", "x.py"], ["ollama", "run", "x"], ["git", "push"]):
        assert "not on the hardware allowlist" in ok(bad, Path.home()), bad
    assert "inside your home" in ok(["nvidia-smi"], Path("/tmp"))




def test_oneshot_accepts_answer_from_a_cli_that_hangs_after_printing(env):
    d, _ = env
    import time as _t
    old = dict(d.CFG.agents["codex"])
    d.CFG.agents["codex"].update(oneshot=[str(FAKE / "fake_hang"), "-p", "{prompt}"], quiet_s=1)
    try:
        t0 = _t.time()
        assert run(d.agent_oneshot("codex", "hi", timeout=60)) == "the answer"
        assert _t.time() - t0 < 20                       # not the 120 s the fake CLI sleeps
    finally:
        d.CFG.agents["codex"].clear()
        d.CFG.agents["codex"].update(old)


# ── the hub ──────────────────────────────────────────────────────────────────
def _hub_wait(c, rid, pred, timeout=40):
    end = time.time() + timeout
    while time.time() < end:
        r = c.get(f"/api/hub/runs/{rid}").json()
        if pred(r):
            return r
        time.sleep(0.4)
    raise AssertionError(f"timed out; last state: {r['status']} {[(t['id'], t['status']) for t in r['tasks']]} pending={r.get('pending')}")


def test_hub_roster_skills_and_quick_answer(env):
    d, tmp = env
    from fastapi.testclient import TestClient
    roster = d.HUB.roster()
    assert {r["key"] for r in roster} == {"product_manager", "cv_architect", "data_engineer", "dataset_curator", "mlops_engineer",
                                          "code_generation", "optimizer", "reviewer", "test_gen", "doc_gen", "sre"}
    assert {r["engine"] for r in roster} == {"claude", "antigravity", "codex"}
    assert next(r for r in roster if r["key"] == "optimizer")["mode"] == "build"
    assert any(s["name"] == "research-approach" for s in d.HUB.skills_index())
    assert d.HUB.pick_skills("compile a model for the npu")[0]["source"].split(":")[0] in ("drishti", "claude", "codex", "plugin")
    with TestClient(d.build_app()) as c:
        r = c.post("/api/hub/send", json={"text": "gpu status"}).json()
        assert r["inline"] and r["run_id"] == "home"
        home = c.get("/api/hub/runs/home").json()
        assert [m["from"] for m in home["messages"][-2:]] == ["user", "pm"]
        assert len(home["agents"]) == 11


def test_hub_run_plans_delegates_and_closes_out(env):
    d, tmp = env
    from fastapi.testclient import TestClient
    with TestClient(d.build_app()) as c:
        rid = c.post("/api/hub/send", json={"text": "Train a better PPE detector"}).json()["run_id"]
        assert rid != "home"
        run = _hub_wait(c, rid, lambda r: r["status"] == "done")
        t1 = run["tasks"][0]
        assert (t1["role"], t1["engine"], t1["status"]) == ("cv_architect", "antigravity", "done")
        assert t1["skills"] == ["research-approach"]                       # unknown skill dropped, allowed one kept
        kinds = [(m["from"], m["kind"]) for m in run["messages"]]
        assert ("pm", "text") in kinds and ("cv_architect", "result") in kinds and ("cv_architect", "event") in kinds
        assert "All done" in [m for m in run["messages"] if m["from"] == "pm"][-1]["text"]
        arch = next(a for a in run["agents"] if a["key"] == "cv_architect")
        assert arch["state"] == "done" and arch["task"]["skills"] == ["research-approach"]
        assert list((tmp / "vault/wiki/projects/hub/runs" / rid).glob("t1-*.md"))   # deliverable saved in the vault


def test_hub_questions_then_heavy_work_needs_a_yes(env):
    d, tmp = env
    from fastapi.testclient import TestClient
    with TestClient(d.build_app()) as c:
        rid = c.post("/api/hub/send", json={"text": "FLAG_QUESTIONS FLAG_HEAVY train the detector"}).json()["run_id"]
        run = _hub_wait(c, rid, lambda r: r["pending"] and r["pending"]["kind"] == "questions")
        assert run["pending"]["items"][0]["rec"] == "DeepX" and run["status"] == "waiting"
        # a free-text answer clears the question; the PM plans: research + a GPU task
        c.post("/api/hub/send", json={"run_id": rid, "text": "1. Which target first? \u2192 DeepX"})
        run = _hub_wait(c, rid, lambda r: r["pending"] and r["pending"]["kind"] == "confirm")
        t2 = next(t for t in run["tasks"] if t["id"] == "t2")
        assert t2["status"] == "needs_ok" and "gpu" in t2["needs"] and run["project"] == "kgf-ppe"
        _hub_wait(c, rid, lambda r: next(t for t in r["tasks"] if t["id"] == "t1")["status"] == "done")
        assert next(t for t in c.get(f"/api/hub/runs/{rid}").json()["tasks"] if t["id"] == "t2")["status"] == "needs_ok"   # still waiting for you
        c.post("/api/hub/send", json={"run_id": rid, "text": "go"})
        run = _hub_wait(c, rid, lambda r: next(t for t in r["tasks"] if t["id"] == "t2")["status"] in ("done", "failed"))
        t2 = next(t for t in run["tasks"] if t["id"] == "t2")
        assert t2["status"] == "done" and t2["approved"] and t2["engine"] == "codex"
        assert d.DBI.get("gpu_build") == "0"                               # the GPU reservation is released afterwards


def test_hub_declined_confirmation_cancels_the_task(env):
    d, _ = env
    from fastapi.testclient import TestClient
    with TestClient(d.build_app()) as c:
        rid = c.post("/api/hub/send", json={"text": "FLAG_HEAVY train it"}).json()["run_id"]
        _hub_wait(c, rid, lambda r: r["pending"] and r["pending"]["kind"] == "confirm")
        c.post("/api/hub/send", json={"run_id": rid, "text": "not now"})
        run = _hub_wait(c, rid, lambda r: not r["pending"] and any(t["id"] == "t2" and t["status"] == "cancelled" for t in r["tasks"]))
        assert next(t for t in run["tasks"] if t["id"] == "t2")["status"] == "cancelled"


def test_hub_skill_install_is_github_only_and_scripts_never_run(env):
    d, _ = env
    run = d.HUB.new_run("install test")
    d.HUB._install(run, {"name": "x", "url": "https://evil.example/skill.git"})
    d.HUB._install(run, {"name": "x", "url": "file:///etc"})
    assert sum("Refused to install" in m["text"] for m in run["messages"]) == 2
    assert d.hub_mod.GITHUB_RX.match("https://github.com/owner/repo/tree/main/skills/x")
    assert not d.hub_mod.GITHUB_RX.match("https://github.com/owner/repo;rm -rf")


def test_hub_agents_talk_to_the_user_only_during_a_build(env):
    d, _ = env
    from fastapi.testclient import TestClient
    run = d.HUB.new_run("agent chat")
    run["tasks"].append({"id": "t1", "role": "optimizer", "engine": "codex", "mode": "build", "title": "x", "brief": "", "skills": [], "depends_on": [],
                         "needs": [], "status": "running", "approved": True})
    with TestClient(d.build_app()) as c:
        assert c.post("/api/hub/agent/say", json={"text": "hi"}).status_code == 403
        d.HUB.passes["tok"] = (run["id"], "t1")
        h = {"x-drishti-build": "tok"}
        d.HUB.exec_pass = "tok"
        assert c.post("/api/hub/agent/say", json={"text": "pilot passed"}, headers=h).status_code == 200
        q = c.post("/api/hub/agent/ask", json={"question": "Use YOLO11s?", "options": ["yes", "no"]}, headers=h).json()
        assert c.get(f"/api/hub/agent/answer/{q['qid']}", params={"wait": 0}, headers=h).json()["answered"] is False
        snap = c.get(f"/api/hub/runs/{run['id']}").json()
        assert snap["pending"]["kind"] == "agent_question" and snap["messages"][-1]["kind"] == "questions"
        c.post("/api/hub/send", json={"run_id": run["id"], "text": "yes"})
        assert c.get(f"/api/hub/agent/answer/{q['qid']}", params={"wait": 2}, headers=h).json() == {"answered": True, "text": "yes"}
        d.HUB.exec_pass = ""
        d.HUB.passes.pop("tok")


def test_hardware_broker_needs_a_running_build(env):
    d, _ = env
    from fastapi.testclient import TestClient
    with TestClient(d.build_app()) as c:
        d.HUB.exec_pass = ""
        assert c.post("/api/exec", json={"argv": ["nvidia-smi"]}).status_code == 403
        d.HUB.exec_pass = "secretpass"
        assert c.post("/api/exec", json={"argv": ["nvidia-smi"]}, headers={"x-drishti-build": "wrong"}).status_code == 403
        r = c.post("/api/exec", json={"argv": ["python3", "-c", "1"]}, headers={"x-drishti-build": "secretpass"})
        assert r.status_code == 403 and "allowlist" in r.json()["detail"]
        r = c.post("/api/exec", json={"argv": ["nvidia-smi", "-L"]}, headers={"x-drishti-build": "secretpass"})
        assert r.status_code == 200
        s = c.get(f"/api/exec/{r.json()['id']}", params={"wait": 20}, headers={"x-drishti-build": "secretpass"}).json()
        assert s["status"] in ("done", "failed")
        d.HUB.exec_pass = ""


def test_chat_page_is_served_without_external_libraries(env):
    d, _ = env
    from fastapi.testclient import TestClient
    with TestClient(d.build_app()) as c:
        page = c.get("/").text
        assert 'id="p-conv"' in page and "renderCrew" in page and "<script src=" not in page      # self-contained chat page, no CDN
        assert c.get("/vendor/three.min.js").status_code == 404


def test_hub_stop_interrupts_the_pm_mid_thought(env):
    d, _ = env
    import time
    from fastapi.testclient import TestClient
    with TestClient(d.build_app()) as c:
        rid = c.post("/api/hub/send", json={"text": "Train a better PPE detector FLAG_SLOW"}).json()["run_id"]
        _hub_wait(c, rid, lambda r: r["pm_busy"])
        t0 = time.time()
        snap = c.post(f"/api/hub/runs/{rid}/cancel").json()
        run = _hub_wait(c, rid, lambda r: not r["pm_busy"])
        assert time.time() - t0 < 10 and run["status"] == "waiting" and snap["status"] == "waiting"
        assert any("Stopped the PM" in m["text"] for m in run["messages"])
        # the run is still usable afterwards
        c.post("/api/hub/send", json={"text": "continue", "run_id": rid})
        _hub_wait(c, rid, lambda r: r["pm_busy"])                         # a fresh PM turn starts (the slow flag is still in the thread)
        c.post(f"/api/hub/runs/{rid}/cancel")


def test_fresh_install_config_works_without_any_hardware(tmp_path):
    """config.example.yaml (what a new machine gets) must boot with no devices, projects, NPU or GPU configured."""
    cfg = yaml.safe_load((ROOT / "config.example.yaml").read_text())
    assert cfg["devices"] == [] and cfg["hub"]["projects"] == {} and cfg["hub"]["engines"] == {} and cfg["npu"]["enabled"] is False
    cfg["paths"] = {"vault": str(tmp_path / "vault"), "repos": str(tmp_path / "repos"), "skills": str(ROOT / "skills"),
                    "models": str(tmp_path / "models"), "state": str(tmp_path / "state")}
    cfg["router"]["ollama_url"] = "http://127.0.0.1:9"
    cfg["voice"]["enabled"] = False
    (tmp_path / "repos").mkdir()
    shutil.copytree(ROOT / "vault_template", tmp_path / "vault")
    (tmp_path / "config.yaml").write_text(yaml.safe_dump(cfg))
    code = ("import drishti; from fastapi.testclient import TestClient\n"
            "with TestClient(drishti.build_app()) as c:\n"
            "    assert c.get('/api/state').status_code == 200\n"
            "    h = c.get('/api/hub').json(); assert len(h['roster']) == 11\n"
            "    assert len(c.get('/api/hub/skills').json()) >= 19\n"
            "    r = c.post('/api/hub/send', json={'text': 'what can you do'}); assert r.status_code == 200\n"
            "print('ok')")
    p = subprocess.run([sys.executable, "-c", code], cwd=ROOT, capture_output=True, text=True, timeout=90,
                       env={**os.environ, "DRISHTI_CONFIG": str(tmp_path / "config.yaml")})
    assert p.returncode == 0 and "ok" in p.stdout, p.stderr[-1500:]
