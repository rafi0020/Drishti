---
name: repo-onboard
description: Read a project repo end-to-end and write (or refresh) its wiki article in the vault — purpose, architecture, frame path, processes/threads, models, config surface, data stores, deployment, known issues — so every future agent run starts with the map. Use for "onboard <repo>", "update the wiki for <project>", or when a project has no wiki page.
metadata:
  agent: claude
  label: Repo Onboard
  inputs: "repo folder name under the repos root (or 'all-missing')"
---

# Repo onboard → wiki/projects/<slug>.md

With `all-missing`, process every repo under the repos root that has no `wiki/projects/<slug>.md`, one after another, and keep each article under 250 lines.

## Read
README/docs → entrypoints (`main.py`, `__main__`, service files, Dockerfiles, `deploy/`) → config files → the frame path module by module → model loading and export code → persistence (SQLite schemas, outbox, JSONL logs) → network senders/APIs → tests. Use `git log --oneline -30` and `git shortlog -sn` to see what changed recently.

## Write `wiki/projects/<slug>.md`
```
---
type: project
repo: <absolute path>
status: <production | pilot | R&D>   (infer from deploy files and commit activity; mark "inferred")
updated: <date>
---
# <Project name>
<2-line purpose. Describe the client generically ("FMCG factory", "bank branch network") — no client names in body text.>

## Architecture
<ASCII or mermaid diagram of processes/threads and the frame path>
## Modules
| module | file(s) | what it does | notes |
## Models
| task | model | input | format (pt/onnx/engine) | where loaded |
## Config surface
<file, key settings, what to tune on site>
## Data & outputs
<DB paths, tables, outbox, snapshot dirs, retention>
## Deploy
<target hardware, service names, how to update, known device quirks>
## Reusable patterns used
<links: [[TrackAlertVoter]], [[outbox-sender]], … create a stub in wiki/patterns/ for any pattern without a page>
## Known issues / TODO
## Incidents
```
Keep facts verifiable: cite `file:line` for non-obvious claims. Don't change the repo.

Report: list of articles written or updated, plus anything surprising (dead code, secrets committed, missing tests). Never paste secret values. Give the file and line and recommend rotating them.
