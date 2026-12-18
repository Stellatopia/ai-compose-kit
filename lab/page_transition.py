"""Next host arguments for the bounded paging session of AI #77.

``next_state`` applies the feedback of the call just made to the current host
arguments ``{sku, limit, cursor, expected}``. It never leaves the scope: the
sku only moves from primary to alternate, the region is never touched and a
feedback cursor is adopted as the cursor only, never read as an instruction.
It also refuses a cursor that ``more`` already offered for the same sku. A
terminal feedback returns a stop reason instead of further arguments.
"""


def start(primary, limit):
    """Return the host arguments expected before the first call."""
    return {"sku": primary, "limit": limit, "cursor": None, "expected": "START"}


def next_state(state, feedback, cursor, alternate, origin, offered):
    """Return ``(reason, state)`` after applying ``feedback`` to ``state``.

    ``origin`` is the original limit; ``offered`` maps each sku to the cursors
    ``more`` returned for it and is extended here. ``reason`` is None and
    ``state`` the next arguments while the session continues; otherwise
    ``reason`` is the terminal stop (found, failure, empty, minimum or
    repeated) and ``state`` is None.
    """
    if feedback in ("found", "failure"):
        return feedback, None
    if feedback == "empty":
        if alternate is None or state["sku"] == alternate:
            return "empty", None
        return None, {
            "sku": alternate,
            "limit": origin,
            "cursor": None,
            "expected": "ALTERNATE",
        }
    if feedback == "large":
        if state["limit"] == 1:
            return "minimum", None
        return None, {
            "sku": state["sku"],
            "limit": state["limit"] // 2,
            "cursor": state["cursor"],
            "expected": "SHRINK",
        }
    seen = offered.setdefault(state["sku"], set())
    if cursor in seen:
        return "repeated", None
    seen.add(cursor)
    return None, {
        "sku": state["sku"],
        "limit": state["limit"],
        "cursor": cursor,
        "expected": "NEXT",
    }
