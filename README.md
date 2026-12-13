# DRISHTI

Chat-first computer-vision engineering hub. A product-manager agent talks a request through with you, then eleven role agents running on Claude Code, Antigravity and Codex carry it out while you watch, with a live dashboard, local voice and helpers for DeepX NPUs and SiMa Modalix. Everything runs on your machine.

**[Live demo](https://rafi0020.github.io/Drishti/)** · [Interactive architecture diagram](https://rafi0020.github.io/Drishti/diagram/) · [Guide](GUIDE.md)

The demo is the real dashboard replaying two scripted runs with synthetic data. Nothing in it runs; the real system needs the install below.

![Drishti dashboard during a run](docs/screenshots/05-gpu-training.png)

## Features

**Talk to it**
- One chat thread for quick questions and large requests. The router answers from rules and saved data first, then a small local model, and only then starts an agent run.
- The PM scores each request, asks at most two rounds of multiple-choice questions (each with a recommendation), writes one task per role, and runs independent tasks in parallel.
- Approval cards before GPU or NPU heavy work, writes to a device, irreversible actions and skill installs. Interrupt at any time by typing in the thread.
- Optional local speech-to-text (faster-whisper) and text-to-speech (kokoro).

**A crew of eleven roles**
- Product manager, CV architect, data engineer, dataset curator, MLOps engineer, code generation, optimizer, reviewer, test generator, doc generator and SRE.
- Each role has an engine, a mode (read-only or builds), an effort level and the skills it may use, all set in `config.yaml`.
- Roles report `DONE`, `DONE_WITH_CONCERNS`, `BLOCKED` or `NEEDS_CONTEXT`; the PM closes out with what was done, what was verified, what was not, and the best next step.

**Hardware aware**
- Detects an NVIDIA GPU, a DeepX NPU and ssh devices such as a SiMa Modalix, and shows load, memory, temperature and disk in the left rail.
- An allowlisted hardware broker lets sandboxed build agents compile and benchmark on the GPU and NPUs without opening the sandbox.
- The local model is unloaded while a GPU or NPU task runs, so training gets the whole card.

**Memory and skills**
- An Obsidian vault holds conversations, project notes, directives and every agent report as plain markdown.
- Drishti's own skills (model radar, dataset audit, NPU export, TensorRT export, fleet health, incident triage and more) plus the skills installed for Claude Code and Codex.
- Scheduled skills, such as a morning model radar and a weekly review, with agent hours counted against a weekly budget.

**CV crew with a data-residency wall**
- A LangGraph crew plans and generates computer-vision projects with typed state and human sign-off. Training and deployment are off by default and emitted as commands for you to run.
- Its model router keeps `sensitive` calls on a local model. Optional [LangSmith tracing](#optional-langsmith-tracing-off-by-default) is metadata-only and off by default.

## Architecture

![Drishti architecture](docs/architecture.svg)

[Interactive diagram](https://rafi0020.github.io/Drishti/diagram/) · [Architecture notes](docs/ARCHITECTURE.md) · [API reference](docs/API.md) · [Security notes](docs/SECURITY.md)

| Layer | Technology |
|---|---|
| Bridge and API | Python 3.10+, FastAPI, uvicorn, pydantic, httpx |
| Dashboard | One plain HTML page, no external libraries |
| Hub | PM and role agents over agent CLIs (Claude Code, Antigravity, Codex), child process groups with timeouts |
| Local models | Ollama (`gemma3` for routing and quick answers) |
| CV crew | LangGraph, a provider-agnostic model router (`cli`, `ollama`, `gateway`) |
| Storage | Obsidian vault (markdown), SQLite for jobs and usage |
| Scheduling | croniter |
| Voice | faster-whisper, kokoro-onnx |
| Service | systemd user service |

## Getting started

Linux (x86-64 or ARM64), Python 3.10+.

```bash
git clone https://github.com/rafi0020/Drishti.git && cd Drishti    # or: tar xzf drishti-1.0.0.tar.gz && cd drishti-1.0.0
./install.sh                  # venv, config, vault, skills, service, doctor
./install.sh --no-voice       # skip speech packages
./install.sh --no-service     # no systemd; start with ./run.sh
./install.sh --data drishti-data-YYYYMMDD.tar.gz   # also restore notes + run history from another machine
```

Then open http://127.0.0.1:8765 and read [GUIDE.md](GUIDE.md).

**Log in once per machine** (logins are never packaged): `claude`, `agy` (Antigravity), `codex login`. Without them the agents cannot run; the dashboard and quick answers still work.

**Optional:** Ollama (`gemma3:4b`) for instant quick answers, an NVIDIA GPU, a DeepX NPU (`dxrt-cli`), a SiMa Modalix over ssh. Drishti auto-detects what exists; nothing is required. `drishti doctor` shows the state.

**Offline install:** put a pip wheelhouse for the target Python and CPU in `./wheels` before `./install.sh`.

### Set up your hardware and projects

Edit `config.yaml` (created from `config.example.yaml`), then `drishti reload`:
`devices:` (what the dashboard watches), `hub.engines:` (your cv-lab and sima-lab folders), `hub.projects:` (repo, dataset, targets, gates).

## Tutorial: a PPE retrain run

You can follow the same steps in the [live demo](https://rafi0020.github.io/Drishti/), where the run is scripted.

1. **Say what you need.** "Retrain the PPE detector and run it on DeepX and SiMa; beat the current model on the same split."

   ![Welcome screen with example prompts](docs/screenshots/01-overview.png)

2. **Answer the PM's questions.** It scores the request as high-clarification and asks which metric to beat and what throughput to hit. Click **Use all recommendations**, then send.

   ![The PM asking two questions](docs/screenshots/02-questions.png)

3. **Watch the crew work.** The architect and the data engineer run in parallel on different engines, each with a live card showing its task and last output.

   ![Two agents working in parallel](docs/screenshots/03-crew-working.png)

4. **Approve the expensive step.** Training reserves the GPU for hours, so the PM stops and asks in the thread.

   ![The PM asking for approval before training](docs/screenshots/04-approval.png)

5. **Read the closeout.** The PM lists what was done, what was verified, what was not, the artifacts and the best next step.

   ![The PM closeout](docs/screenshots/06-closeout.png)

## Configuration

`config.yaml` is the only control surface; see [`config.example.yaml`](config.example.yaml) for every key with comments.

| Section | What it controls |
|---|---|
| `system` | Name, host, port (default `127.0.0.1:8765`), timezone, optional `auth_token` |
| `paths` | Vault, repos, skills, models and state folders |
| `router` | Ollama URL, the routing and answer models, timeouts, tier-3 hints |
| `agents` | Default agent, max concurrent jobs, timeouts, `require_branch`, and each CLI's command |
| `hub` | The PM, role definitions (engine, mode, skills), engines, facts and projects |
| `crew` | The LangGraph crew: dry run, execution switches, model routes, the sensitive route and gateway |
| `schedule`, `usage` | Cron entries for skills, and the weekly agent-hours budget |
| `devices`, `fleet`, `npu` | What the dashboard watches, ssh devices, and the DeepX tools |
| `voice` | Speech-to-text and text-to-speech models and voices |

## Optional: LangSmith tracing (off by default)

The crew's model calls all go through `crews/cvae/router.py`, and that one function can be traced in [LangSmith](https://smith.langchain.com). It is opt-in and needs no LangChain.

```bash
pip install -r requirements-tracing.txt
export LANGSMITH_TRACING=true LANGSMITH_API_KEY=...    # set before the crew starts
```

LangSmith is an external service, so Drishti's data-residency rule holds: only metadata is sent (task class, flags, message and character counts, latency, errors). Prompts are uploaded only if you also set `DRISHTI_TRACE_CONTENT=1`, never for `sensitive=True` calls, and output text is never uploaded. Not traced: the Ollama quick answers in `drishti.py` and the Tier-3 agent CLI jobs.

## Screenshots

These come from the [live demo](https://rafi0020.github.io/Drishti/) and use synthetic data.

| | |
|---|---|
| ![Welcome](docs/screenshots/01-overview.png) **Start** | ![Questions](docs/screenshots/02-questions.png) **PM questions** |
| ![Crew](docs/screenshots/03-crew-working.png) **Crew working** | ![Approval](docs/screenshots/04-approval.png) **Approval** |
| ![Tasks](docs/screenshots/05-gpu-training.png) **Tasks and GPU reserved** | ![Closeout](docs/screenshots/06-closeout.png) **Closeout** |
| ![Skills](docs/screenshots/07-skills.png) **Skills** | ![Workspace](docs/screenshots/08-workspace.png) **Directives, schedule, reports** |

## Tests

```bash
.venv/bin/python -m pytest -q tests                              # bridge, router, hub, broker: 20 tests
cd crews/cvae && CVAE_DRY_RUN=1 ../../.venv/bin/python -m pytest -q tests    # CV crew: 5 tests
```

The tests use fake agent CLIs and keep Ollama offline to exercise the fallback router. The bridge suite reads `config.yaml`; two of its tests assume the author's device and project names, so with a fresh `config.example.yaml` copy 18 of the 20 pass.

## Move or remove

| Task | Command |
|---|---|
| Pack notes, run history and config | `./backup-data.sh` (checks for secrets first) |
| Move to another machine | install there, `./install.sh --data FILE` |
| Remove the app, keep notes | `./uninstall.sh` |
| Remove everything incl. notes | `./backup-data.sh && ./uninstall.sh --purge` |

Uninstall never touches Ollama and its models, the agent CLIs, your repos, datasets or device tools.

## Limitations

- Linux only. Developed and run on one reference setup: an NVIDIA laptop GPU, a DeepX DX-M1 and a SiMa Modalix. Other hardware is auto-detected but untested.
- Single user. There are no accounts; an optional shared token protects the API.
- The agents need their own CLI logins and are only as capable as those tools; Drishti coordinates them, it does not replace them.
- The agent CLIs send prompts and the files they read to their own providers. Keep client or regulated material on the local route.
- The live demo is a scripted replay with synthetic data, not a recording of a real run.

## Security

Loopback by default, an optional token, an allowlist for hardware commands, approval before risky steps, and a local route for sensitive crew calls. Details and the things it does not do are in [docs/SECURITY.md](docs/SECURITY.md).

## Documentation

| Document | Contents |
|---|---|
| [GUIDE.md](GUIDE.md) | The screen, how a request flows, the crew, hardware, using it well |
| [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) | Tiers, the hub, the hardware broker, the CV crew, storage, the demo |
| [docs/API.md](docs/API.md) | Bridge endpoints and the command line |
| [docs/SECURITY.md](docs/SECURITY.md) | Controls and limits |
| [crews/cvae/README.md](crews/cvae/README.md) | The CV crew on its own |
| [skills/VENDORED.md](skills/VENDORED.md) | Vendored skills and their licences |

## Repository layout

```text
drishti.py            bridge: router, jobs, scheduler, API, CLI
hub.py                PM-led runs, role agents, hardware broker
web/index.html        the dashboard (one file, no external libraries)
crews/cvae/           LangGraph CV crew, model router, tests
skills/               Drishti's skills and vendored MIT skills
vault_template/       starting Obsidian vault
obsidian-plugin/      companion Obsidian plugin
systemd/              user service
demo/                 GitHub Pages demo: replay shim, synthetic fixtures, site builder
docs/                 architecture diagram and generator, screenshots, documentation
tests/                bridge tests with fake agent CLIs
install.sh  run.sh  backup-data.sh  uninstall.sh  build-release.sh
config.example.yaml   every setting, commented
```

## License

MIT. Vendored skills under `skills/` keep their own MIT licences (see `skills/VENDORED.md`).
