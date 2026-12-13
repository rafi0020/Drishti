---
name: client-handover
description: Produce a deployment handover pack for a CV project — system overview, hardware/camera inventory, configuration guide, operating procedures, alert definitions, maintenance checklist, troubleshooting tree and acceptance results — generated from the repo and vault. Use for "handover doc", "SOP for the site team", "deployment documentation".
metadata:
  agent: claude
  label: Client Handover
  inputs: "project/repo name, audience (site operators | client IT | management)"
---

# Client handover pack

1. Read `wiki/projects/<project>.md` (run the `repo-onboard` steps first if it's missing), the repo's config and deploy files, and the latest `fleet-health`, `trt-export` and `incident-triage` reports for this project.
2. Write for the stated audience. Operators get procedures and screenshots-to-take. IT gets network, ports, services, backups and credentials handling. Management gets capabilities, KPIs and limits.
3. Sections:
   1. What the system does / does not do (explicit limits: lighting, occlusion, camera angles, minimum object size)
   2. Architecture diagram (mermaid) and hardware/camera inventory table (from config; leave IP columns for IT only)
   3. Configuration guide: every tunable key, safe range, what changes when you move it
   4. Alert catalogue: alert type → trigger rule → evidence saved → expected operator action
   5. Daily/weekly/monthly maintenance checklist (lens cleaning, disk, log rotation, model re-validation)
   6. Troubleshooting tree: symptom → check → fix, built from real incidents in the vault
   7. Acceptance results: accuracy and latency numbers with dates and test-set description
   8. Support and escalation (leave names for Rafi to fill — the only placeholders allowed)
4. Save Markdown into the report path. If the user asked for Word/PDF, also export with pandoc (`pandoc report.md -o handover.docx`) when pandoc is installed.
