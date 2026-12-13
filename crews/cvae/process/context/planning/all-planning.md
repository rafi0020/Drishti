# CV Agent Ecosystem — Planning Context

## Scope

Planning conventions, decision patterns, and known architectural constraints for this project.

**Read when:** Starting a new feature plan, making agent pipeline changes, or routing to vc-plan-agent.

---

## Plan Naming Convention

Plans use date-stamped naming: `[feature]_PLAN_[dd-mm-yy].md`

- General/cross-cutting plans → `process/general-plans/active/`
- Agent-specific plans → `process/features/agents/active/`
- Graph/orchestration plans → `process/features/graph/active/`
- Output generation plans → `process/features/generated-output/active/`

---

## Key Architectural Constraints

Any plan touching the agent pipeline **must** respect:

1. **Data-residency wall is non-negotiable.** Never route sensitive content to paid tiers. All code generation stays local.
2. **Execution gates stay off for train/deploy/live_monitor.** These are human-run commands. Do not add auto-execution logic.
3. **Agents escalate, they don't ask.** New agents must follow the `base.escalate()` contract. No direct user prompting from agent code.
4. **PRD is shared state, not a round-trip.** New agents read `state["prd"]` — they do not request the PM to re-explain requirements.
5. **Sign-off gates are at intake, architecture, and review.** Adding a new sign-off gate requires PM changes in `graph.py` and `config.SIGN_OFF_GATES`.

---

## Adding a New Agent — Checklist

When planning a new specialist agent:

- [ ] Define the phase name and insert position in `config.PHASE_ORDER`
- [ ] Add the node mapping in `graph.py` `NODE_FOR_PHASE`
- [ ] Create `agents/<name>.py` with the agent function signature matching existing specialists
- [ ] Export from `agents/__init__.py`
- [ ] Decide: does it produce `artifacts` or `sensitive_artifacts`? (code → sensitive)
- [ ] Decide: does it need a sign-off gate? (add to `config.SIGN_OFF_GATES` if yes)
- [ ] Add any new output files to `templates.py` file ownership map

---

## Current Feature Folders

| Feature | Folder | What goes there |
|---|---|---|
| Agent modules | `process/features/agents/` | Plans for adding/modifying specialist agents |
| LangGraph orchestration | `process/features/graph/` | Plans for phase ordering, gate logic, graph edges |
| Output generation | `process/features/generated-output/` | Plans for templates.py, tools.py, workspace structure |
