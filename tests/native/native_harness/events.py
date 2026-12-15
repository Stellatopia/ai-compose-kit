"""Normalization of captured native JSONL into the driver's admission/terminal observation form.

The grammar (which key carries the session id, which event types mark a terminal outcome, where
the result text, the tool name/status and the natively measured usage live) is an operator-recorded
required input: the sources do not fix the exact OpenCode 2.5.0 event grammar, so this module
labels no invented native event and treats anything it cannot read as unparseable.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any

from native_harness.profile import Grammar


@dataclass(frozen=True)
class NormalizedEvents:
    line_count: int
    unparseable_lines: int
    event_session_ids: tuple[str, ...]
    terminal: str | None
    output: str
    usage: dict[str, Any] | None
    tool_events: tuple[dict[str, Any], ...]
    event_counts: dict[str, int]


def dig(value: Any, path: tuple[str, ...]) -> Any:
    for key in path:
        if not isinstance(value, dict) or key not in value:
            return None
        value = value[key]
    return value


def measured_ints(value: Any) -> dict[str, Any] | None:
    """Only integer leaves are natively measured values; any other shape yields None."""
    if not isinstance(value, dict) or not value:
        return None
    result: dict[str, Any] = {}
    for key, item in value.items():
        if isinstance(item, bool):
            return None
        if isinstance(item, dict):
            nested = measured_ints(item)
            if nested is None:
                return None
            result[str(key)] = nested
        elif isinstance(item, int):
            result[str(key)] = item
        else:
            return None
    return result


def normalize(stdout_text: str, grammar: Grammar) -> NormalizedEvents:
    terminals = dict(grammar.terminal_types)
    session_ids: list[str] = []
    output: list[str] = []
    tools: list[dict[str, Any]] = []
    counts: dict[str, int] = {}
    terminal = None
    usage = None
    unparseable = 0
    lines = 0
    for raw in stdout_text.splitlines():
        if not raw.strip():
            continue
        lines += 1
        try:
            event = json.loads(raw)
        except ValueError:
            unparseable += 1
            continue
        if not isinstance(event, dict):
            unparseable += 1
            continue
        kind = dig(event, grammar.type_path)
        kind = kind if isinstance(kind, str) else ""
        counts[kind] = counts.get(kind, 0) + 1
        session = dig(event, grammar.session_id_path)
        if isinstance(session, str) and session and session not in session_ids:
            session_ids.append(session)
        if kind == grammar.text_event_type:
            text = dig(event, grammar.text_path)
            if isinstance(text, str):
                output.append(text)
        elif kind == grammar.tool_event_type:
            tools.append(
                {
                    "type": kind,
                    "tool": dig(event, grammar.tool_name_path),
                    "status": dig(event, grammar.tool_status_path),
                }
            )
        elif kind in terminals:
            terminal = terminals[kind]
            usage = measured_ints(dig(event, grammar.usage_path))
    output_text = "".join(output)
    if terminal is None and unparseable:
        terminal = "unparseable"
    return NormalizedEvents(
        line_count=lines,
        unparseable_lines=unparseable,
        event_session_ids=tuple(session_ids),
        terminal=terminal,
        output=output_text,
        usage=None if usage is None else {"source": ".".join(grammar.usage_path), "tokens": usage},
        tool_events=tuple(tools),
        event_counts=counts,
    )
