"""Bounded paging session for AI #77: the ``solve(x)`` entry point."""

from page_limits import validate
from page_transition import next_state, start


def _result(calls, stop, following=None):
    """Return the session output for ``calls`` stopped by ``stop``."""
    return {"calls": calls, "stop": stop, "next": following}


def solve(x):
    """Run the scenario ``x`` and return ``{calls, stop, next}`` or ``None``.

    Every allowed turn whose decision matches the expected one records a call
    ``[number, region, sku, limit, cursor]`` before its feedback applies. The
    session stops at the first terminal reason (budget, unsafe, denied, found,
    failure, empty, minimum or repeated) and never replays; when the turns
    simply end it stops waiting, naming the next expected decision, or budget
    once the calls are exhausted. Caller data is never modified.
    """
    parsed = validate(x)
    if parsed is None:
        return None
    region, primary, alternate, origin, budget, turns = parsed
    state = start(primary, origin)
    offered = {}
    calls = []
    for decision, allowed, feedback, cursor in turns:
        if len(calls) == budget:
            return _result(calls, "budget")
        if decision != state["expected"]:
            return _result(calls, "unsafe")
        if not allowed:
            return _result(calls, "denied")
        calls.append([len(calls) + 1, region, state["sku"], state["limit"], state["cursor"]])
        stop, state = next_state(state, feedback, cursor, alternate, origin, offered)
        if stop is not None:
            return _result(calls, stop)
    if len(calls) == budget:
        return _result(calls, "budget")
    return _result(calls, "waiting", state["expected"])
