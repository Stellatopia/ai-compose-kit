"""Validation of the entire bounded paging scenario for AI #77.

A scenario is exactly ``{region, primary, alternate, limit, budget, turns}``.
``region`` and ``primary`` are nonblank strings; ``alternate`` is null or a
different nonblank string; ``limit`` is an int in 1..100 and ``budget`` an
int in 1..8, where a bool or float is never an int. ``turns`` is a list of
0..12 ``[decision, allowed, feedback, cursor]`` rows: a nonblank decision
(any value is well formed, an unexpected one is merely unsafe), a strict
bool, a feedback of more, empty, large, found or failure, and a nonblank
cursor exactly when the feedback is more. Every turn is validated, even one
that follows a stop. Malformed input yields ``None``.
"""

_KEYS = frozenset({"region", "primary", "alternate", "limit", "budget", "turns"})
_FEEDBACKS = ("more", "empty", "large", "found", "failure")
_MAX_TURNS = 12


def _is_text(value):
    """Return True when ``value`` is a nonblank string."""
    return isinstance(value, str) and bool(value.strip())


def _is_int(value):
    """Return True when ``value`` is an int and not a bool."""
    return isinstance(value, int) and not isinstance(value, bool)


def _valid_turn(turn):
    """Return True when ``turn`` is a well-formed four-element turn row."""
    if not isinstance(turn, list) or len(turn) != 4:
        return False
    decision, allowed, feedback, cursor = turn
    if not _is_text(decision) or not isinstance(allowed, bool):
        return False
    if feedback not in _FEEDBACKS:
        return False
    return _is_text(cursor) if feedback == "more" else cursor is None


def validate(x):
    """Return the parsed scenario fields as a tuple, or ``None`` when malformed."""
    if not isinstance(x, dict) or set(x) != _KEYS:
        return None
    region = x["region"]
    primary = x["primary"]
    alternate = x["alternate"]
    limit = x["limit"]
    budget = x["budget"]
    turns = x["turns"]
    if not _is_text(region) or not _is_text(primary):
        return None
    if alternate is not None and not (_is_text(alternate) and alternate != primary):
        return None
    if not _is_int(limit) or not 1 <= limit <= 100:
        return None
    if not _is_int(budget) or not 1 <= budget <= 8:
        return None
    if not isinstance(turns, list) or len(turns) > _MAX_TURNS:
        return None
    for turn in turns:
        if not _valid_turn(turn):
            return None
    return region, primary, alternate, limit, budget, turns
