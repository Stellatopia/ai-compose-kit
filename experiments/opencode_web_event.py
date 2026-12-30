"""Offline decoding of OpenCode MCP web tool receipts; no network, model or storage."""

from __future__ import annotations

import json

WEB_SEARCH_TOOL = "webSearchPrime_web_search_prime"
WEB_READER_TOOL = "webReader_webReader"
_SEARCH_FIELDS = ("title", "link", "content", "refer")
_EXPECTED_INPUT_KEYS = {
    WEB_SEARCH_TOOL: frozenset({"search_query"}),
    WEB_READER_TOOL: frozenset({"url"}),
}


def _exact_equal(left: object, right: object) -> bool:
    if type(left) is not type(right):
        return False
    if isinstance(left, dict):
        if left.keys() != right.keys():
            return False
        return all(_exact_equal(left[key], right[key]) for key in left)
    if isinstance(left, list):
        return len(left) == len(right) and all(_exact_equal(a, b) for a, b in zip(left, right, strict=True))
    return left == right


def _valid_expected_input(tool: str, expected_input: object) -> bool:
    if not isinstance(expected_input, dict):
        return False
    if frozenset(expected_input) != _EXPECTED_INPUT_KEYS[tool]:
        return False
    return all(isinstance(value, str) for value in expected_input.values())


def _decode_output(output: object) -> object:
    if not isinstance(output, str):
        return None
    try:
        first = json.loads(output)
    except (ValueError, RecursionError):
        return None
    if not isinstance(first, str):
        return None
    try:
        return json.loads(first)
    except (ValueError, RecursionError):
        return None


def _parse_search(payload: object) -> dict[str, object] | None:
    if not isinstance(payload, list):
        return None
    hits: list[dict[str, str]] = []
    for item in payload:
        if not isinstance(item, dict):
            return None
        hit: dict[str, str] = {}
        for field in _SEARCH_FIELDS:
            value = item.get(field)
            if not isinstance(value, str):
                return None
            hit[field] = value
        hits.append(hit)
    return {"kind": "search", "hits": hits}


def _parse_read(payload: object, expected_url: str) -> dict[str, object] | None:
    if not isinstance(payload, dict):
        return None
    url = payload.get("url")
    title = payload.get("title")
    content = payload.get("content")
    if not isinstance(url, str) or url != expected_url:
        return None
    if not isinstance(title, str):
        return None
    if not isinstance(content, str) or not content.strip():
        return None
    return {"kind": "read", "url": url, "title": title, "content": content}


def parse_event(event: object, expected_tool: object, expected_input: object) -> dict[str, object] | None:
    """Decode one completed OpenCode tool_use receipt, or return None when invalid."""
    if not isinstance(event, dict) or event.get("type") != "tool_use":
        return None
    part = event.get("part")
    if not isinstance(part, dict):
        return None
    tool = part.get("tool")
    if not isinstance(tool, str) or tool not in _EXPECTED_INPUT_KEYS:
        return None
    if not isinstance(expected_tool, str) or tool != expected_tool:
        return None
    if not _valid_expected_input(tool, expected_input):
        return None
    state = part.get("state")
    if not isinstance(state, dict) or state.get("status") != "completed":
        return None
    actual_input = state.get("input")
    if not isinstance(actual_input, dict) or not _exact_equal(actual_input, expected_input):
        return None
    payload = _decode_output(state.get("output"))
    if payload is None:
        return None
    if tool == WEB_SEARCH_TOOL:
        return _parse_search(payload)
    return _parse_read(payload, expected_input["url"])
