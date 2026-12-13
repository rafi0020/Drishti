---
name: incident-triage
description: Root-cause a production CV incident from logs, DB rows, snapshots and code — false alarms, missed detections, camera dropouts, crashes, stalled outbox, wrong counts — and write an RCA with the fix. Use for "site X is sending false alerts", "counter is off", "service keeps restarting".
metadata:
  agent: claude
  label: Incident Triage
  inputs: "what happened, project/repo, device or log path, time window"
---

# Incident triage

1. **Pin the facts.** Which project, device, camera, time window (Asia/Dhaka unless stated otherwise), and what was expected vs observed. Write these at the top of the report before investigating.
2. **Collect evidence**, read-only:
   - Service logs for the window (`journalctl -u <svc> --since … --until …` over ssh, or the log files the user gave).
   - The project's SQLite: alert/event rows in the window, outbox status, suppression logs (JSONL).
   - Alert snapshots and evidence frames. View a sample of them, because a false alarm is usually obvious in the image.
   - Config at the time: git log of the config file, calibration store files with their mtime.
3. **Classify** the incident:
   - *Model:* FP/FN on a visual condition (glare, rain, night IR, occlusion, new uniform or vehicle type). Collect the frames into `raw/inbox/<project>-hardcases-<date>/` for relabelling.
   - *Logic:* tracking ID switches, voting/cooldown thresholds, zone polygon drift after a camera moved, timezone or clock skew.
   - *Infra:* RTSP drops, decoder errors, disk full, OOM, thermal throttling, network loss, outbox backlog.
   - *Data contract:* the server API changed or rejected payloads.
4. **Reproduce** when possible: replay the saved frames or clip through the pipeline (or the relevant module) on branch `drishti/<job>` and show the failure.
5. **Fix**: implement the smallest correct fix on the branch with a regression test built from the incident frames, or write the exact config change. A threshold change must come with the evidence that the new value suppresses the FP without losing true positives on the hard-case set.

Report (RCA format): summary line · timeline · impact · root cause (with evidence: log lines, frames) · fix applied/proposed · prevention (monitoring or test added) · follow-ups. Add a line to `wiki/projects/<project>.md` under `## Incidents`.
