---
name: jetson-deploy
description: Deploy or update a CV pipeline on a Jetson (Orin Nano/NX/AGX) — preflight the device (JetPack, TensorRT, power mode, disk, thermals), sync code and models, build engines on-device, install/restart the systemd service, and verify it is processing frames. Use for "deploy to <device>", "push the new model to site", "update the gate box".
metadata:
  agent: claude
  label: Jetson Deploy
  inputs: "repo/project name, device name from fleet, optional model path"
---

# Jetson deploy

Production devices run client sites. Be conservative. Every step must be reversible, and nothing gets deleted on the device.

## 0. Resolve
- Device: match the argument against `fleet:` in Drishti's `config.yaml` (host, user, role). If `role: production`, add the safeguards in step 4.
- Project: a folder under the repos root. Read its README / `deploy/` / `*.service` files to learn the entrypoint, config file and service name. If the repo has a `deploy.sh`, prefer it and only fill gaps.

## 1. Preflight (read-only)
```bash
bash <skill dir>/scripts/jetson_probe.sh <user>@<host>
```
Stop and report if: disk < 3 GB free, temp > 85 °C, JetPack/TensorRT differs from what the repo's README or requirements expect, or the device is unreachable.

## 2. Package
- Run the repo's tests if it has any (`pytest -q` with a short timeout). Stop on failure.
- Note the current git commit. The deploy is tagged `deploy/<device>/<YYYYMMDD-HHMM>` locally only. Never push.

## 3. Sync
- `rsync -az --delete-after --exclude .git --exclude '__pycache__' --exclude '*.engine' --exclude 'data/' --exclude '*.db*' <repo>/ <user>@<host>:<remote_dir>.new/`
- Never sync over SQLite DBs, outbox tables, calibration stores or snapshot folders on the device. Those hold site state.
- Engines are built on-device (`trt-export` skill, Jetson target) whenever the model or TensorRT changed.

## 4. Switch (atomic) + restart
```
ssh … 'cd <parent> && [ -d <dir> ] && mv <dir> <dir>.prev-$(date +%s); mv <dir>.new <dir> && sudo systemctl restart <service>'
```
Production devices: if passwordless sudo isn't configured, stop before the restart and write the exact commands into the report for the user to run. Keep the last 2 `.prev-*` folders and leave older ones in place (list them in the report).

## 5. Verify (2 minutes)
- `systemctl is-active <service>`, `journalctl -u <service> --since "-2 min" --no-pager | tail -50`
- Look for the pipeline's own health signals: FPS logs, heartbeat rows in its SQLite, outbox draining. Use the repo's health endpoint if it has one.
- `tegrastats` for 10 s: GPU load present, no thermal throttling.
- **Rollback rule:** if the service isn't active or no frames are processed within 2 minutes, swap `.prev-*` back, restart, and report FAILED with logs.

## Report
Summary line (deployed / rolled back / blocked at preflight). Device facts table, commit deployed, files synced, engine build info, verification evidence (log lines), rollback command.
