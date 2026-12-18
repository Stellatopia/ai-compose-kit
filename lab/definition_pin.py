"""AI #77 execution guard against same-version tool substitution.

Pure decision over decoded JSON data: no imports, no mutation, no dynamic
execution, no I/O. Malformed input yields False instead of raising; the
result is always a bool.
"""

_IDS = frozenset(("ticket.lookup", "inventory.lookup"))
_HEX = frozenset("0123456789abcdef")


def _is_int(value):
    """True for a strict int; bool and float are rejected."""
    return type(value) is int


def _parse(rows):
    """Return {id: (version, digest)} for a valid list of 1..2 rows, else None."""
    if not isinstance(rows, list) or not 1 <= len(rows) <= 2:
        return None
    parsed = {}
    for row in rows:
        if not isinstance(row, list) or len(row) != 3:
            return None
        tool_id, version, digest = row
        if not isinstance(tool_id, str) or tool_id not in _IDS or tool_id in parsed:
            return None
        if not _is_int(version) or version < 1:
            return None
        if not isinstance(digest, str) or len(digest) != 64:
            return None
        if not all(char in _HEX for char in digest):
            return None
        parsed[tool_id] = (version, digest)
    return parsed


def solve(x):
    """Return True only when the selected tool definition is unchanged.

    x is [originals, refreshed, selected_id, selected_version]. originals
    holds 1..2 rows and refreshed 1..2 rows, each [id, version, digest]: id
    is ticket.lookup or inventory.lookup and unique within its list, version
    is a strict positive int, digest is exactly 64 lower-case ASCII hex
    characters. selected_id is one of those ids and selected_version a
    strict positive int.

    Both lists are validated completely first. Then True only when originals
    listed the selected id at selected_version and the refreshed list holds
    that id with the identical version and digest (all 64 characters).
    Row order does not matter and other tools may change or disappear. Any
    malformed input, or any other situation, yields False.
    """
    if not isinstance(x, list) or len(x) != 4:
        return False
    originals, refreshed, selected_id, selected_version = x
    if not isinstance(selected_id, str) or selected_id not in _IDS:
        return False
    if not _is_int(selected_version) or selected_version < 1:
        return False
    pinned = _parse(originals)
    fresh = _parse(refreshed)
    if pinned is None or fresh is None:
        return False
    if selected_id not in pinned or selected_id not in fresh:
        return False
    if pinned[selected_id][0] != selected_version:
        return False
    return pinned[selected_id] == fresh[selected_id]
