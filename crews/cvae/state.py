"""
state.py — the shared graph state: the single source of truth.

Specialists READ prd from this state (not a round-trip). The PM owns/writes it.
escalations is a plain (replaceable) list drained by the gate each turn;
decisions_log is append-only for the audit trail.
"""

from __future__ import annotations

from operator import add
from typing import Annotated, Literal, TypedDict

Phase = Literal[
    "intake", "architecture", "data", "curation",
    "mlops", "codegen", "optimize", "review",
    "testing", "deploy", "documentation", "monitor", "done",
]


class Assumption(TypedDict):
    field: str
    value: str
    rationale: str
    confirmed: bool


class Escalation(TypedDict):
    from_agent: str
    kind: Literal["ambiguity", "metric_tradeoff", "conflict"]
    question: str
    affects_metric: str | None
    resolved: bool


class Decision(TypedDict):
    by_agent: str
    phase: str
    decision: str
    rationale: str


class PRD(TypedDict):
    problem_statement: str
    success_metrics: dict
    constraints: dict
    assumptions: list[Assumption]
    open_questions: list[str]
    confidence: float


class ProjectState(TypedDict):
    prd: PRD
    phase: Phase
    project_slug: str               # filesystem-safe project name

    # Wall: shareable design vs client-touching content.
    artifacts: dict
    sensitive_artifacts: dict

    escalations: list[Escalation]
    decisions_log: Annotated[list[Decision], add]
    blockers: list[dict]

    # Generation + execution results.
    workspace: str                  # path to the generated CV project
    generated_files: Annotated[list[str], add]
    exec_results: dict              # {"quality": ..., "benchmark": ...}

    pending_user_questions: list[str]
    user_input: str
    signed_off: list[str]


def _slug(text: str) -> str:
    import re
    s = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    return (s[:40] or "cv-project")


def new_state(problem_statement: str) -> ProjectState:
    import os
    import config
    slug = _slug(problem_statement)
    return ProjectState(
        prd=PRD(problem_statement=problem_statement, success_metrics={},
                constraints={}, assumptions=[], open_questions=[], confidence=0.0),
        phase="intake",
        project_slug=slug,
        artifacts={}, sensitive_artifacts={},
        escalations=[], decisions_log=[], blockers=[],
        workspace=os.path.join(config.WORKSPACE_ROOT, slug),
        generated_files=[], exec_results={},
        pending_user_questions=[], user_input=problem_statement, signed_off=[],
    )
