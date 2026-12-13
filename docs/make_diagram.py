#!/usr/bin/env python3
"""Generate docs/architecture.svg (animated, for the README) and docs/architecture.html (interactive) from one description."""
import html
from pathlib import Path

W, H = 1200, 800
C = {"claude": "#8e97ff", "antigravity": "#59c8e0", "codex": "#e5b36a", "ok": "#4fbf8a", "ink": "#e8ebff", "dim": "#9aa3c7", "line": "#39407a", "bg": "#0b0d1a", "panel": "#121631"}

# id: (x, y, w, h, title, subtitle, accent, where, description)
N = {
 "dash":   (40, 70, 340, 60, "Dashboard", "chat, crew cards, devices", C["claude"], "web/index.html", "One plain-HTML page with no external libraries. Chat thread with the PM, one live card per role agent, device and system panels, tabs for crew, tasks, skills and workspace. It polls the bridge every 1.4 s for the open run."),
 "cli":    (430, 70, 340, 60, "CLI", "drishti ask · skill · exec · say", C["claude"], "drishti.py", "Thin client for a running bridge: `drishti ask`, `drishti skill <name>`, `drishti exec -- <cmd>` for build agents, `drishti say` and `drishti ask-user` for agents that need to talk to you."),
 "voice":  (820, 70, 340, 60, "Voice", "faster-whisper · kokoro", C["claude"], "requirements-voice.txt", "Optional local speech: the mic button transcribes with faster-whisper on the CPU and replies can be spoken with kokoro. Nothing is sent to a hosted speech service."),
 "router": (50, 205, 260, 70, "Tiered router", "rules → local model → job", C["ok"], "drishti.py: route()", "Every message is classified first. Tier 1 answers from rules and saved data with no AI. Tier 2 asks a small local Ollama model for short questions. Tier 3 starts an agent job or a PM-led run."),
 "sched":  (340, 205, 250, 70, "Scheduler", "croniter · skills on a timetable", C["ok"], "config.yaml: schedule", "Runs skills on a cron schedule, for example the morning model radar and the weekly review, and writes the reports to the vault."),
 "jobs":   (620, 205, 250, 70, "Job runner", "agent CLIs · live stream", C["ok"], "drishti.py: /api/jobs", "Starts Claude Code, Antigravity or Codex as child process groups with a timeout, streams output to the dashboard over server-sent events and records agent hours."),
 "usage":  (900, 205, 250, 70, "Usage budget", "agent hours per week", C["ok"], "config.yaml: usage", "Counts agent time per engine against a weekly budget and shows it in the left rail so a long run does not surprise you."),
 "pm":     (50, 375, 190, 90, "PM agent", "Claude Code · read-only", C["claude"], "hub.py", "Scores each request for ambiguity, asks at most two rounds of multiple-choice questions, writes one task per role, chains dependent tasks and runs independent ones in parallel. Stops for your OK before heavy hardware work, device writes and irreversible actions."),
 "roles":  (280, 375, 250, 90, "11 role agents", "architect · data · code · optimizer …", C["codex"], "config.yaml: hub.roles", "CV architect, data engineer, dataset curator, MLOps, code generation, optimizer, reviewer, test generator, doc generator and SRE, plus the PM. Each role has an engine, a mode (read-only or builds) and the skills it may use. Max three agents active, one build task at a time."),
 "broker": (570, 375, 190, 90, "Hardware broker", "allowlisted commands", C["ok"], "drishti.py: /api/exec", "Sandboxed build agents cannot see the GPU, NPU or Docker, so they run `drishti exec -- <command>`. Only an allowlist is accepted (cv-lab run.sh, dxcom, run_model, read-only dxrt-cli, modalix, nvidia-smi) and only while a build task is active."),
 "claude": (50, 495, 190, 40, "Claude Code", "PM, reviewer, docs, SRE", C["claude"], "agents.claude", "Runs the product manager and the read-only roles: reviewer, doc generator and SRE."),
 "agy":    (280, 495, 120, 40, "Antigravity", "architect", C["antigravity"], "agents.antigravity", "Runs the CV architect, which is read-only and may use the web for research."),
 "codex":  (410, 495, 120, 40, "Codex", "builders", C["codex"], "agents.codex", "Runs the build roles: data engineer, curator, MLOps, code generation, optimizer and test generator."),
 "graph":  (830, 375, 330, 60, "CV crew graph", "LangGraph · typed state · gates", C["codex"], "crews/cvae/graph.py", "A LangGraph workflow: intake, a human sign-off, a gate node that routes to the architect, data, curation, MLOps, code generation, optimizer, review, test, SRE and docs phases. Generating files is on by default; training and deployment stay off."),
 "mrouter":(830, 450, 330, 65, "Model router + residency wall", "cli · ollama · gateway", C["ok"], "crews/cvae/router.py", "The single chokepoint for all crew model calls. sensitive=True calls never reach an external provider and are rerouted to a local model. Failures degrade to deterministic defaults instead of crashing the run."),
 "smith":  (830, 530, 330, 30, "LangSmith (optional, off by default)", "", C["dim"], "crews/cvae/tracing.py", "Opt-in tracing of the router. Sends metadata only by default; prompts only with DRISHTI_TRACE_CONTENT=1 and never for sensitive calls."),
 "gpu":    (40, 600, 180, 60, "GPU", "nvidia-smi · local model", C["ok"], "—", "Detected automatically. The local model is unloaded while a GPU or NPU task runs so training gets the whole card."),
 "npu":    (240, 600, 180, 60, "DeepX NPU", "dxcom · run_model", C["ok"], "config.yaml: npu", "Compile an ONNX model to .dxnn and benchmark it with the DeepX tools. Optional; Drishti auto-detects it."),
 "sima":   (440, 600, 180, 60, "SiMa Modalix", "ssh · sima-lab", C["ok"], "config.yaml: fleet", "Reached over ssh with your own ~/.ssh config and keys (BatchMode, no password prompts). The SDK container is started by the build."),
 "fleet":  (640, 600, 180, 60, "Other devices", "ssh fleet panel", C["ok"], "config.yaml: fleet", "Any ssh device you list appears in the left rail with load, memory, temperature and disk, with a warning when a disk is nearly full."),
 "vault":  (40, 705, 270, 60, "Obsidian vault", "raw · wiki · outputs", C["claude"], "vault_template/", "Plain markdown you own: conversations and grills under raw/, project notes and directives under wiki/, agent reports under outputs/. Agents read it for context and write results back."),
 "state":  (330, 705, 270, 60, "State", "SQLite · hub runs", C["claude"], "state/", "drishti.db (jobs, usage) and hub run history. Pack it with backup-data.sh, which scans for secrets first."),
 "skills": (620, 705, 270, 60, "Skills", "skills/ + your own", C["claude"], "skills/", "Drishti's own skills plus vendored MIT ones (hallmark, grilling). The PM also sees skills installed for Claude Code and Codex and passes the relevant ones to each task."),
 "ollama": (910, 705, 250, 60, "Local models", "Ollama · gemma3", C["ok"], "config.yaml: router", "Small local model for routing and quick answers, and the default route for sensitive crew calls."),
}
# edges: (from, to)
E = [("dash", "router"), ("cli", "jobs"), ("voice", "router"), ("router", "pm"), ("sched", "jobs"), ("pm", "roles"), ("roles", "broker"),
     ("roles", "agy"), ("roles", "codex"), ("pm", "claude"), ("broker", "npu"), ("broker", "gpu"), ("broker", "sima"), ("broker", "fleet"),
     ("graph", "mrouter"), ("mrouter", "smith")]
