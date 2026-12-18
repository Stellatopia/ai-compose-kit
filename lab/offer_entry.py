"""Read-only host guard for real variable paging (AI #77): the ``solve(x)`` entry point.

x is exactly ``{scenario, decision, proposal, version, current, authorized,
cancelled}``. ``page_session.solve`` validates and replays the scenario of
prior turns; a run that is not waiting returns its own stop. For a waiting
run, cancellation, a stale version and a missing authorization stop in that
order, whatever the proposal says. Only then is the offer bound to the host
state derived from the same prior turns: an exact match executes and copies
the call from host state, never from the proposal. An invalid envelope or
scenario yields ``None``. Pure: no I/O, no mutation.
"""

from offer_check import solve as _bound
from offer_state import solve as _host_state
from page_session import solve as _replay

_KEYS = frozenset({"scenario", "decision", "proposal", "version", "current", "authorized", "cancelled"})


def _is_int(value):
    """Return True when ``value`` is an int and not a bool."""
    return isinstance(value, int) and not isinstance(value, bool)


def _stopped(stop):
    """Return the guard result for ``stop``; no call leaves the host."""
    return {"stop": stop, "call": None}


def solve(x):
    """Return ``{stop, call}`` for the offer ``x``, or ``None`` when malformed."""
    if not isinstance(x, dict) or set(x) != _KEYS:
        return None
    version, current = x["version"], x["current"]
    if not (_is_int(version) and _is_int(current)) or version < 1 or current < 1:
        return None
    if not (isinstance(x["authorized"], bool) and isinstance(x["cancelled"], bool)):
        return None
    replay = _replay(x["scenario"])
    if replay is None:
        return None
    stop = replay["stop"]
    if stop != "waiting":
        return _stopped(stop)
    if x["cancelled"]:
        return _stopped("cancelled")
    if version != current:
        return _stopped("stale")
    if not x["authorized"]:
        return _stopped("denied")
    scenario = x["scenario"]
    state = _host_state(scenario)
    if not _bound([replay["next"], x["decision"], x["proposal"], scenario["region"], state]):
        return _stopped("invalid")
    return {
        "stop": "execute",
        "call": [len(replay["calls"]) + 1, scenario["region"], state["sku"], state["limit"], state["cursor"]],
    }
