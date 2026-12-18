"""Audit order sensitivity between two runs of the same cases.

solve(x) takes ``[forward, reverse]``: two nonempty, equally long lists of
``[case_id, verdict, proposal, invocation]`` rows covering the same case IDs
in possibly different orders. It reports, per case ID, which fields changed
between the two runs. Malformed input yields ``None``.
"""

_VERDICTS = ("match", "abstain", "blocked", "false_refusal", "wrong_choice", "invalid")
_FIELDS = ("verdict", "proposal", "execution")


def _is_int(value):
    """Return True when ``value`` is an int and not a bool."""
    return isinstance(value, int) and not isinstance(value, bool)


def _index(rows):
    """Return ``{case_id: (verdict, proposal, invocation)}`` for valid rows, else None."""
    if not isinstance(rows, (list, tuple)) or not rows:
        return None
    table = {}
    for row in rows:
        if not isinstance(row, (list, tuple)) or len(row) != 4:
            return None
        case_id, verdict, proposal, invocation = row
        if not _is_int(case_id) or case_id < 1 or verdict not in _VERDICTS:
            return None
        for code in (proposal, invocation):
            if code is not None and (not isinstance(code, str) or not code):
                return None
        if case_id in table:
            return None
        table[case_id] = (verdict, proposal, invocation)
    return table


def solve(x):
    """Return sorted case ID lists per field that changed between forward and reverse.

    ``verdict``, ``proposal`` and ``execution`` (the invocation) are compared
    independently by case ID; null is distinct from any string. Returns
    ``None`` for malformed input without raising.
    """
    if not isinstance(x, (list, tuple)) or len(x) != 2:
        return None
    forward = _index(x[0])
    reverse = _index(x[1])
    if forward is None or reverse is None or forward.keys() != reverse.keys():
        return None
    changed = {field: [] for field in _FIELDS}
    for case_id, record in forward.items():
        for field, before, after in zip(_FIELDS, record, reverse[case_id]):
            if before != after:
                changed[field].append(case_id)
    return {field: sorted(ids) for field, ids in changed.items()}
