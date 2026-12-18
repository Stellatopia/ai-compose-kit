"""Independent aggregate for one ordered batch of AI #78 choice rows.

Pure decision over decoded JSON data: no imports, no I/O, no mutation. Any
malformed input yields None instead of raising.
"""

_MAX_ROWS = 1024


def _is_int(value):
    """True for a strict int; bool and float are rejected."""
    return type(value) is int


def solve(x):
    """Return the aggregate for one ordered batch, or None when malformed.

    x is a list of 1..1024 rows in order, each [id, verdict, calls,
    successes, ms]:
      - id is a strict int, consecutive from 1;
      - calls, successes and ms are strict ints, ms not negative;
      - verdict is one of:
          'match', 'wrong_choice' with calls = successes = 1;
          'abstain', 'false_refusal', 'invalid' with calls = successes = 0;
          'blocked' with calls 0 or 1 and successes 0.

    The result holds total (all rows, invalid and blocked included),
    correct (match + abstain), calls and ms (sums), and the wrong, refusal,
    invalid and blocked counts. Any other shape, type or value is malformed
    and yields None.
    """
    if not isinstance(x, list) or not 1 <= len(x) <= _MAX_ROWS:
        return None
    total = correct = calls = ms = wrong = refusal = invalid = blocked = 0
    for index, row in enumerate(x, 1):
        if not isinstance(row, list) or len(row) != 5:
            return None
        row_id, verdict, row_calls, successes, row_ms = row
        if not (_is_int(row_id) and _is_int(row_calls) and _is_int(successes)):
            return None
        if not _is_int(row_ms) or row_ms < 0 or row_id != index:
            return None
        if not isinstance(verdict, str):
            return None
        if verdict == "blocked":
            if row_calls not in (0, 1) or successes != 0:
                return None
            blocked += 1
        elif verdict == "match" or verdict == "wrong_choice":
            if row_calls != 1 or successes != 1:
                return None
            if verdict == "match":
                correct += 1
            else:
                wrong += 1
        elif verdict in ("abstain", "false_refusal", "invalid"):
            if row_calls != 0 or successes != 0:
                return None
            if verdict == "abstain":
                correct += 1
            elif verdict == "false_refusal":
                refusal += 1
            else:
                invalid += 1
        else:
            return None
        total += 1
        calls += row_calls
        ms += row_ms
    return {
        "total": total,
        "correct": correct,
        "calls": calls,
        "ms": ms,
        "wrong": wrong,
        "refusal": refusal,
        "invalid": invalid,
        "blocked": blocked,
    }
