"""Validation and reconciliation of the observed executions for AI #77.

The audit input is exactly ``{run, version, scenario, observed}``: ``run`` is
a nonblank ID kept literally, ``version`` a positive int and ``observed`` the
ordered list of actual executions, each exactly
``[run, callNumber, version, region, sku, limit, cursor, start_ms, finish_ms]``.
``reconcile`` replays ``scenario`` through ``page_session.solve`` and accepts
the input only when every replayed call has exactly one receipt, in the same
order, with the same run and version, a strict int number, limit, version
and both timestamps, ``0 <= start_ms <= finish_ms`` and no start before the
previous finish. A denied, unsafe or exhausted turn records no call and so
needs no receipt. Malformed or mismatched input yields ``None``; nothing is
echoed and the caller's data is never modified.
"""

from page_session import solve as replay

_KEYS = frozenset({"run", "version", "scenario", "observed"})
_WIDTH = 9


def _is_text(value):
    """Return True when ``value`` is a nonblank string."""
    return isinstance(value, str) and bool(value.strip())


def _is_int(value):
    """Return True when ``value`` is an int and not a bool."""
    return isinstance(value, int) and not isinstance(value, bool)


def _is_receipt(row, run, version, call):
    """Return True when ``row`` is a well-formed receipt of the replayed ``call``."""
    if not isinstance(row, list) or len(row) != _WIDTH:
        return False
    own_run, number, own_version, region, sku, limit, cursor, start, finish = row
    if not isinstance(own_run, str) or own_run != run:
        return False
    if not _is_int(number) or number != call[0]:
        return False
    if not _is_int(own_version) or own_version != version:
        return False
    if region != call[1] or sku != call[2] or cursor != call[4]:
        return False
    if not _is_int(limit) or limit != call[3]:
        return False
    return _is_int(start) and _is_int(finish) and 0 <= start <= finish


def reconcile(x):
    """Return ``(rows, stop, following)`` when ``x`` is consistent, else ``None``.

    ``rows`` is the validated ``observed`` list itself; ``stop`` and
    ``following`` are the stop reason and the next expected decision of the
    scenario replay.
    """
    if not isinstance(x, dict) or set(x) != _KEYS:
        return None
    run = x["run"]
    version = x["version"]
    observed = x["observed"]
    if not _is_text(run) or not _is_int(version) or version < 1:
        return None
    if not isinstance(observed, list):
        return None
    result = replay(x["scenario"])
    if result is None or len(observed) != len(result["calls"]):
        return None
    previous_finish = None
    for row, call in zip(observed, result["calls"]):
        if not _is_receipt(row, run, version, call):
            return None
        if previous_finish is not None and row[7] < previous_finish:
            return None
        previous_finish = row[8]
    return observed, result["stop"], result["next"]
