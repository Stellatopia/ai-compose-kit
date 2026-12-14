"""AI-F31 Context Engineering Contract component contract: rejecting seam only.

No production behaviour. ``assemble_context`` raises ``NotImplementedError`` carrying
the named marker so every behavioural oracle in the protected baseline fails with a
meaningful behaviour Red, never an import or fixture error.

Contract (see ``specs/context-memory/spec.md``): the caller supplies authorized,
ordered context items and a trusted allowlist of source identities; the assembly
selects the longest prefix of eligible whole items that fits an explicit budget in an
explicit unit, never truncates, never fetches a source and never treats item content as
authority. Implementation follows applicable Design Ready.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

NOT_IMPLEMENTED = "context assembly is not implemented"

ITEM_FIELDS = frozenset({"id", "text", "source_ref", "scope"})
SOURCE_FIELDS = frozenset({"owner_system", "source_id", "version", "locator"})
DEFAULT_UNIT = "utf8_bytes"
SUPPORTED_UNITS = (DEFAULT_UNIT,)
DROP_UNAUTHORIZED = "UNAUTHORIZED"  # the item's source is not on the trusted allowlist
DROP_BUDGET = "BUDGET"  # at the first overrun; this and every later item


def assemble_context(
    items: Sequence[Mapping[str, Any]],
    *,
    authorized_sources: Sequence[tuple[str, str, int]],
    budget: int,
    unit: str = DEFAULT_UNIT,
) -> dict[str, Any]:
    """Rejecting seam for deterministic whole-item prefix selection."""
    raise NotImplementedError(NOT_IMPLEMENTED)
