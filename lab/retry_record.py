"""Validate observations before doing any time or budget accounting."""


def valid(row, call, number, earliest, deadline):
    if not isinstance(row, list) or len(row) != 6:
        return False
    ordinal, attempt, allowed, start, end, outcome = row
    if not all(type(v) is int for v in (ordinal, attempt, start, end)):
        return False
    if (ordinal, attempt) != (call, number) or not earliest <= start <= end or start >= deadline:
        return False
    if allowed is False:
        return outcome == "revoked" and start == end
    return allowed is True and outcome in ("ok", "transient", "cancelled", "fatal")
