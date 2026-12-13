# Feature: graph/

## Scope

The LangGraph orchestration layer: `graph.py`, `state.py`, `main.py`, and `config.py`. Controls phase ordering, gate logic, human interrupts, and the checkpointer.

## Key Files

| File | Responsibility |
|---|---|
| `graph.py` | `build_graph()` — StateGraph wiring, nodes, edges, route_from_gate |
| `state.py` | `ProjectState` TypedDict — the single source of truth for all agent communication |
| `config.py` | `PHASE_ORDER`, `SIGN_OFF_GATES`, `MAX_QUESTIONS_PER_GATE`, `AUTO_APPROVE`, `EXECUTION` |
| `main.py` | CLI runner — `run(problem)` drives the interrupt loop |

## Phase Flow

```
START → intake → human → gate
gate --(questions)--> human
gate --(clear)--> <next specialist by completed phase>
<specialist> → gate
gate --(no phases left)--> END
```

**`_next_specialist(completed_phase)`** in `graph.py` resolves the next node by scanning `PHASE_ORDER` and `NODE_FOR_PHASE`. Adding a new phase requires updating both.

## Sign-off Gates

Sign-off gates are defined in `config.SIGN_OFF_GATES`: `{"intake", "architecture", "review"}`.

At a sign-off gate, the PM queues an approval question before the graph proceeds. Human reply of `"approve"` (or anything non-empty) clears the gate.

## Human-in-the-Loop

`interrupt()` from LangGraph pauses the graph and surfaces `pending_user_questions`. `main.py` handles the interrupt loop — resume with `Command(resume=user_reply)`. `CVAE_AUTO_APPROVE=1` auto-replies `"approve"` to all interrupts.

## State Design Principles

- `prd` (PRD TypedDict) — shared state owned by PM; specialists read it, never write it
- `artifacts` — shareable design outputs (architecture, data config, manifests)
- `sensitive_artifacts` — client-touching content (generated code); never routes to paid tier
- `escalations` — replaceable list drained by gate each turn
- `decisions_log` — append-only audit trail

## Checkpointer

Uses `MemorySaver` (in-memory). For persistent graph state across sessions, swap to a persistent LangGraph checkpointer (e.g., `SqliteSaver`).
