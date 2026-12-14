"""AI-F48 Observability component contract: rejecting seam only.

No production behaviour. ``TraceStore`` raises ``NotImplementedError`` from its named
seams so every behavioural oracle in the protected baseline fails with a meaningful
behaviour Red, never an import or fixture error.

Contract (see ``specs/observability/spec.md``): an in-memory, scope-bound store of
closed, versioned run/model/tool events with explicit known-or-unknown usage and cost,
idempotent identical replay, rejected conflicts and foreign events, authorized
query/summary and a deterministic canonical export. Native capture integration and any
backend follow the Runtime and Tool packages.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

NOT_IMPLEMENTED = "trace store is not implemented"

EVENT_FIELDS = frozenset(
    {
        "schema_version",
        "event_id",
        "run_id",
        "kind",
        "parent_id",
        "definition_digest",
        "elapsed_ms",
        "status",
        "error",
        "usage",
        "cost",
    }
)
KINDS = ("run", "model", "tool")
STATUSES = ("ok", "failed", "cancelled", "timed_out")
USAGE_FIELDS = frozenset({"input_tokens", "output_tokens", "source"})
COST_FIELDS = frozenset({"amount", "currency", "source"})
INGESTED = frozenset({"inserted", "unchanged"})
Scope = tuple[str, str]  # (application, owner): a trusted caller-supplied tuple


class TraceStore:
    """Rejecting seam for the scoped in-memory trace store."""

    def __init__(self, scope: Scope) -> None:
        raise NotImplementedError(NOT_IMPLEMENTED)

    def ingest(self, event: Mapping[str, Any], *, scope: Scope) -> str:
        raise NotImplementedError(NOT_IMPLEMENTED)

    def query(self, run_id: str, *, scope: Scope) -> list[dict[str, Any]]:
        raise NotImplementedError(NOT_IMPLEMENTED)

    def summarize(self, run_id: str, *, scope: Scope) -> dict[str, Any]:
        raise NotImplementedError(NOT_IMPLEMENTED)

    def export(self) -> str:
        raise NotImplementedError(NOT_IMPLEMENTED)