GROUPS = [(30, 160, 1140, 135, "BRIDGE · drishti.py · FastAPI on 127.0.0.1:8765"), (30, 320, 750, 230, "HUB · hub.py · PM-led runs"), (810, 320, 360, 255, "CV CREW · crews/cvae"),
          (30, 575, 800, 100, "TARGETS"), (30, 680, 1140, 100, "STORAGE AND MODELS")]


def anchor(a, b):
    ax, ay, aw, ah = N[a][:4]; bx, by, bw, bh = N[b][:4]
    acx, bcx = ax + aw / 2, bx + bw / 2
    if by >= ay + ah - 1:   return (acx, ay + ah, bcx, by)
    if ay >= by + bh - 1:   return (acx, ay, bcx, by + bh)
    return (ax + aw if bx > ax else ax, ay + ah / 2, bx if bx > ax else bx + bw, by + bh / 2)


def svg(interactive: bool) -> str:
    o = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" width="{W}" height="{H}" role="img" aria-label="Drishti architecture">',
         '<defs><marker id="ar" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto"><path d="M0 0L10 5L0 10z" fill="#6f78c9"/></marker>',
         '<style>text{font-family:ui-sans-serif,system-ui,-apple-system,"Segoe UI",sans-serif}.t{fill:#e8ebff;font-size:15px;font-weight:600}.s{fill:#9aa3c7;font-size:12px}.g{fill:#6f78c9;font-size:11px;letter-spacing:.14em}'
         '.flow{stroke-dasharray:6 8;animation:d 1.4s linear infinite}@keyframes d{to{stroke-dashoffset:-28}}.node{cursor:pointer}.node:hover rect.b,.node:focus rect.b,.node.sel rect.b{stroke-width:2.4;filter:brightness(1.25)}'
         '@media (prefers-reduced-motion:reduce){.flow{animation:none}}</style></defs>',
         f'<rect width="{W}" height="{H}" rx="14" fill="{C["bg"]}"/>',
         '<text x="40" y="38" class="t" style="font-size:20px;letter-spacing:.2em">DRISHTI</text><text x="170" y="38" class="s">chat-first CV engineering hub · everything runs on your machine</text>']
    for x, y, w, h, label in GROUPS:
        o.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="12" fill="{C["panel"]}" stroke="#262c5a" stroke-dasharray="3 5"/><text x="{x+14}" y="{y+18}" class="g">{html.escape(label)}</text>')
    for a, b in E:
        x1, y1, x2, y2 = anchor(a, b)
        my = (y1 + y2) / 2
        d = f"M{x1:.0f} {y1:.0f} C{x1:.0f} {my:.0f} {x2:.0f} {my:.0f} {x2:.0f} {y2:.0f}" if abs(y2 - y1) > 20 else f"M{x1:.0f} {y1:.0f} L{x2:.0f} {y2:.0f}"
        o.append(f'<path d="{d}" fill="none" stroke="#6f78c9" stroke-width="1.4" class="flow" marker-end="url(#ar)" opacity=".75"/>')
    for k, (x, y, w, h, title, sub, col, where, desc) in N.items():
        attrs = f' class="node" tabindex="0" role="button" data-id="{k}"' if interactive else ""
        o.append(f'<g{attrs}><rect class="b" x="{x}" y="{y}" width="{w}" height="{h}" rx="9" fill="#171c3d" stroke="{col}" stroke-width="1.4"' + (' stroke-dasharray="4 4"' if k == "smith" else '') + '/>')
        cy = y + h / 2
        if sub:
            o.append(f'<text x="{x+w/2}" y="{cy-3}" text-anchor="middle" class="t">{html.escape(title)}</text><text x="{x+w/2}" y="{cy+15}" text-anchor="middle" class="s">{html.escape(sub)}</text>')
        else:
            o.append(f'<text x="{x+w/2}" y="{cy+5}" text-anchor="middle" class="s" style="fill:#cfd6ff">{html.escape(title)}</text>')
        o.append('</g>')
    o.append('</svg>')
    return "\n".join(o)


