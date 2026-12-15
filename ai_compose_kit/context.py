"""AI-F31 Context Engineering Contract: deterministic whole-item prefix selection.

The caller supplies authorized, ordered context items and the trusted allowlist of source
identities. Selection visits items in order, takes whole items only, stops at the first
overrun, never truncates, never fetches a source and never treats item content as
authority. See ``specs/context-memory/spec.md`` (C-01..C-04).
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from .errors import DefinitionError

ITEM_FIELDS = frozenset({"id", "text", "source_ref", "scope"})
SOURCE_REQUIRED_FIELDS = frozenset({"owner_system", "source_id", "version"})
SOURCE_FIELDS = SOURCE_REQUIRED_FIELDS | {"locator"}
DEFAULT_UNIT = "utf8_bytes"
SUPPORTED_UNITS = (DEFAULT_UNIT,)
DROP_UNAUTHORIZED = "UNAUTHORIZED"  # the item's source is not on the trusted allowlist
DROP_BUDGET = "BUDGET"  # at the first overrun; this and every later item


def _nonblank_str(value: object) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _count(value: object) -> bool:
    """A strict nonnegative integer (``bool`` is not a count)."""
    return isinstance(value, int) and not isinstance(value, bool) and value >= 0


def _source_identity(source_ref: object) -> tuple[str, str, int] | None:
    """The ``(owner_system, source_id, version)`` identity, or ``None`` when malformed."""
    if not isinstance(source_ref, Mapping) or not SOURCE_REQUIRED_FIELDS <= set(source_ref) <= SOURCE_FIELDS:
        return None
    if not _nonblank_str(source_ref["owner_system"]) or not _nonblank_str(source_ref["source_id"]):
        return None
    version = source_ref["version"]
    if not _count(version) or version < 1:
        return None
    if "locator" in source_ref and not isinstance(source_ref["locator"], str):
        return None
    return (source_ref["owner_system"], source_ref["source_id"], version)


def _item_identity(item: object) -> tuple[str, tuple[str, str, int], int] | None:
    """``(id, source identity, UTF-8 byte size)`` of one well-formed item, else ``None``."""
    if not isinstance(item, Mapping) or set(item) != ITEM_FIELDS:
        return None
    identity = _source_identity(item["source_ref"])
    if identity is None or not _nonblank_str(item["id"]) or not _nonblank_str(item["scope"]):
        return None
    if not isinstance(item["text"], str):
        return None
    try:
        size = len(item["text"].encode("utf-8"))
    except UnicodeEncodeError:  # lone surrogate: not a UTF-8 text
        return None
    return (item["id"], identity, size)


def assemble_context(
    items: Sequence[Mapping[str, Any]],
    *,
    authorized_sources: Sequence[tuple[str, str, int]],
    budget: int,
    unit: str = DEFAULT_UNIT,
) -> dict[str, Any]:
    """Select the longest prefix of eligible whole items that fits ``budget`` in ``unit``."""
    if not isinstance(unit, str):
        raise DefinitionError("INVALID_INPUT", "unit must be a string")
    if unit not in SUPPORTED_UNITS:
        raise DefinitionError("UNSUPPORTED_POLICY", "no supported measurement for this budget unit")
    if not _count(budget):
        raise DefinitionError("INVALID_INPUT", "budget must be a nonnegative integer")
    if not isinstance(items, Sequence) or isinstance(items, (str, bytes)):
        raise DefinitionError("INVALID_INPUT", "items must be an ordered list")
    try:
        allowlist = {tuple(source) for source in authorized_sources}
    except TypeError:
        raise DefinitionError(
            "INVALID_INPUT", "authorized sources must be (owner_system, source_id, version)"
        ) from None

    seen: set[str] = set()
    described: list[tuple[Mapping[str, Any], tuple[str, str, int], int]] = []
    for item in items:
        identity = _item_identity(item)
        if identity is None:
            raise DefinitionError("INVALID_INPUT", "malformed context item")
        item_id, source, size = identity
        if item_id in seen:
            raise DefinitionError("INVALID_INPUT", "duplicate context item id")
        seen.add(item_id)
        described.append((item, source, size))

    selected: list[dict[str, Any]] = []
    dropped: list[dict[str, str]] = []
    used = 0
    overrun = False
    for item, source, size in described:
        if overrun:
            # The prefix has stopped: nothing later is evaluated, for budget or for authority.
            dropped.append({"id": item["id"], "reason": DROP_BUDGET})
        elif source not in allowlist:
            dropped.append({"id": item["id"], "reason": DROP_UNAUTHORIZED})
        elif used + size <= budget:
            selected.append(dict(item))
            used += size
        else:
            overrun = True
            dropped.append({"id": item["id"], "reason": DROP_BUDGET})
    return {"selected": selected, "dropped": dropped, "used": used, "budget": budget, "unit": unit}
