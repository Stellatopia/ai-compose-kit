"""Binding of an untrusted offer to the host's expected arguments (AI #77).

solve([expected_decision, decision, proposal, region, state]) returns True
only when ``decision`` is exactly the decision the replay names and
``proposal`` is exactly ``{region, sku, limit, cursor}`` whose fields, with
strict types, equal the host state: the scenario region, the state sku and
int limit, and the host's opaque cursor (a nonblank string or ``None``).
Anything else — a wrong decision or missing, extra, malformed or widened
arguments — is not bound. Pure: no I/O, no mutation.
"""

_KEYS = frozenset({"region", "sku", "limit", "cursor"})


def _is_int(value):
    """Return True when ``value`` is an int and not a bool."""
    return isinstance(value, int) and not isinstance(value, bool)


def solve(x):
    """Return True when the offer binds exactly to the host expectation."""
    expected_decision, decision, proposal, region, state = x
    if not isinstance(decision, str) or decision != expected_decision:
        return False
    if not isinstance(proposal, dict) or set(proposal) != _KEYS:
        return False
    if proposal["region"] != region or proposal["sku"] != state["sku"]:
        return False
    if not _is_int(proposal["limit"]) or proposal["limit"] != state["limit"]:
        return False
    cursor = state["cursor"]
    if cursor is None:
        return proposal["cursor"] is None
    return isinstance(proposal["cursor"], str) and proposal["cursor"] == cursor
