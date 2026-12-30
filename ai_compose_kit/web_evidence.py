"""Public single-shot web search evidence; no Reader, no retry, no storage.

The trusted host injects one transport (the receipt of exactly one OpenCode
search tool invocation) and one permission configuration. This module never
contacts a network itself, never trusts model-claimed text, and never returns
search summaries as page content.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass

WEB_EVIDENCE_VERSION = "0.1.0"
WEB_SEARCH_TOOL = "webSearchPrime_web_search_prime"
_SEARCH_FIELDS = ("title", "link", "content", "refer")

#: Phases kept stable for application consumption.
PHASE_PERMISSION = "permission"
PHASE_RECEIPT = "receipt"
PHASE_TRANSPORT = "transport"

ReceiptEvent = dict
Transport = Callable[[str, dict[str, str]], ReceiptEvent]


class WebSearchDenied(Exception):
    """Pre-flight rejection before any process, model or tool call."""


class ExtraToolRequestRejected(Exception):
    """A model tool request outside the single authorized search, rejected pre-dispatch."""


@dataclass(frozen=True)
class WebSearchPermission:
    """Trusted host configuration for one question's search allowance."""

    web_search_allowed: bool
    allowed_tools: frozenset[str]
    query: str
    #: Per-question single-use budget: set once when the one legal search is
    #: authorized (by ``web_search`` or an approved ``guard_tool_request``).
    #: No global memory, no cross-question cache; each fresh permission starts
    #: with one legal search.
    search_dispatched: bool = False

    def __post_init__(self) -> None:
        if not isinstance(self.web_search_allowed, bool):
            raise WebSearchDenied("web_search_allowed must be a boolean")
        if not isinstance(self.query, str) or not self.query.strip():
            raise WebSearchDenied("missing permitted public query")
        if isinstance(self.allowed_tools, (str, bytes)) or not isinstance(
            self.allowed_tools, (set, frozenset)
        ):
            raise WebSearchDenied("allowed_tools must be a set of tool names")
        if not all(isinstance(tool, str) for tool in self.allowed_tools):
            raise WebSearchDenied("allowed_tools must contain tool names")


@dataclass(frozen=True)
class WebSearchResult:
    """Structured evidence: candidates from the tool receipt only, no read pages."""

    ok: bool
    query: str
    candidates: tuple[dict[str, str], ...] = ()
    read_pages: tuple = ()
    search_calls: int = 0
    failure_phase: str | None = None


def _permission_grants_search(permission: WebSearchPermission) -> bool:
    """Whether this permission still carries its one legal search."""
    if not permission.web_search_allowed:
        return False
    if WEB_SEARCH_TOOL not in permission.allowed_tools:
        return False
    return not permission.search_dispatched


def guard_tool_request(permission: WebSearchPermission, tool: object, tool_input: object) -> None:
    """Validate one model tool request before the host dispatches it externally.

    Only the single authorized search for this question passes, exactly once:
    the first approved search consumes this permission's budget, so any second
    search request — even byte-identical — is rejected here before dispatch.
    Revoked permissions (flag off or tool not in the allowed set) are rejected
    too. Any reader, extra tool, extra parameter or off-permit query is also
    rejected. Approval for an unrelated question's permission is unaffected.
    """
    if not _permission_grants_search(permission):
        raise ExtraToolRequestRejected(
            "search not permitted: revoked, tool absent from allowed set, "
            "or this question's single search already dispatched"
        )
    if not isinstance(tool, str) or tool != WEB_SEARCH_TOOL:
        raise ExtraToolRequestRejected(f"tool not authorized: only {WEB_SEARCH_TOOL}")
    if tool_input != {"search_query": permission.query}:
        raise ExtraToolRequestRejected("tool input does not match permitted query")
    object.__setattr__(permission, "search_dispatched", True)


def _decode_output(output: object) -> object | None:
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


def _parse_search_receipt(event: object, query: str) -> list[dict[str, str]] | None:
    """Decode one completed search tool receipt; None when invalid or errored."""
    if not isinstance(event, dict) or event.get("type") != "tool_use":
        return None
    part = event.get("part")
    if not isinstance(part, dict) or part.get("tool") != WEB_SEARCH_TOOL:
        return None
    state = part.get("state")
    if not isinstance(state, dict) or state.get("status") != "completed":
        return None
    if state.get("error"):
        # A completed status with a non-empty error is a contradictory receipt;
        # the model-claimed success text is never trusted.
        return None
    if state.get("input") != {"search_query": query}:
        return None
    payload = _decode_output(state.get("output"))
    if not isinstance(payload, list):
        return None
    hits: list[dict[str, str]] = []
    for item in payload:
        if not isinstance(item, dict):
            return None
        if any(not isinstance(item.get(name), str) for name in _SEARCH_FIELDS):
            return None
        hits.append(
            {
                "title": item["title"],
                "link": item["link"],
                "summary": item["content"],
                "refer": item["refer"],
            }
        )
    return hits


def web_search(permission: WebSearchPermission, transport: Transport) -> WebSearchResult:
    """Run the one permitted search and return structured evidence.

    Fails closed on missing or revoked permission, and on a second dispatch
    for the same question, all before any external call (``search_calls=0``);
    and on any receipt that is not a successful tool event matching the
    permitted query. An empty candidate list from the tool is success; a bad
    receipt is failure.
    """
    if not permission.web_search_allowed or WEB_SEARCH_TOOL not in permission.allowed_tools:
        return WebSearchResult(ok=False, query=permission.query, failure_phase=PHASE_PERMISSION)
    try:
        guard_tool_request(permission, WEB_SEARCH_TOOL, {"search_query": permission.query})
    except ExtraToolRequestRejected:
        # The one legal search for this question was already dispatched;
        # reject the repeat pre-dispatch with zero external calls.
        return WebSearchResult(ok=False, query=permission.query, failure_phase=PHASE_PERMISSION)

    try:
        event = transport(WEB_SEARCH_TOOL, {"search_query": permission.query})
    except (OSError, TimeoutError):
        # Transport-level failure is visible, one call only, no retry.
        return WebSearchResult(
            ok=False, query=permission.query, search_calls=1, failure_phase=PHASE_TRANSPORT
        )
    hits = _parse_search_receipt(event, permission.query)
    if hits is None:
        return WebSearchResult(ok=False, query=permission.query, search_calls=1, failure_phase=PHASE_RECEIPT)
    return WebSearchResult(ok=True, query=permission.query, candidates=tuple(hits), search_calls=1)
