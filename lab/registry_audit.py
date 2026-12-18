"""Reconcile independent registry evidence with an already verified receipt list.

Pure decision over decoded JSON data: no imports, no I/O, no mutation. Any
malformed or inconsistent evidence yields False.
"""

_MAX_ROWS = 3


def _is_int(value):
    """True for a strict int; bool and float are rejected."""
    return type(value) is int


def solve(x):
    """Return True when registry rows, executed call IDs and reason agree.

    x is [registry_rows, executed_ids, reason].

    registry_rows holds at most 3 rows in decision order, each
    [call_id, requested_version, current_version, allowed]:
      - call_id is a strict int, contiguous from 1, so duplicated, gapped or
        reordered calls are rejected;
      - requested_version is the pinned value 1 and current_version is a
        strictly positive strict int;
      - allowed is a real bool, and every allowed row has current_version 1.
    executed_ids are strict ints equal, in order, to the call_ids of the
    allowed rows.

    reason must describe the rows:
      - 'done': one or more approvals and no refusal;
      - 'revoked': exactly one refusal, the final row, with current_version 1;
      - 'stale': exactly one refusal, the final row, with current_version > 1;
      - 'auth_unavailable': only approvals, at most two, possibly none.
    Any other reason is invalid.
    """
    if not isinstance(x, list) or len(x) != 3:
        return False
    rows, executed, reason = x
    if not isinstance(rows, list) or not isinstance(executed, list):
        return False
    if len(rows) > _MAX_ROWS:
        return False
    permitted = []
    refusals = 0
    for index, row in enumerate(rows, 1):
        if not isinstance(row, list) or len(row) != 4:
            return False
        call_id, requested, current, allowed = row
        if not (_is_int(call_id) and _is_int(requested) and _is_int(current)):
            return False
        if call_id != index or requested != 1 or current < 1:
            return False
        if not isinstance(allowed, bool):
            return False
        if allowed:
            if current != 1:
                return False
            permitted.append(call_id)
        else:
            refusals += 1
    if not all(_is_int(call_id) for call_id in executed):
        return False
    if executed != permitted:
        return False
    final = rows[-1] if rows else None
    if reason == "done":
        return refusals == 0 and len(rows) >= 1
    if reason == "revoked":
        return refusals == 1 and final[3] is False and final[2] == 1
    if reason == "stale":
        return refusals == 1 and final[3] is False and final[2] > 1
    if reason == "auth_unavailable":
        return refusals == 0 and len(rows) <= 2
    return False
