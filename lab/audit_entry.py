"""Observed execution audit for AI #77: the ``solve(x)`` entry point."""

from observed_calls import reconcile
from safe_timeline import project


def solve(x):
    """Reconcile ``x = {run, version, scenario, observed}`` with its scenario replay.

    Returns ``{stop, next, count, timeline}`` with the stop reason and next
    decision of the replay of ``scenario``, the number of calls and the safe
    timeline of the observed executions, or ``None`` when any part of the
    input is malformed or mismatches the replay. Caller data is never
    modified and no raw value is ever echoed.
    """
    parsed = reconcile(x)
    if parsed is None:
        return None
    rows, stop, following = parsed
    return {"stop": stop, "next": following, "count": len(rows), "timeline": project(rows)}
