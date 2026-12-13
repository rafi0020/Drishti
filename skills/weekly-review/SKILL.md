---
name: weekly-review
description: End-of-week review across the vault — what shipped, what broke, which experiments ran and what they showed, open directives, fleet status trend — and a short plan for next week. Scheduled Thursday evening; also use for "weekly review", "what did I do this week".
metadata:
  agent: claude
  label: Weekly Review
  inputs: "optional: number of days (default 7)"
---

# Weekly review

1. Gather from the last 7 days (or the argument): `outputs/**` (all reports), `raw/conversations/*.md`, `raw/inbox/*`, `wiki/directives.md`, and `git log --since="7 days ago" --author="$(git config user.email)" --oneline` in every repo under the repos root.
2. Group by project, not by day. For each project: shipped/changed (commits plus deploy reports), incidents, experiments with their numbers, and open problems.
3. Pull the evidence-backed wins worth keeping for the CV/portfolio. Keep metrics, before/after numbers and deployment scale, and describe clients generically.
4. Model radar follow-through: list items marked `to-try` in `wiki/model-watchlist.md` older than 14 days. Recommend try or drop for each.
5. Plan next week: max 5 directives, ordered, each concrete and checkable. Rewrite `wiki/directives.md`: move checked items into `## Done (week of <date>)` at the bottom, keep unchecked items that still matter, and add the new ones under `## Today`.

Report: summary line · per-project sections · wins (CV-ready bullets) · stale radar items · next week's directives · stats (agent jobs run, hours, by agent — from the Drishti usage numbers in the dashboard API `GET http://127.0.0.1:8765/api/state` field `usage`).
