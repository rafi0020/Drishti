"""
graph.py — the orchestration graph.

PM supervises GATES and ESCALATIONS only. Specialists run along happy-path
edges and read the PRD from shared state. Human-in-the-loop via interrupt() at
sign-off gates and whenever the PM has queued questions.

  START -> intake -> human -> gate
  gate --(questions)--> human
  gate --(clear)--> <next specialist by completed phase>
  <specialist> -> gate
  gate --(no phases left)--> END
"""

from __future__ import annotations

from langgraph.checkpoint.memory import MemorySaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt

import config
import router
from agents import (code_generation, cv_architect, data_engineer,
                    mlops_engineer, pm_gate, pm_intake, reviewer, sre,
                    dataset_curator, optimizer, test_gen, doc_gen)
from state import ProjectState

NODE_FOR_PHASE = {
    "architecture": "architect", "data": "data",
    "curation": "curation",
    "mlops": "mlops",
    "codegen": "codegen",
    "optimize": "optimize",
    "review": "review",
    "testing": "testgen",
    "documentation": "docgen",
    "monitor": "sre",
}


def _next_specialist(completed_phase: str) -> str:
    order = config.PHASE_ORDER
    for phase in order[order.index(completed_phase) + 1:]:
        if phase in NODE_FOR_PHASE:
            return NODE_FOR_PHASE[phase]
    return END


def human_node(state: ProjectState) -> dict:
    reply = interrupt({"questions": state.get("pending_user_questions", []),
                       "phase": state["phase"]})
    return {"user_input": reply or "", "pending_user_questions": []}


def gate_node(state: ProjectState) -> dict:
    delta = pm_gate(state)
    phase = state["phase"]
    already = set(state.get("signed_off", []))
    if (phase in config.SIGN_OFF_GATES and phase not in already
            and not delta.get("pending_user_questions")):
        delta["pending_user_questions"] = [
            f"Sign-off: approve the {phase} stage and proceed? "
            f"(reply 'approve' or describe changes)"]
        delta["signed_off"] = list(already | {phase})
    return delta


def route_from_gate(state: ProjectState) -> str:
    if state.get("pending_user_questions"):
        return "human"
    return _next_specialist(state["phase"])


# graph node -> the agent that owns it (the gate is the PM's supervision step)
AGENT_FOR_NODE = {
    "intake": "product_manager", "gate": "product_manager", "architect": "cv_architect",
    "data": "data_engineer", "curation": "dataset_curator", "mlops": "mlops_engineer",
    "codegen": "code_generation", "optimize": "optimizer", "review": "reviewer",
    "testgen": "test_gen", "sre": "sre", "docgen": "doc_gen",
}


def _observed(node: str, fn, observer):
    """Wrap a node so an observer sees start/end/error and every model call the
    node makes is attributed to its agent (via router.CURRENT)."""
    if observer is None:
        return fn
    agent = AGENT_FOR_NODE.get(node, node)

    def run(state: ProjectState) -> dict:
        observer.node_start(node, agent, state)
        token = router.CURRENT.set((observer, agent))
        try:
            delta = fn(state)
        except Exception as exc:
            observer.node_error(node, agent, exc)
            raise
        finally:
            router.CURRENT.reset(token)
        observer.node_end(node, agent, delta or {})
        return delta
    run.__name__ = getattr(fn, "__name__", node)
    return run


def build_graph(observer=None, checkpointer=None):
    g = StateGraph(ProjectState)
    nodes = {"intake": pm_intake, "gate": gate_node, "architect": cv_architect,
             "data": data_engineer, "mlops": mlops_engineer, "codegen": code_generation,
             "review": reviewer, "sre": sre, "curation": dataset_curator,
             "optimize": optimizer, "testgen": test_gen, "docgen": doc_gen}
    for name, fn in nodes.items():
        g.add_node(name, _observed(name, fn, observer))
    g.add_node("human", human_node)   # interrupts; never wrapped

    g.add_edge(START, "intake")
    g.add_edge("intake", "human")
    g.add_edge("human", "gate")
    g.add_conditional_edges("gate", route_from_gate,
        {"human": "human", "architect": "architect", "data": "data",
         "curation": "curation", "mlops": "mlops", "codegen": "codegen",
         "optimize": "optimize", "review": "review", "testgen": "testgen",
         "sre": "sre", "docgen": "docgen", END: END})
    for node in ("architect", "data", "curation", "mlops", "codegen",
                 "optimize", "review", "testgen", "sre", "docgen"):
        g.add_edge(node, "gate")
    return g.compile(checkpointer=checkpointer or MemorySaver())