PAGE = """<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Drishti architecture</title>
<style>body{margin:0;background:#070914;color:#e8ebff;font:14px/1.5 ui-sans-serif,system-ui,-apple-system,"Segoe UI",sans-serif}main{display:grid;grid-template-columns:minmax(0,1fr) 320px;gap:20px;max-width:1600px;margin:0 auto;padding:20px}
@media(max-width:1000px){main{grid-template-columns:1fr}}svg{width:100%;height:auto;display:block}aside{background:#121631;border:1px solid #262c5a;border-radius:12px;padding:18px;align-self:start;position:sticky;top:20px}
aside h2{margin:0 0 4px;font-size:17px}aside .w{color:#9aa3c7;font-size:12px;margin-bottom:10px;font-family:ui-monospace,monospace}aside p{margin:0 0 10px}small{color:#9aa3c7}a{color:#8e97ff}</style></head><body><main>
<div>@@SVG@@</div><aside id="info"><h2>Click a box</h2><p>Each box is a part of Drishti. Click or press Enter on one to see what it does and where it lives in the repository.</p><p><small>Dashed lines show the direction of requests. This diagram describes the system; the live demo replays synthetic runs and does not run any of these parts. <a href="../">Open the demo</a> · <a href="https://github.com/rafi0020/Drishti">Source</a></small></p></aside></main>
<script>const D=@@DATA@@;const info=document.getElementById('info');function show(id){document.querySelectorAll('.node').forEach(n=>n.classList.toggle('sel',n.dataset.id===id));const d=D[id];info.innerHTML='<h2></h2><div class="w"></div><p></p>';info.children[0].textContent=d[0];info.children[1].textContent=d[1];info.children[2].textContent=d[2]}
document.querySelectorAll('.node').forEach(n=>{n.addEventListener('click',()=>show(n.dataset.id));n.addEventListener('keydown',e=>{if(e.key==='Enter'||e.key===' '){e.preventDefault();show(n.dataset.id)}})});</script></body></html>"""

out = Path(__file__).parent
(out / "architecture.svg").write_text(svg(False))
import json
data = {k: [v[4] + (" · " + v[5] if v[5] else ""), v[7], v[8]] for k, v in N.items()}
(out / "architecture.html").write_text(PAGE.replace("@@SVG@@", svg(True)).replace("@@DATA@@", json.dumps(data)))
print("wrote architecture.svg and architecture.html")
