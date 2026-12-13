---
name: fleet-health
description: Sweep every edge device in the fleet — reachability, service status, recent errors, camera/RTSP drops, outbox backlog, disk, thermals — and report only what needs attention. Scheduled twice a day; also use for "check all sites", "any boxes down".
metadata:
  agent: claude
  label: Fleet Health
  inputs: "optional device name or role filter (e.g. production)"
---

# Fleet health sweep

1. Read `fleet:` from Drishti's `config.yaml`. Apply the optional filter from the argument.
2. For each device, in parallel where possible (background jobs with `&` + `wait`):
   - `bash <jetson-deploy skill dir>/scripts/jetson_probe.sh user@host` (sibling skill folder `../jetson-deploy/scripts/`).
   - `journalctl --since "-12 h" -p warning --no-pager | tail -200` and summarise. Group repeated lines; count RTSP/camera reconnects, CUDA/TensorRT errors, OOM kills, and `Traceback`s.
   - If the device's project keeps a SQLite outbox (check `wiki/projects/*.md` for the DB path and table), count pending rows: `sqlite3 <db> "select count(*) from outbox where status!='sent'"`. Growth since the last sweep means the uplink or the server is failing.
3. Compare with the previous `fleet-health` report in `outputs/`. Report changes, not the steady state.
4. Severity:
   - **RED:** unreachable, service down, disk < 2 GB, temp > 90 °C, outbox growing for 2 sweeps, repeated tracebacks.
   - **AMBER:** camera reconnects > 10/h, temp > 80 °C, disk < 5 GB, swap in heavy use.
   - **GREEN:** everything else. One line total for all green devices.
5. For each RED item give the probable cause and the exact next command to run. Do not restart services on `role: production` devices yourself.

Report: summary line ("2 RED, 1 AMBER, 6 green"), then RED/AMBER sections, then the green one-liner. Append RED items to `wiki/directives.md` under `## Today` as unchecked boxes.
