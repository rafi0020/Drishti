# DRISHTI: the CV engineering hub

One box to say what you need. A PM talks it through with you, then the CV crew's role agents (running on Claude Code, Antigravity and Codex) do the work while you watch. Everything happens in one chat thread.

Works on any Linux machine; it detects a GPU, a DeepX NPU and ssh devices (SiMa Modalix, DeepX boxes) if you have them.
Open it at http://127.0.0.1:8765.

## 1. The screen

A chat workspace with live crew cards. Plain HTML, no external libraries.

| Area | What it shows |
|---|---|
| **Chat** (centre) | The conversation with the PM (Claude Code): your messages, the PM's replies, each agent's results, and question/OK cards you answer with one click. It scrolls; the input sits at the bottom (Enter sends, mic transcribes locally). A banner at the top says READY, THINKING, WAITING FOR YOU or N AGENTS WORKING. |
| **Crew cards** (above the chat) | One card per agent (all 11): idle, queued, working (with its task title), needs you, done or failed, plus its engine colour. Click one to open its details. |
| **Right panel** | **Crew** (every agent: state, engine, running time, task, skills, last output, role), **Tasks**, **Skills** (all installed skills grouped by source, with a filter), **Workspace** (directives, schedule, reports). |
| **Left rail** | Runs; **Devices** (DeepX laptop, `deepx-aiplayer`, `modalix`: state, runtime, load, memory, temperature, NPU cores, disk with a near-full warning); **System**; **Agent time** per engine. |

## 2. How a request flows

