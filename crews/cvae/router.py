"""
router.py — the single chokepoint for all model calls.

complete()/embed() are the ONLY way agents reach a model. A route names a
provider (cli | ollama | gateway, see config.py). Three guarantees:

  1. The data-residency wall: sensitive=True never reaches an external provider
     (cli, gateway) unless config.ALLOW_SENSITIVE_EXTERNAL is set. It is rerouted
     to config.SENSITIVE_ROUTE (a local model by default).
  2. Degrade, don't crash: if a provider fails, complete() returns a stub that
     every agent already treats as "use your deterministic default", and the
     call is recorded as degraded so the UI can say so.
  3. Observability: every call is reported to the run's observer (which agent,
     which task class, which provider/model, sensitive or not, latency, ok).
"""

from __future__ import annotations

import contextvars
import json
import re
import subprocess
import time

import config
from tracing import traced

# (observer, agent_key) for the node currently executing; set by graph.py.
CURRENT: contextvars.ContextVar = contextvars.ContextVar("cvae_current", default=None)


class DataResidencyViolation(RuntimeError):
    pass


def _resolve(task_class: str, sensitive: bool) -> dict:
    route = config.MODEL_ROUTES.get(task_class)
    if route is None:
        raise KeyError(f"Unknown task_class '{task_class}'.")
    route = dict(route)
    route.setdefault("provider", "gateway")
    # legacy routes used {"tier": "paid"|"local"}
    if "tier" in route and route["provider"] == "gateway" and route["tier"] == "local":
        route["provider"] = "ollama"
    if sensitive and route["provider"] in config.EXTERNAL_PROVIDERS and not config.ALLOW_SENSITIVE_EXTERNAL:
        fb = dict(config.SENSITIVE_ROUTE)
        if fb.get("provider") in config.EXTERNAL_PROVIDERS:
            raise DataResidencyViolation(
                f"sensitive '{task_class}' call would leave the machine via {fb.get('provider')}; "
                "set crew.sensitive to a local provider or allow_sensitive_external: true")
        fb["rerouted_from"] = route.get("provider")
        return fb
    return route


def describe(route: dict) -> str:
    p = route.get("provider")
    if p == "cli":
        return f"cli:{route.get('agent', '?')}" + (f"/{route['model']}" if route.get("model") else "")
    return f"{p}:{route.get('model') or '?'}"


def _record(task_class: str, route: dict, sensitive: bool, t0: float, ok: bool, err: str | None) -> None:
    cur = CURRENT.get()
    if not cur:
        return
    observer, agent = cur
    try:
        observer.on_call({"agent": agent, "task_class": task_class, "route": describe(route),
                          "provider": route.get("provider"), "sensitive": sensitive,
                          "rerouted": bool(route.get("rerouted_from")), "ms": int((time.time() - t0) * 1000),
                          "ok": ok, "dry_run": config.DRY_RUN, "error": err})
    except Exception:
        pass


@traced("cvae.complete")
def complete(task_class, messages, *, sensitive=False, response_is_json=False) -> str:
    route = _resolve(task_class, sensitive)
    t0 = time.time()
    if config.DRY_RUN:
        out = _stub(task_class, route, response_is_json)
        _record(task_class, route, sensitive, t0, True, None)
        return out
    try:
        out = _live(route, messages, response_is_json)
        _record(task_class, route, sensitive, t0, True, None)
        return out
    except Exception as exc:  # degrade to the agents' deterministic defaults
        _record(task_class, route, sensitive, t0, False, f"{type(exc).__name__}: {str(exc)[:240]}")
        if response_is_json:
            return json.dumps({"_stub": True, "_degraded": True, "error": type(exc).__name__})
        return ""


def embed(texts: list[str], *, sensitive: bool = True) -> list[list[float]]:
    route = _resolve("embedding", sensitive)
    if config.DRY_RUN:
        return [[float((hash(t) >> i) & 1) for i in range(16)] for t in texts]
    import httpx
    if route["provider"] == "ollama":
        r = httpx.post(f"{config.OLLAMA_URL}/api/embed", json={"model": route["model"], "input": texts}, timeout=120)
        r.raise_for_status()
        return r.json()["embeddings"]
    if route["provider"] == "gateway":
        r = httpx.post(f"{_gw_base()}/embeddings", headers=_gw_headers(),
                       json={"model": route["model"], "input": texts}, timeout=120)
        r.raise_for_status()
        return [d["embedding"] for d in r.json()["data"]]
    raise ValueError(f"provider {route['provider']} cannot embed")


# --------------------------------------------------------------------------- #
# Providers
# --------------------------------------------------------------------------- #
def _live(route: dict, messages: list[dict], response_is_json: bool) -> str:
    p = route["provider"]
    if p == "cli":
        return _cli(route, messages, response_is_json)
    if p == "ollama":
        return _ollama(route, messages, response_is_json)
    if p == "gateway":
        return _gateway(route, messages, response_is_json)
    raise ValueError(f"unknown provider {p}")


