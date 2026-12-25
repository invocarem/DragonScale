"""Tool-call trace parser for DragonScale.

Parses session output (jcode --json / opencode --format json) into
tool-call events. Lenient: walks nested JSON for tool-shaped records,
falls back to regex scanning of known tool names.

Diagnostic only — the trace is the report card, never the score.
"""

from __future__ import annotations

import json
import re
from collections import Counter

TOOL_TYPES = {"tool_use", "tool_call", "function_call", "tool"}
NAME_KEYS = ("name", "tool_name", "function", "tool")
INPUT_KEYS = ("input", "arguments", "args")
OUTPUT_KEYS = ("output", "result", "content", "response")
KNOWN_TOOLS = [
    "read_file", "write_file", "edit_file", "bash", "terminal", "execute",
    "grep", "rg", "find", "git", "python3", "python", "pytest", "ls", "cat",
    "mkdir", "mv", "cp", "rm", "cd", "chmod", "curl", "pip",
]


def _is_tool_call(node: dict) -> bool:
    t = str(node.get("type", "")).lower()
    if t in TOOL_TYPES:
        return True
    # shape heuristic: has a name-ish key AND an input-ish key
    has_name = any(k in node for k in NAME_KEYS)
    has_input = any(k in node for k in INPUT_KEYS)
    return bool(has_name and has_input and ("tool" in t or "call" in t or "function" in t))


def _normalize(node: dict) -> dict:
    """Normalize a tool-call dict from either harness shape.

    jcode:    {"type":"tool_use","name":...,"input":...,"output":...,"is_error":bool}
    opencode: {"type":"tool_use","part":{"type":"tool","tool":"read",
               "state":{"status":"completed|error","input":...,"output":...}}}
    """
    part = node.get("part") if isinstance(node.get("part"), dict) else None
    if part is not None:
        state = part.get("state") if isinstance(part.get("state"), dict) else {}
        tool = part.get("tool") or node.get("name")
        inp = state.get("input") or part.get("input") or node.get("input")
        out = state.get("output") or part.get("output") or node.get("output")
        err = state.get("status") in ("error", "cancelled") or bool(part.get("is_error"))
        return {"tool": str(tool) if tool is not None else "?",
                "input": inp, "output": out, "is_error": bool(err)}
    tool = next((node[k] for k in NAME_KEYS if k in node), None)
    inp = next((node[k] for k in INPUT_KEYS if k in node), None)
    out = next((node[k] for k in OUTPUT_KEYS if k in node), None)
    err = node.get("is_error", False) or node.get("error", False)
    if isinstance(err, dict):
        err = bool(err)
    return {"tool": str(tool) if tool is not None else "?", "input": inp,
            "output": out, "is_error": bool(err)}


def _walk(node, events: list):
    if isinstance(node, dict):
        # opencode shape: outer event carries the whole part; count once.
        if node.get("type") in TOOL_TYPES and isinstance(node.get("part"), dict):
            events.append(_normalize(node))
            for v in node.values():
                if v is node.get("part"):
                    continue
                _walk(v, events)
            return
        if _is_tool_call(node):
            events.append(_normalize(node))
        for v in node.values():
            _walk(v, events)
    elif isinstance(node, list):
        for v in node:
            _walk(v, events)


def extract_events(text: str) -> list:
    events: list = []
    for line in text.splitlines():
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            obj = json.loads(line)
        except Exception:  # noqa: BLE001
            continue
        _walk(obj, events)
    if not events:
        try:
            _walk(json.loads(text), events)
        except Exception:  # noqa: BLE001
            pass
    return events


def _count(value):
    return type(value) is int and value >= 0


def _extract_tokens(text: str):
    """Collect usage dicts at any depth; return the LAST seen (final usage).

    Handles both flat (`{"type":"usage","prompt_tokens":N,...}`) and nested
    (`{"usage": {"prompt_tokens": N, ...}}`) JSON shapes.
    """
    found = []

    def walk(node):
        if isinstance(node, dict):
            prompt = node.get("prompt_tokens", node.get("input_tokens"))
            completion = node.get("completion_tokens", node.get("output_tokens"))
            if _count(prompt):
                found.append({"in": prompt, "out": completion if _count(completion) else None})
            for v in node.values():
                walk(v)
        elif isinstance(node, list):
            for v in node:
                walk(v)

    for line in text.splitlines():
        if "prompt_tokens" not in line and "input_tokens" not in line:
            continue
        try:
            obj = json.loads(line)
        except Exception:  # noqa: BLE001
            continue
        walk(obj)
    return found[-1] if found else None


def _regex_fallback(text: str):
    counts = Counter()
    for tool in KNOWN_TOOLS:
        counts[tool] = len(re.findall(rf"\b{tool}\b", text))
    return {k: v for k, v in counts.items() if v > 0}


def _opencode_steps(text):
    for line in text.splitlines():
        if "step_finish" not in line:
            continue
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if not isinstance(event, dict) or event.get("type") != "step_finish":
            continue
        part = event.get("part")
        usage = part.get("tokens") if isinstance(part, dict) else None
        if not isinstance(usage, dict):
            continue
        cache = usage.get("cache") or {}
        if not isinstance(cache, dict):
            continue
        inputs = [usage.get("input"), cache.get("read", 0), cache.get("write", 0)]
        outputs = [usage.get("output"), usage.get("reasoning", 0)]
        if all(_count(n) for n in inputs + outputs):
            yield sum(inputs), sum(outputs)


def summarize(text: str, stderr: str = "", runner: str | None = None) -> dict:
    if runner == "foo-ai":
        # Foo prefixes each skill's usage line with its bracketed name.
        # The name pattern mirrors the skill-name grammar documented in
        # scenarios/foo-from-docs/fixture/docs/skills.md.
        steps = [(int(a), int(b)) for a, b in re.findall(
            r"^(?:\[[a-z][a-z0-9]*(?:-[a-z0-9]+)*\] )?context "
            r"[^\r\n]*?usage total (\d+) (\d+)\b", stderr, re.MULTILINE)]
    else:
        steps = list(_opencode_steps(text))
    if steps:
        tokens = {"in": sum(a for a, _ in steps), "out": sum(b for _, b in steps)}
        scope = "1 reported step" if len(steps) == 1 else f"{len(steps)} reported steps"
    else:
        tokens = _extract_tokens(text) or _extract_tokens(stderr)
        scope = "last usage record" if tokens else None
    total = tokens["in"] + tokens["out"] if tokens and tokens["out"] is not None else None
    usage = {"tokens": tokens, "token_scope": scope, "total_tokens": total}
    events = extract_events(text)
    if events:
        calls = Counter()
        fails = Counter()
        for e in events:
            calls[e["tool"]] += 1
            if e["is_error"]:
                fails[e["tool"]] += 1
        return {
            "parser": "structured",
            "total_calls": len(events),
            "calls_by_tool": dict(calls),
            "failures_by_tool": dict(fails),
            **usage,
        }
    return {
        "parser": "regex",
        "total_calls": None,
        "calls_by_tool": _regex_fallback(text),
        "failures_by_tool": {},
        **usage,
    }