1. **One box, three outcomes.** Quick questions ("gpu status", "what is in my watchlist") are answered at once in the Quick chat thread (rules or the local model). Anything bigger becomes a **run** with the PM.
2. **The PM** (Claude Code, the crew's Product Manager) follows your own `crews/cvae/process/development-protocols`:
   - It scores the request (ambiguous scope, no path, several intents, first contact). Low score: it just proceeds. Medium: a routing summary and a quick OK. High: 2–4 multiple-choice questions, each with its recommendation. At most two clarification rounds, then it states assumptions and goes.
   - It never asks what it can look up (files, devices, skills, the vault). "go", "just do it" or "you decide" skips questions.
3. **Delegation.** The PM writes tasks, each for one role: a brief, files to read, acceptance criteria, constraints, the skills to use. Dependent tasks are chained; independent ones run in parallel (max three agents active, one build-mode task, one GPU job and one NPU job at a time).
4. **Role agents** report with `DONE`, `DONE_WITH_CONCERNS`, `BLOCKED` or `NEEDS_CONTEXT`. The PM never ignores blocked work and does not retry the same blocked approach three times.
5. **Closeout.** When everything is finished the PM says what was done, what was verified, what was not, the artifacts and branches, and the single best next step. Transcripts and each deliverable are saved in the vault under `wiki/projects/<project or hub>/runs/<run>/`.

### When the PM stops and asks you (in chat, never a separate screen)
- before GPU/NPU-heavy work (training, long compiles) and anything that writes to a device;
- before anything irreversible (deleting data, git beyond new branches). Nothing ever does `git push`;
- before installing a skill (see section 4);
- when its clarification score is high, or an agent needs a decision (`<ask>` from read-only agents, `drishti ask-user` from builders).
Read-only work (research, reading, planning, reviewing) never asks for approval.

## 3. The crew: roles, engines, skills

| Role | Engine | Mode | Typical work | Skills it may use |
|---|---|---|---|---|
| Product Manager | Claude Code | read-only | PRD, plan, closeout | engineering-discipline-workflow, grilling |
| CV Architect | Antigravity | read-only + web | research and architecture, approach comparison | research-approach, senior-computer-vision, sima-model-surgery, local-edge-runtime, cv-perception-tracking, architecture-designer, cv-model-radar, paper-to-prototype |
| Data Engineer | Codex | builds | data.yaml, splits, leakage checks | dataset-audit, tdd |
| Dataset Curator | Codex | builds | class taxonomy, annotation guide, audits | dataset-audit |
| MLOps Engineer | Codex | builds | CI, DVC, tracking, deployment files | tdd, repo-onboard |
| Code Generation | Codex | builds | training/inference code, tools (test-first) | tdd, senior-computer-vision, build-cv-project, train-run-review |
| Optimizer | Codex | builds | DeepX `dxcom`, SiMa compile, quantisation, benchmarks | dx-npu-export, sima-modalix-workflow, sima-model-quantize-compile, sima-model-surgery, build-cv-project |
| Reviewer | Claude Code | read-only | code and architecture review | python-architecture-review, engineering-discipline-workflow, tdd |
| Test Generator | Codex | builds | pytest suites, benchmarks | tdd |
| Doc Generator | Claude Code | read-only | architecture, deployment, client docs | describe-design, client-handover, build-log-post |
| SRE | Claude Code | read-only | runbook, drift plan, incident triage | incident-triage, pipeline-profile, fleet-health |

Change engines, modes and skills in `config.yaml → hub.roles`. The PM can override the engine for a task. Drishti's own skills are always allowed.

**Skills on this device.** The PM sees every skill installed in `~/.claude/skills`, `~/.codex/skills` and Drishti's `skills/` (about 50), picks the relevant ones per task, and passes their instructions to the agent. If a needed skill is missing and the PM knows a public GitHub repo for it, it proposes installing it in chat. Nothing is downloaded until you say yes; only `https://github.com/` repositories are accepted, the folder is copied into `skills/`, and scripts inside are never run.

## 4. Hardware (examples from the reference setup: RTX 3060 6 GB laptop, DeepX DX-M1, SiMa Modalix)

| Hardware | Use |
|---|---|
| RTX 3060 6 GB | `gemma3:4b` for routing and quick answers (fits fully in VRAM). It is unloaded while a GPU/NPU task runs so training gets the whole card. |
| i9, 30 GB | Speech-to-text on the CPU; builds, tests and data work. |
| DeepX DX-M1 | `.dxnn` compile and benchmark through `cv-lab` / `dxcom` / `run_model` (`dx-npu-export` skill). A PPE YOLO model measured 327 FPS, 12.5 ms. |
| SiMa Modalix | `sima-lab` (`modalix status|compile|bench|parity`) over ssh; the SDK container is started by the build. |
| `deepx-aiplayer` | A live product box (97% disk): read-only for agents, at most one small `.dxnn` benchmark into `~/drishti-bench/`. |

**Hardware broker.** Codex's sandbox cannot see the GPU, NPU or Docker, so build agents run `drishti exec -- <command>` for an allowlist (`./run.sh` in cv-lab, `dxcom`, `run_model`, read-only `dxrt-cli`, `modalix`, `nvidia-smi`). It works only while a build task runs; long commands use `--detach` and `drishti exec-status <id>`. Build agents talk to you with `drishti say "..."` and `drishti ask-user "..." --options a,b`.

## 5. Using it well

1. **Say the goal and what done looks like.** "Retrain the PPE detector and run it on DeepX and SiMa; beat ppe_yolo26s.pt on the same test split; ≥ 25 FPS per stream." The PM fills in the rest.
2. **Answer questions with the recommendation unless you disagree.** One click on "Agree with all recommendations".
3. **Let it run in the background.** The right column shows who is working; you only get pinged when something needs you.
4. **Interrupt any time.** Type in the thread to change direction ("use YOLO11s instead"); the PM adjusts tasks. "Stop all running tasks" cancels the run's work.
5. **Feed the vault.** Quality of every answer follows `wiki/stack.md`, `wiki/projects/*` and `wiki/directives.md`. Run `/repo-onboard` once per repo.
6. **Check cost.** The left panel shows agent time against the weekly budget; each run shows its own hours.

Example requests: "What can run on both DeepX and SiMa?", "Why is the gate pipeline dropping frames?", "Compile my model for the NPU and benchmark it", "Build a PPE pipeline from scratch for 12 cameras on DeepX".

## 6. Commands

```bash
drishti doctor | reload | jobs
drishti ask "<text>"          # same router as the hub box (quick answers; bigger asks open a hub run)
drishti skill <name> "<args>" # run one skill directly as a job
drishti capture "<note>"
journalctl --user -u drishti -f
dxrt-cli -s ; dxtop ; ollama ps
```

## 7. Safety rules (enforced in code, not only in prompts)
- Credentials are stripped from everything written to the vault; `drishti ask /secrets` scans for them.
- Heavy work (matching train/compile/run_model patterns) always asks for a yes, even if the PM forgot to ask.
- Read-only roles have no shell; Drishti reads the files they need and passes them in (camera passwords excluded).
- Hardware commands only through the allowlisted broker, only during a build task, never `dxrt-cli` reset or firmware options.
- Skill installs only after your yes and only from GitHub.
- A Drishti restart interrupts running tasks; the thread says so and the PM can retry them.

## 8. Known gaps
- The Modalix SDK container is stopped; build tasks start it.
- `modalix eval-det` (SiMa detection mAP) does not exist yet; the plan has the Code Generation role build it test-first.
- A build task is capped at 6 hours; long projects are split into several tasks by the PM.
- `sudo loginctl enable-linger $USER` has not been run, so scheduled skills (morning radar, weekly review) only run while you are logged in.
- Antigravity hangs after printing its answer; Drishti accepts it after 45 s of silence and stops the process.
- The old Pipeline, Grill and generic crew screens were removed; the crew's own code (`crews/cvae`) is still used for the role catalog.