def _flatten(messages: list[dict], response_is_json: bool) -> str:
    parts = []
    for m in messages:
        role = m.get("role", "user")
        parts.append(("Instructions:\n" if role == "system" else "Input:\n") + str(m.get("content", "")))
    if response_is_json:
        parts.append("Reply with the JSON object only. No prose, no code fences.")
    parts.append("Answer directly from the text above. Do not use tools or read files.")
    return "\n\n".join(parts)


def _cli(route: dict, messages: list[dict], response_is_json: bool) -> str:
    agent = route.get("agent", "claude")
    tmpl = config.CLI_COMMANDS.get(agent)
    if not tmpl:
        raise ValueError(f"no CLI command configured for agent '{agent}'")
    prompt = _flatten(messages, response_is_json)
    if len(prompt.encode()) > 120_000:
        raise ValueError(f"prompt is {len(prompt.encode()) // 1024} KB; a single CLI argument is capped at 128 KB on Linux")
    cmd = [str(x).replace("{prompt}", prompt).replace("{model}", route.get("model") or "") for x in tmpl]
    cmd = [c for i, c in enumerate(cmd) if not (c == "" and i > 0 and cmd[i - 1] in ("--model", "-m"))]
    cmd = [c for i, c in enumerate(cmd) if not (c in ("--model", "-m") and (i + 1 >= len(cmd) or cmd[i + 1] == ""))]
    p = subprocess.run(cmd, capture_output=True, text=True, timeout=config.CLI_TIMEOUT_S, stdin=subprocess.DEVNULL)
    if p.returncode != 0:
        raise RuntimeError(f"{cmd[0]} exit {p.returncode}: {(p.stderr or p.stdout)[-300:]}")
    out = p.stdout.strip()
    try:  # claude --output-format json → {"type":"result","result":...}
        obj = json.loads(out)
        if isinstance(obj, dict) and "result" in obj:
            if obj.get("is_error"):
                raise RuntimeError(str(obj.get("result"))[:300])
            return str(obj["result"])
    except json.JSONDecodeError:
        pass
    return out


def _ollama(route: dict, messages: list[dict], response_is_json: bool) -> str:
    import httpx
    payload = {"model": route["model"], "messages": messages, "stream": False,
               "options": {"temperature": 0.2 if response_is_json else 0.4}, "keep_alive": "30m"}
    if response_is_json:
        payload["format"] = "json"
    r = httpx.post(f"{config.OLLAMA_URL}/api/chat", json=payload, timeout=config.CLI_TIMEOUT_S)
    r.raise_for_status()
    return r.json()["message"]["content"] or ""


def _gw_base() -> str:
    if not config.GATEWAY_API_BASE:
        raise RuntimeError("gateway provider selected but CVAE_GATEWAY_BASE is not set")
    return config.GATEWAY_API_BASE.rstrip("/")


def _gw_headers() -> dict:
    if not config.GATEWAY_API_KEY:
        raise RuntimeError("gateway provider selected but the key env var is empty")
    return {"Authorization": f"Bearer {config.GATEWAY_API_KEY}"}


def _gateway(route: dict, messages: list[dict], response_is_json: bool) -> str:
    import httpx
    model = route["model"]
    body = {"model": model, "messages": messages}
    # Newer Anthropic models on some gateways reject `temperature`.
    if not any(tag in model for tag in ("opus-4", "sonnet-4", "haiku-4")):
        body["temperature"] = 0.2 if response_is_json else 0.4
    r = httpx.post(f"{_gw_base()}/chat/completions", headers=_gw_headers(), json=body, timeout=config.CLI_TIMEOUT_S)
    r.raise_for_status()
    return r.json()["choices"][0]["message"]["content"] or ""


# --------------------------------------------------------------------------- #
def parse_json(raw: str) -> dict | None:
    """Robustly extract a JSON object from a model response that may be wrapped
    in ```json fences or have prose around it. Returns None on failure."""
    if not raw:
        return None
    text = raw.strip()
    fence = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", text, re.DOTALL)
    if fence:
        text = fence.group(1)
    try:
        return json.loads(text)
    except Exception:
        pass
    start, end = text.find("{"), text.rfind("}")
    if start != -1 and end > start:
        try:
            return json.loads(text[start:end + 1])
        except Exception:
            return None
    return None


def _stub(task_class, route, response_is_json):
    tag = f"[DRY_RUN {describe(route)}]"
    if response_is_json:
        return json.dumps({"_stub": True, "task_class": task_class, "via": tag})
    return f"{tag} stub output for task_class={task_class}"
