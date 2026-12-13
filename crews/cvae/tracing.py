"""
tracing.py — optional LangSmith tracing for the crew's model calls. OFF by default.

It turns on only when ALL of these hold:
  * LANGSMITH_TRACING=true and LANGSMITH_API_KEY are set in the environment,
  * the `langsmith` package is installed (pip install -r requirements-tracing.txt),
  * they were set BEFORE the crew process started (the decision is made at import time).
Otherwise `traced` returns the function untouched: zero overhead, no network, no new dependency.

LangSmith is an external service, so the data-residency wall in router.py applies here too:
  * By default only metadata is sent (task class, route flags, message count, character counts,
    latency, errors). Prompts and model output are never uploaded.
  * DRISHTI_TRACE_CONTENT=1 also uploads prompts (never for sensitive=True calls). Output text is never uploaded.
"""
from __future__ import annotations

import os


def _truthy(name: str) -> bool:
    return os.getenv(name, "").strip().lower() in ("1", "true", "yes", "on")


def enabled() -> bool:
    return _truthy("LANGSMITH_TRACING") and bool(os.getenv("LANGSMITH_API_KEY"))


def _scrub_inputs(inputs: dict) -> dict:
    messages = inputs.get("messages") or []
    meta = {
        "task_class": inputs.get("task_class"),
        "sensitive": bool(inputs.get("sensitive")),
        "response_is_json": bool(inputs.get("response_is_json")),
        "n_messages": len(messages),
        "input_chars": sum(len(str(m.get("content", ""))) for m in messages if isinstance(m, dict)),
    }
    if _truthy("DRISHTI_TRACE_CONTENT") and not meta["sensitive"]:
        meta["messages"] = messages
    return meta


def _scrub_outputs(outputs: dict) -> dict:
    # Output text is never uploaded (the sensitive flag is not visible here); only its size.
    out = outputs.get("output") if isinstance(outputs, dict) else outputs
    return {"output_chars": len(out) if isinstance(out, str) else None}


def traced(name: str, run_type: str = "llm"):
    """Decorator: trace `fn` in LangSmith when enabled(), else return it unchanged."""
    def deco(fn):
        if not enabled():
            return fn
        try:
            from langsmith import traceable
        except ImportError:
            return fn
        return traceable(name=name, run_type=run_type,
                         process_inputs=_scrub_inputs, process_outputs=_scrub_outputs)(fn)
    return deco
