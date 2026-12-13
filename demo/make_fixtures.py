#!/usr/bin/env python3
"""Build demo/fixtures.json for the GitHub Pages demo.

Real parts (taken from a running Drishti bridge):  the crew roster, engines and Drishti's own skills.
Synthetic parts (written below):  devices, usage, directives, reports and the two scripted runs.
Nothing here comes from a real project, device, dataset or model run.

    python drishti.py serve &            # any config works; the roster comes from config.yaml
    python demo/make_fixtures.py http://127.0.0.1:8765
"""
import json
import sys
import urllib.request
from pathlib import Path

BASE = (sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8765").rstrip("/")
OUT = Path(__file__).with_name("fixtures.json")


def get(path):
    with urllib.request.urlopen(BASE + path, timeout=20) as r:
        return json.load(r)


hub, state, skills = get("/api/hub"), get("/api/state"), get("/api/hub/skills")
roster = hub["roster"]
engines = {k: {"label": v["label"], "installed": True} for k, v in hub["engines"].items()}
own_skills = [s for s in skills if s["source"] == "drishti"]

# ───────────────────────────── synthetic state ─────────────────────────────
STATE = {
    "name": "DRISHTI", "tagline": "CV production command center", "version": "1.0.0-demo",
    "timezone": "UTC", "active_agent": "claude",
    "agents": {k: {"label": v["label"], "installed": True} for k, v in hub["engines"].items()},
    "gpu": [{"index": 0, "name": "Demo GPU", "util": 31.0, "mem_used": 3380.0,
             "mem_total": 8192.0, "temp": 61.0}],
    "npu": {"online": True, "runtime": "demo-runtime 1.0+demo", "cores": [{"temp": 44, "mhz": 800}, {"temp": 46, "mhz": 800}, {"temp": 43, "mhz": 800}]},
    "disk": {"path": "~/demo-repos", "used_gb": 412.6, "total_gb": 953.9, "pct": 43.3},
    "ollama": {"online": True, "loaded": ["gemma3:4b"], "missing": []},
    "usage": {"hours": 10.7, "budget_hours": 25.0, "pct": 42.8, "by_agent": {"codex": 6.4, "claude": 3.1, "antigravity": 1.2}, "jobs": 14, "since": "2026-12-07T00:00:00+00:00"},
    "directives": [
        {"line": 4, "done": False, "text": "Re-run `/fleet-health` after the demo-bench-1 disk is cleared"},
        {"line": 5, "done": False, "text": "Export the demo engine for the gate pipeline"},
        {"line": 6, "done": True, "text": "Onboard the demo repo with `/repo-onboard`"},
    ],
    "skills": [], "quick_skills": state.get("quick_skills", []),
    "schedule": [
        {"name": "Morning model radar", "skill": "cv-model-radar", "cron": "30 6 * * 0-4", "agent": "claude", "next": "@next-0630"},
        {"name": "Weekly review", "skill": "weekly-review", "cron": "0 18 * * 4", "agent": "claude", "next": "@next-thu-1800"},
    ],
    "jobs": [],
    "outputs": [
        {"title": "Model radar, week 49", "summary": "Three detector releases worth a look; one fits the 8 GB GPU budget.", "path": "outputs/model-radar-w49.md"},
        {"title": "Fleet health, Monday", "summary": "demo-bench-1 disk at 92%; everything else green.", "path": "outputs/fleet-health-mon.md"},
    ],
    "fleet": [
        {"name": "demo-dev-station", "kind": "deepx-local", "role": "dev", "online": True, "l4t": "Demo OS · demo runtime", "load": "0.8 0.6 0.5", "mem": "11/32 GB", "temp": 52.0, "disk_pct": 40},
        {"name": "demo-bench-1", "kind": "deepx-ssh", "role": "bench-only", "online": True, "l4t": "Demo OS · demo runtime", "load": "0.2 0.2 0.1", "mem": "6/16 GB", "temp": 48.0, "disk_pct": 92},
        {"name": "demo-edge-board", "kind": "sima", "role": "dev", "online": True, "l4t": "Demo OS · demo SDK", "load": "0.1 0.1 0.1", "mem": "2/16 GB", "temp": 45.0, "disk_pct": 35},
    ],
    "voice": {"enabled": False, "stt": False, "tts": False, "speak_replies": False, "loaded": False},
    "terminals": [], "vault": "~/demo-vault",
}

REPORTS = {
    "outputs/model-radar-w49.md": "# Model radar, week 49\n\n_Demo report with synthetic content._\n\n| Release | Task | Fits 8 GB | Notes |\n|---|---|---|---|\n| Detector A (small) | detection | yes | Plain convolutions, exports cleanly to ONNX |\n| Detector B (medium) | detection | tight | Needs smaller batch for training |\n| Tracker C | tracking | yes | Re-ID head adds latency on the NPU |\n\n## Recommendation\n\nTry **Detector A (small)** first: it avoids custom ops, so the DeepX and SiMa compile paths stay simple.\n",
    "outputs/fleet-health-mon.md": "# Fleet health, Monday\n\n_Demo report with synthetic content._\n\n- `demo-dev-station`: online, NPU cores 43 to 46 °C\n- `demo-edge-board`: online, disk 35%\n- `demo-bench-1`: online, **disk 92%**, read-only for agents\n\n## Action\n\nClear old benchmark folders on `demo-bench-1` before any new benchmark runs there.\n",
}

QUICK = {
    "gpu": "**GPU 0** · Demo GPU · 31% · 3.3 / 8 GB · 61 °C. The local model `gemma3:4b` is loaded; it unloads on its own while a GPU or NPU task runs so training gets the whole card.",
    "priorities": "Open directives:\n\n- Re-run `/fleet-health` after the demo-bench-1 disk is cleared\n- Export the demo engine for the gate pipeline\n\ndemo-bench-1 is at 92% disk, so I would clear it first.",
    "both": "Both targets take an INT8-quantised ONNX export of a convolutional detector. Here DeepX compiles through `dxcom` to a `.dxnn` file and SiMa through its SDK container, so the safest shared choice is a standard YOLO-family detector without custom ops. Ask the CV architect for a model-by-model check before committing to one.",
    "fallback": "This is a recorded demo with synthetic data, so I can only answer the example prompts. Try one of the chips under the welcome text, or `gpu status`.",
}

# ───────────────────────────── scripted runs ─────────────────────────────
def T(id, role, engine, title, deps=(), needs=(), skills=()):
    return {"id": id, "role": role, "engine": engine, "title": title, "status": "pending",
            "depends_on": list(deps), "needs": list(needs), "skills": list(skills)}


def start(tid, role, title):
    return {"from": role, "kind": "event", "text": f"Starting: {tid} · {title}"}


def res(role, title, status, text):
    return {"from": role, "kind": "result", "text": text, "data": {"title": title, "status": status}}


PPE_TASKS = [
    T("T1", "cv_architect", "antigravity", "Compare detector families and export paths for DeepX and SiMa", skills=["research-approach", "cv-model-radar"]),
    T("T2", "data_engineer", "codex", "Audit the PPE dataset and write leakage-safe splits", skills=["dataset-audit", "tdd"]),
    T("T3", "code_generation", "codex", "Train baseline and candidate on the same split", deps=["T1", "T2"], needs=["T1", "T2"], skills=["build-cv-project", "train-run-review"]),
    T("T4", "optimizer", "codex", "Compile for the DeepX DX-M1 and benchmark", deps=["T3"], needs=["T3"], skills=["dx-npu-export"]),
    T("T5", "optimizer", "codex", "Compile for the SiMa Modalix and check parity", deps=["T4"], needs=["T3"], skills=["sima-model-quantize-compile"]),
    T("T6", "reviewer", "claude", "Review the training code and the parity results", deps=["T4", "T5"], needs=["T3", "T4", "T5"], skills=["python-architecture-review"]),
    T("T7", "doc_gen", "claude", "Write the build log post and deployment notes", deps=["T6"], needs=["T6"], skills=["build-log-post", "describe-design"]),
]

PPE = [
    {"delay": 600, "pm_busy": True, "status": "planning"},
    {"delay": 1700, "pm_busy": False, "msg": [{"from": "pm", "kind": "text", "text": "I scored this request **high**: two NPU targets, a retrain and a comparison against the current model. Two quick questions, then I'll plan.\n\n_Demo note: every name and number in this run is synthetic._"}]},
    {"delay": 900, "msg": [{"from": "pm", "kind": "questions", "text": "", "data": {"items": [
        {"id": "metric", "text": "Which metric must the new model beat?", "options": ["mAP50-95 on the held-out split", "mAP50", "Recall at fixed precision"], "rec": "mAP50-95 on the held-out split"},
        {"id": "fps", "text": "Target throughput on each NPU?", "options": ["25 FPS per stream or better", "15 FPS per stream or better", "Best effort"], "rec": "25 FPS per stream or better"}]}}],
     "pending": {"kind": "questions", "text": "2 questions"}},
    {"gate": "answer", "auto_ms": 20000},
    {"pending": None, "pm_busy": True},
    {"delay": 1800, "pm_busy": False, "msg": [{"from": "pm", "kind": "text", "text": "Plan: **seven tasks**, one role each.\n\n| Task | Role | Engine |\n|---|---|---|\n| T1 | CV architect | Antigravity |\n| T2 | Data engineer | Codex |\n| T3 | Code generation | Codex |\n| T4, T5 | Optimizer | Codex |\n| T6 | Reviewer | Claude Code |\n| T7 | Doc generator | Claude Code |\n\nT1 and T2 are independent, so they run in parallel. Training (T3) needs your OK because it reserves the GPU."}],
     "tasks": PPE_TASKS, "status": "working", "hours": 0.1},
    {"delay": 900, "task": [{"id": "T1", "status": "running", "last": "Reading the model radar and the DeepX and SiMa operator notes"}, {"id": "T2", "status": "running", "last": "Counting images per class and per camera"}],
     "msg": [start("T1", "cv_architect", PPE_TASKS[0]["title"]), start("T2", "data_engineer", PPE_TASKS[1]["title"])]},
    {"delay": 3200, "task": [{"id": "T1", "last": "Shortlisted two families; checking unsupported operators"}, {"id": "T2", "last": "Found 2 cameras that appear in both train and validation"}]},
    {"delay": 3000, "task": [{"id": "T1", "status": "done", "summary": "Detector A (small) selected"}], "hours": 0.3,
     "msg": [res("cv_architect", "Architecture options", "DONE", "**Recommendation:** Detector A (small), INT8 ONNX export.\n\n- Plain convolutions, no custom operators, so both compile paths stay simple.\n- Fits the 8 GB GPU at batch 16.\n- Detector B (medium) is more accurate on paper but would need a smaller batch and a trade-off on FPS.\n\n_Escalation:_ none, the metric and FPS target are as agreed.")]},
    {"delay": 2200, "task": [{"id": "T2", "status": "done", "summary": "Camera-level splits written"}], "hours": 0.5,
     "msg": [res("data_engineer", "Data plan", "DONE_WITH_CONCERNS", "Wrote `data.yaml` with **camera-level** splits, so no camera appears in both train and validation.\n\n**Concerns**\n\n- The `vest` class has about a third of the examples of `helmet`.\n- Two cameras shared a site and were previously split across train and validation; both now sit in train.\n\n| Split | Images |\n|---|---|\n| train | 6,420 |\n| val | 1,210 |\n| test (held out) | 1,840 |")]},
    {"delay": 1200, "task": [{"id": "T3", "status": "needs_ok"}], "pending": {"kind": "confirm", "text": "GPU training"},
     "msg": [{"from": "pm", "kind": "confirm", "text": "", "data": {"text": "**T3 needs your OK.**\n\nTraining the baseline and the candidate takes about **2.5 hours** and reserves the GPU. The local model will be unloaded until it finishes. Nothing is pushed to git.", "options": ["go", "not now"]}}]},
    {"gate": "ok", "auto_ms": 20000},
    {"pending": None, "gpu_build": True, "delay": 400, "task": [{"id": "T3", "status": "running", "last": "Baseline: epoch 12/100"}],
     "msg": [start("T3", "code_generation", PPE_TASKS[2]["title"])]},
    {"delay": 2500, "task": [{"id": "T3", "last": "Baseline: epoch 100/100 · candidate: epoch 27/100"}]},
    {"delay": 2500, "task": [{"id": "T3", "last": "Candidate: epoch 100/100 · evaluating on the held-out test split"}]},
    {"delay": 2200, "task": [{"id": "T3", "status": "done", "summary": "Candidate beats the baseline"}], "gpu_build": False, "hours": 1.4,
     "msg": [res("code_generation", "Training results", "DONE", "Both models trained on the same camera-level split and scored on the **held-out test split** (1,840 images).\n\n| Model | mAP50-95 | mAP50 |\n|---|---|---|\n| Baseline (current) | 0.612 | 0.871 |\n| **Candidate** | **0.648** | **0.889** |\n\nThe candidate improves mAP50-95 by 3.6 points. `vest` recall is still the weakest class at 0.81.\n\n_Synthetic numbers for the demo._")]},
    {"delay": 800, "task": [{"id": "T4", "status": "running", "last": "dxcom: calibrating on 200 images"}],
     "msg": [start("T4", "optimizer", PPE_TASKS[3]["title"])]},
    {"delay": 2800, "task": [{"id": "T4", "last": "run_model: 4 streams, warming up"}]},
    {"delay": 2400, "task": [{"id": "T4", "status": "done", "summary": "31 FPS per stream on 4 streams"}], "hours": 1.8,
     "msg": [res("optimizer", "DeepX DX-M1 benchmark", "DONE", "Compiled to `.dxnn` and benchmarked on the DX-M1.\n\n| Metric | Value |\n|---|---|\n| Throughput | 31 FPS per stream, 4 streams |\n| p95 latency | 38 ms |\n| INT8 accuracy change | −0.9 points mAP50-95 |\n\nMeets the 25 FPS target. _Synthetic numbers._")]},
    {"delay": 700, "task": [{"id": "T5", "status": "running", "last": "Quantising and compiling in the SDK container"}],
     "msg": [start("T5", "optimizer", PPE_TASKS[4]["title"])]},
    {"delay": 3000, "task": [{"id": "T5", "last": "Comparing board outputs with the ONNX reference"}]},
    {"delay": 2400, "task": [{"id": "T5", "status": "done", "summary": "Parity within tolerance, 27 FPS"}], "hours": 2.2,
     "msg": [res("optimizer", "SiMa Modalix parity", "DONE_WITH_CONCERNS", "Compiled and checked against the ONNX reference on 200 images.\n\n| Metric | Value |\n|---|---|\n| Throughput | 27 FPS per stream |\n| Box agreement with ONNX | 99.1% |\n\n**Concern:** two images differ on small `glove` boxes after quantisation. Worth a closer look before shipping. _Synthetic numbers._")]},
    {"delay": 700, "task": [{"id": "T6", "status": "running", "last": "Reading train.py and the parity script"}],
     "msg": [start("T6", "reviewer", PPE_TASKS[5]["title"])]},
    {"delay": 3200, "task": [{"id": "T6", "status": "done", "summary": "Approved with two notes"}], "hours": 2.4,
     "msg": [res("reviewer", "Review", "DONE", "**Approved with two notes.**\n\n1. The test split is read once, after training; good.\n2. Pin the calibration image list in `params.yaml` so the INT8 result is reproducible.\n\nNo blocking findings.")]},
    {"delay": 700, "task": [{"id": "T7", "status": "running", "last": "Drafting the build log post"}],
     "msg": [start("T7", "doc_gen", PPE_TASKS[6]["title"])]},
    {"delay": 2800, "task": [{"id": "T7", "status": "done", "summary": "Build log and deployment notes written"}], "hours": 2.6,
     "msg": [res("doc_gen", "Build log and deployment notes", "DONE", "Wrote the build log post and the deployment notes to the vault under `wiki/projects/ppe-demo/`.")]},
    {"delay": 1200, "status": "done", "msg": [{"from": "pm", "kind": "text", "text": "## Closeout\n\n**Done**\n\n- Candidate beats the baseline by 3.6 points mAP50-95 on the held-out split.\n- Compiled and benchmarked on both NPUs; the DX-M1 clears the 25 FPS target, the Modalix reaches 27 FPS.\n\n**Verified:** training metrics, DeepX benchmark, SiMa parity on 200 images.\n\n**Not verified:** behaviour on live streams, and the two small `glove` boxes that differ after quantisation.\n\n**Artifacts:** training branch, `.dxnn` and SiMa builds, build log post.\n\n**Best next step:** collect more `vest` examples, then rerun T3.\n\n_Everything above is a scripted replay with synthetic numbers._"}]},
]

TRIAGE_TASKS = [
    T("T1", "sre", "claude", "Triage the dropped frames in the gate pipeline", skills=["incident-triage", "pipeline-profile"]),
]
TRIAGE = [
    {"delay": 600, "pm_busy": True, "status": "planning"},
    {"delay": 1500, "pm_busy": False, "msg": [{"from": "pm", "kind": "text", "text": "Low clarification score: one symptom, one pipeline. I'll hand it to the SRE with the triage and profiling skills. It is read-only, so it needs no approval.\n\n_Demo note: all data in this run is synthetic._"}],
     "tasks": TRIAGE_TASKS, "status": "working", "hours": 0.1},
    {"delay": 900, "task": [{"id": "T1", "status": "running", "last": "Reading the last 24 h of gate pipeline logs"}], "msg": [start("T1", "sre", TRIAGE_TASKS[0]["title"])]},
    {"delay": 3000, "task": [{"id": "T1", "last": "Frame drops cluster at 08:00 and 16:00, when all streams reconnect"}]},
    {"delay": 3000, "task": [{"id": "T1", "last": "Profiling decode: CPU decode at 94% when four streams start together"}]},
    {"delay": 2800, "task": [{"id": "T1", "status": "done", "summary": "CPU decode saturates on reconnect"}], "hours": 0.4,
     "msg": [res("sre", "Incident triage", "DONE", "**Likely cause:** CPU video decode saturates when all four streams reconnect at once (shift change), and the frame queue (size 2) overflows.\n\n**Evidence**\n\n- Drops only at 08:00 and 16:00, never mid-shift.\n- Decode thread at 94% CPU for about 40 s after each reconnect.\n- GPU hardware decode is disabled in `params.yaml`.\n\n**Suggested fix:** enable hardware decode, stagger the reconnects by a few seconds and raise the queue to 8.\n\n**Confidence:** medium. This is read-only analysis; nothing was changed. _Synthetic data._")]},
    {"delay": 1000, "status": "done", "msg": [{"from": "pm", "kind": "text", "text": "The SRE traced the drops to CPU decode saturating on reconnect. Enabling hardware decode is the single best next step; I can queue that as a build task for the Code generation role when you are ready.\n\n_Scripted replay with synthetic data._"}]},
]

out = {"roster": roster, "engines": engines, "skills": own_skills, "state": STATE, "reports": REPORTS, "quick": QUICK,
       "scenarios": {"ppe": {"title": "Retrain the PPE detector and benchmark on DeepX and SiMa", "project": "ppe-demo", "steps": PPE},
                     "triage": {"title": "Why is the gate pipeline dropping frames?", "project": None, "steps": TRIAGE}}}
OUT.write_text(json.dumps(out, indent=1, ensure_ascii=False) + "\n")
print(f"wrote {OUT} · roster {len(roster)} · skills {len(own_skills)} · ppe steps {len(PPE)} · triage steps {len(TRIAGE)}")
