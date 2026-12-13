# Architecture

![Drishti architecture](architecture.svg)

[Interactive diagram](https://rafi0020.github.io/Drishti/diagram/) · [API reference](API.md) · [Security notes](SECURITY.md)

Drishti is one Python process (the **bridge**, `drishti.py`) that serves a dashboard, answers questions, runs agent CLIs as jobs, and hosts the **hub** (`hub.py`), where a product-manager agent plans work and delegates it to role agents. Everything runs on one machine; the only network traffic is what the agent CLIs themselves send to their providers and the ssh connections you configure.

## Request flow

Every message goes through the router first, and the cheapest tier that can answer wins.

| Tier | Answers with | Examples |
|---|---|---|
| 1 | Rules and saved data, no AI | `gpu status`, `what are my priorities`, `fleet status` |
| 2 | A small local model through Ollama | A short factual question; if the model is unsure it escalates to tier 3 |
| 3 | An agent CLI job or a PM-led hub run | `/dataset-audit ~/data/ppe`, `@codex /train-run-review runs/detect`, "retrain the PPE detector and run it on both NPUs" |

Messages starting with `/skill` or `@agent` go straight to tier 3. Larger requests become a **run** in the hub.

## The hub

1. **The PM scores the request** for ambiguous scope, missing paths, several intents and first contact. A low score proceeds, a medium score gets a routing summary and a quick OK, and a high score gets two to four multiple-choice questions, each with a recommendation. At most two clarification rounds; it never asks what it can look up in the files, devices, skills or vault.
2. **The PM writes tasks**, one role each, with a brief, files to read, acceptance criteria, constraints and the skills to use. Dependent tasks are chained and independent ones run in parallel. At most three agents are active, with one build task and one GPU job at a time.
3. **Role agents report** `DONE`, `DONE_WITH_CONCERNS`, `BLOCKED` or `NEEDS_CONTEXT`. The PM does not ignore blocked work and does not retry the same blocked approach three times.
4. **Closeout:** what was done, what was verified, what was not, the artifacts, and the single best next step. Transcripts and deliverables go to the vault.

The PM stops and asks, in the same chat thread, before GPU or NPU heavy work, writes to a device, anything irreversible, and installing a skill. Read-only work never asks.

### Roles, engines and modes

| Role | Default engine | Mode |
|---|---|---|
| Product manager, reviewer, doc generator, SRE | Claude Code | read-only |
| CV architect | Antigravity | read-only, may use the web |
| Data engineer, dataset curator, MLOps, code generation, optimizer, test generator | Codex | builds |

Engines, modes, effort and the allowed skills are set per role in `config.yaml` under `hub.roles`.

### Hardware broker

Codex's sandbox cannot see the GPU, the NPU or Docker, so build agents call `drishti exec -- <command>`. The bridge accepts only an allowlist (`run.sh` in the cv-lab folder, `dxcom`, `run_model`, read-only `dxrt-cli`, `modalix`, `nvidia-smi`) and only while a build task holds the build pass. Everything else is refused with HTTP 403. While a GPU or NPU task runs, the local model is unloaded so training gets the whole card.

## The CV crew (`crews/cvae`)

A LangGraph workflow that plans and generates computer-vision projects: intake, a human sign-off, then a `gate` node that routes to the architect, data, curation, MLOps, code generation, optimizer, review, test, SRE and docs phases and back. State is typed, and human approval uses LangGraph's `interrupt()`.

Execution is bounded by `crew.execution`: generating files, quality checks and a synthetic benchmark are **on**; `train`, `deploy` and `live_monitor` are **off** and are emitted as commands for a person to run.

All model calls go through `crews/cvae/router.py`:

- providers are `cli` (an agent CLI login, no API key), `ollama` and `gateway` (any OpenAI-compatible endpoint);
- **data-residency wall:** a call marked `sensitive` never reaches `cli` or `gateway` unless `allow_sensitive_external` is set, and is rerouted to the local sensitive route instead;
- a failing provider degrades to the agents' deterministic defaults and the call is recorded as degraded;
- every call is reported to the run's observer (agent, task class, route, latency, ok), and optionally traced in LangSmith (metadata only).

## Storage

| Where | What |
|---|---|
| Vault (`paths.vault`, Obsidian) | `raw/` conversations and grills, `wiki/` project notes, stack and directives, `outputs/` agent reports. Plain markdown. |
| State (`paths.state`) | `drishti.db` (SQLite: jobs and usage) and hub run history |
| `skills/` | Drishti's own skills plus vendored MIT ones; the hub also lists skills installed for Claude Code and Codex |
| `config.yaml` | The only control surface; `drishti reload` re-reads it |

## Runtime

`install.sh` creates a virtual environment, writes `config.yaml` from `config.example.yaml`, seeds the vault from `vault_template/`, links the skills and installs a systemd user service (`systemd/drishti.service`). `run.sh` starts the bridge without systemd. `backup-data.sh` packs the vault, run history and config after a secrets scan; `uninstall.sh` removes the app and keeps your notes unless you pass `--purge`.

## The demo

The GitHub Pages demo is not part of the runtime. `demo/build_site.py` copies `web/index.html` unchanged and adds `demo/demo.js`, which intercepts the dashboard's `/api/*` calls and answers them from `demo/fixtures.json`, replaying two scripted runs. All demo names and numbers are synthetic.
