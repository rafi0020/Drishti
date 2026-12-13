# DRISHTI

Chat-first CV engineering hub: a PM (Claude Code) plus the CV crew's 11 role agents on Claude Code, Antigravity and Codex, with a live dashboard, local voice and hardware helpers for DeepX NPUs and SiMa Modalix. Everything runs on your machine.

**[Live demo](https://rafi0020.github.io/Drishti/)**: the real dashboard replaying two scripted runs (a PPE retrain across DeepX and SiMa, and a frame-drop triage) with synthetic data. Nothing in the demo runs; the real system needs the install below. Regenerate the fixtures with `python demo/make_fixtures.py <bridge-url>`, build the site with `python demo/build_site.py`.

## Install (Linux, x86-64 or ARM64, Python 3.10+)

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

**Offline install:** put a pip wheelhouse for the target Python/CPU in `./wheels` before `./install.sh`.

## Set up your hardware and projects

Edit `config.yaml` (created from `config.example.yaml`), then `drishti reload`:
`devices:` (what the dashboard watches), `hub.engines:` (your cv-lab / sima-lab folders), `hub.projects:` (repo, dataset, targets, gates).

## Move or remove

| Task | Command |
|---|---|
| Pack notes, run history and config | `./backup-data.sh` (checks for secrets first) |
| Move to another machine | install there, `./install.sh --data FILE` |
| Remove the app, keep notes | `./uninstall.sh` |
| Remove everything incl. notes | `./backup-data.sh && ./uninstall.sh --purge` |

Uninstall never touches Ollama and its models, the agent CLIs, your repos, datasets or device tools.

## Optional: LangSmith tracing (off by default)

The crew's model calls all go through `crews/cvae/router.py`, and that one function can be traced in [LangSmith](https://smith.langchain.com). It is opt-in and needs no LangChain.

```bash
pip install -r requirements-tracing.txt
export LANGSMITH_TRACING=true LANGSMITH_API_KEY=...    # set before the crew starts
```

LangSmith is an external service, so Drishti's data-residency rule holds: only metadata is sent (task class, flags, message and character counts, latency, errors). Prompts are uploaded only if you also set `DRISHTI_TRACE_CONTENT=1`, never for `sensitive=True` calls, and output text is never uploaded. Not traced: the Ollama quick answers in `drishti.py` and the Tier-3 agent CLI jobs.

## Licence

MIT. Vendored skills under `skills/` keep their own MIT licences (see `skills/VENDORED.md`).
