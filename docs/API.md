# API reference

The bridge listens on `http://127.0.0.1:8765` by default (`system.host`, `system.port`). Interactive docs are served by FastAPI at `/docs`. When `system.auth_token` is set, every `/api/*` call needs the header `X-Drishti-Token: <token>` (or `?token=`); otherwise it returns `401`.

## Ask and jobs

| Method and path | Purpose |
|---|---|
| `POST /api/ask` | Route a message. Body `{text, agent?, source?, cwd?}`. Returns `{tier, answer, reason}`, plus `job_id` for tier 3 or `hub_run_id` when a hub run was started. |
| `POST /api/skills/{name}/run` | Run a skill as a job. Body `{args?, agent?, source?, cwd?}`. |
| `GET /api/skills` | Skills known to the bridge. |
| `GET /api/jobs`, `GET /api/jobs/{id}` | Job list and one job. |
| `GET /api/jobs/{id}/stream` | Server-sent events with live output. |
| `POST /api/jobs/{id}/cancel` | Stop a job. |
| `POST /api/agent/{name}` | Set the active agent engine (`claude`, `antigravity` or `codex`). |
| `POST /api/terminal/{agent}?cwd=` | Open that agent's CLI in a terminal. |

## Hub (PM-led runs)

| Method and path | Purpose |
|---|---|
| `GET /api/hub` | Roster, run list, skills count and engine availability. |
| `POST /api/hub/send` | Body `{run_id?, text}`. With no `run_id` the message starts a quick chat answer or a new run. Returns `{run_id, inline}`. |
| `GET /api/hub/runs/{id}?since=N` | Run snapshot: tasks, pending question or confirmation, agents and their state, hours, and messages from index `N`. |
| `POST /api/hub/runs/{id}/cancel` | Stop every running task in the run. |
| `GET /api/hub/skills` | Every installed skill with its source and description. |
| `POST /api/hub/agent/say`, `POST /api/hub/agent/ask`, `GET /api/hub/agent/answer/{qid}` | Used by build agents (`drishti say`, `drishti ask-user`) to talk to you. Need the build pass header `X-Drishti-Build`. |

## Hardware broker

| Method and path | Purpose |
|---|---|
| `POST /api/exec` | Body `{argv, cwd?, timeout_min?}`. Runs an allowlisted command; `403` if the program is not allowed or no build task holds the pass. |
| `GET /api/exec/{id}?tail=N&wait=S` | Status and the last `N` output lines. |
| `POST /api/exec/{id}/cancel` | Cancel the command. |

## State, vault and voice

| Method and path | Purpose |
|---|---|
| `GET /api/state` | Devices, GPU, NPU, disk, local model, usage, directives, schedule, latest outputs. |
| `POST /api/directives`, `POST /api/directives/toggle/{line}` | Add or toggle a directive in the vault. |
| `POST /api/capture` | Save a note to the vault inbox. Body `{text, title?}`. |
| `GET /api/report?path=` | Read a vault file; the path is validated and cannot leave the vault. |
| `POST /api/voice/stt`, `POST /api/voice/tts` | Local speech-to-text and text-to-speech. |
| `POST /api/reload` | Re-read `config.yaml` and the skills. |

## Command line

`python drishti.py serve | ask | skill | reload | capture | exec | say | ask-user | exec-status`. `drishti doctor` checks what is installed and prints the fix for anything missing.
