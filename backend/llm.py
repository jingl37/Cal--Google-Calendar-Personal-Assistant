"""Meta Muse client: chat completions, retries, and the agent's tool loop.

Meta's Model API is OpenAI-compatible, so this uses the OpenAI SDK pointed
at api.meta.ai. Every model name and the endpoint come from .env, so trying
another Muse model needs no code change.
"""

import inspect
import json
import os
import re
import time
import typing

from openai import APIConnectionError, APIStatusError, OpenAI

import config  # noqa: F401  (loads .env)

api_key = os.getenv("MUSE_API_KEY") or os.getenv("MODEL_API_KEY")
if not api_key:
    raise ValueError("MUSE_API_KEY not found — add it to the root .env file")

BASE_URL = os.getenv("MUSE_BASE_URL", "https://api.meta.ai/v1")
# Spark handles tool calling and reads images (schedule screenshots).
MODEL = os.getenv("MUSE_MODEL", "muse-spark-1.3")
# Cheaper model for small side jobs such as pulling facts out of a message,
# and the fallback when the main model is overloaded.
LIGHT_MODEL = os.getenv("MUSE_LIGHT_MODEL", "muse-ember-1.1")
# Spark always reasons. Low effort keeps chat replies quick; raise it in .env
# if plans come back too shallow.
REASONING_EFFORT = os.getenv("MUSE_REASONING_EFFORT", "low")
MODEL_CHAIN = list(dict.fromkeys([MODEL, LIGHT_MODEL]))
MAX_TOOL_ROUNDS = 30  # a whole syllabus, even when the model adds one thing at a time

client = OpenAI(api_key=api_key, base_url=BASE_URL, timeout=90, max_retries=0)


class ModelUnavailable(Exception):
    """Every model in the chain was overloaded or rate limited."""


def complete(messages: list[dict], *, tools: list[dict] | None = None, models: list[str] | None = None,
             attempts: int = 2, delay: float = 1.5, temperature: float | None = None):
    """One chat completion, retrying overload and then falling back a model.

    429 (rate limit) and 5xx are transient but can last minutes, so after a
    brief retry the next model in the chain gets the request. Only this one
    call is retried, never a whole agent turn, so a tool never runs twice.
    """
    last = None
    for model in models or MODEL_CHAIN:
        for attempt in range(attempts):
            try:
                kwargs = {"model": model, "messages": messages, "reasoning_effort": REASONING_EFFORT}
                if tools:
                    kwargs["tools"] = tools
                if temperature is not None:
                    kwargs["temperature"] = temperature
                return client.chat.completions.create(**kwargs).choices[0].message
            except APIStatusError as exc:
                if exc.status_code not in (429, 500, 502, 503, 504, 404):
                    raise
                last = exc
                if exc.status_code == 404:  # model not offered to this key; try the next one
                    break
            except APIConnectionError as exc:
                last = exc
            if attempt < attempts - 1:
                time.sleep(delay * (attempt + 1))
    raise ModelUnavailable(str(last))


def clean_json(text):
    """Handle a model response whether it is plain JSON or wrapped in a code block."""
    text = text.strip()
    if text.startswith("```"):
        text = text.split("\n", 1)[1].rsplit("```", 1)[0]
    return json.loads(text)


# ---------------------------------------------------------------------------
# Tools: Python functions described to the model as JSON Schema
# ---------------------------------------------------------------------------

_JSON_TYPES = {str: "string", int: "integer", float: "number", bool: "boolean", dict: "object", list: "array"}


def _schema_for(annotation) -> dict:
    origin = typing.get_origin(annotation)
    if origin in (typing.Union, getattr(__import__("types"), "UnionType", None)):
        options = [a for a in typing.get_args(annotation) if a is not type(None)]
        return _schema_for(options[0]) if options else {"type": "string"}
    if origin is list:
        (item,) = typing.get_args(annotation) or (str,)
        return {"type": "array", "items": _schema_for(item)}
    if origin is dict or annotation is dict:
        return {"type": "object"}
    return {"type": _JSON_TYPES.get(annotation, "string")}


def _arg_docs(doc: str) -> tuple[str, dict[str, str]]:
    """Split a Google-style docstring into a summary and per-argument text."""
    summary, _, rest = doc.partition("Args:")
    described, current = {}, None
    for line in rest.splitlines():
        match = re.match(r"\s{4,}(\w+):\s*(.*)", line)
        if match and len(line) - len(line.lstrip()) <= 8:
            current = match.group(1)
            described[current] = match.group(2).strip()
        elif current and line.strip():
            described[current] += " " + line.strip()
    return " ".join(summary.split()), described


def function_tool(fn) -> dict:
    """Describe a Python function as an OpenAI-style function tool."""
    summary, described = _arg_docs(inspect.getdoc(fn) or fn.__name__)
    hints = typing.get_type_hints(fn)
    properties, required = {}, []
    for name, parameter in inspect.signature(fn).parameters.items():
        schema = _schema_for(hints.get(name, str))
        if name in described:
            schema["description"] = described[name]
        properties[name] = schema
        if parameter.default is inspect.Parameter.empty:
            required.append(name)
    return {"type": "function", "function": {
        "name": fn.__name__, "description": summary,
        "parameters": {"type": "object", "properties": properties, "required": required},
    }}


def run_agent(system: str, user_message: str, tools: list, images: list[str] | None = None) -> str:
    """Let the model call tools until it has an answer for the user.

    `images` are data URLs shown along with the message. Only the main model
    reads images, so such a turn has no fallback model.
    """
    by_name = {fn.__name__: fn for fn in tools}
    schemas = [function_tool(fn) for fn in tools]
    content = [*({"type": "image_url", "image_url": {"url": url}} for url in images), {"type": "text", "text": user_message}] if images else user_message
    messages: list[dict] = [{"role": "system", "content": system}, {"role": "user", "content": content}]
    for _ in range(MAX_TOOL_ROUNDS):
        message = complete(messages, tools=schemas, models=[MODEL] if images else None)
        calls = message.tool_calls or []
        if not calls:
            return (message.content or "").strip()
        messages.append({
            "role": "assistant",
            "content": message.content or "",
            "tool_calls": [{"id": c.id, "type": "function",
                            "function": {"name": c.function.name, "arguments": c.function.arguments}} for c in calls],
        })
        for call in calls:
            messages.append({"role": "tool", "tool_call_id": call.id, "content": _run_tool(by_name, call)})
    return "I got a bit tangled up there. Could you say that again, maybe more simply?"


def _run_tool(by_name: dict, call) -> str:
    fn = by_name.get(call.function.name)
    if not fn:
        return json.dumps({"error": f"Unknown tool {call.function.name}"})
    try:
        arguments = json.loads(call.function.arguments or "{}")
        result = fn(**arguments)
    except (TypeError, ValueError) as exc:
        return json.dumps({"error": f"Bad arguments: {exc}"})
    return result if isinstance(result, str) else json.dumps(result, default=str)
