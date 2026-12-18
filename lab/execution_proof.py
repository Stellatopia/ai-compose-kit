"""AI #77 cross-check of read-only Registry authorization and worker receipts.

solve(x) takes ``[run, selection, auth, actions, outcome]``. ``selection`` is
null or ``[id, version]`` for inventory.lookup or ticket.lookup; ``auth`` is
empty or one ``[run, id, version, allowed]`` Registry row and ``actions`` is
empty or one ``[run, id, version]`` worker receipt, both matching the run and
selection exactly with strict types. The result is True only when the
evidence fits the claimed outcome exactly; nothing is inferred and malformed
input yields False.
"""

_OUTCOMES = ("abstain", "invalid", "blocked", "drift", "denied", "executed")
_TOOLS = ("inventory.lookup", "ticket.lookup")


def _is_text(value):
    """Return True when ``value`` is a nonblank string."""
    return isinstance(value, str) and bool(value.strip())


def _is_int(value):
    """Return True when ``value`` is an int and not a bool."""
    return isinstance(value, int) and not isinstance(value, bool)


def _valid_selection(selection):
    """Return True when ``selection`` is null or a valid ``[id, version]`` pair."""
    if selection is None:
        return True
    if not isinstance(selection, (list, tuple)) or len(selection) != 2:
        return False
    tool, version = selection
    return tool in _TOOLS and _is_int(version) and version >= 1


def _valid_rows(rows, run, selection, width):
    """Return True when ``rows`` is empty or one valid ``width``-long matching row.

    A matching row repeats the run, the selected id and the selected version
    with strict types: the version is an int and never a bool or a float.
    """
    if not isinstance(rows, (list, tuple)) or len(rows) > 1:
        return False
    if not rows:
        return True
    row = rows[0]
    if not isinstance(row, (list, tuple)) or len(row) != width or selection is None:
        return False
    return (
        _is_text(row[0])
        and row[0] == run
        and _is_text(row[1])
        and row[1] == selection[0]
        and _is_int(row[2])
        and row[2] == selection[1]
        and (width == 3 or isinstance(row[3], bool))
    )


def solve(x):
    """Return True when the evidence in ``x`` fits its claimed outcome.

    abstain, invalid and blocked need a null selection with no auth or actions; drift
    needs a selection with neither; denied needs one False auth and no
    action; executed needs one True auth and exactly one action.
    """
    if not isinstance(x, (list, tuple)) or len(x) != 5:
        return False
    run, selection, auth, actions, outcome = x
    if not _is_text(run) or outcome not in _OUTCOMES:
        return False
    if not _valid_selection(selection):
        return False
    if not _valid_rows(auth, run, selection, 4):
        return False
    if not _valid_rows(actions, run, selection, 3):
        return False
    allowed = auth[0][3] if auth else None
    if outcome in ("abstain", "invalid", "blocked"):
        return selection is None and not auth and not actions
    if selection is None:
        return False
    if outcome == "drift":
        return not auth and not actions
    if outcome == "denied":
        return allowed is False and not actions
    return allowed is True and bool(actions)
