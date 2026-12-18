"""Transition validation for the sanitized run summary.

solve(run, calls) checks each call against the run ID and the previous
feedback, starting at ``fresh``: read_scope must permit the action, the
feedback must be an accepted outcome and ``changed`` must list exactly the
bound arguments that differ from the previous call, ``[]`` for the first.
Returns the steps ``[[call_id, parent_id_or_null, first_ms, changed,
feedback], ...]`` or ``None``. Pure over JSON data: no I/O, no mutation.
"""

from read_scope import solve as _read_scope

_MAX_CALLS = 3
_SCOPE = {"region": "EU", "sku": "R77", "alternate": True}
_KEYS = {
    "run_id",
    "call_id",
    "model_step",
    "model_ms",
    "first_ms",
    "changed",
    "action",
    "feedback",
    "elapsed_ms",
}
_ARGUMENTS = ("region", "sku", "limit", "cursor")
_OUTCOMES = ("too_large", "more", "empty", "done")


def _is_int(value):
    """True for a strict int; bool and float are rejected."""
    return type(value) is int


def solve(run, calls):
    """Return the validated steps of ``calls`` for ``run``, or ``None``."""
    if len(calls) > _MAX_CALLS:
        return None
    steps = []
    feedback = "fresh"
    previous = None
    for call in calls:
        if not isinstance(call, dict) or set(call) != _KEYS:
            return None
        call_id = call["call_id"]
        model_ms = call["model_ms"]
        first_ms = call["first_ms"]
        if not (
            _is_int(call_id)
            and _is_int(call["model_step"])
            and _is_int(model_ms)
            and _is_int(call["elapsed_ms"])
        ):
            return None
        if call_id != len(steps) + 1 or call["model_step"] != call_id:
            return None
        if call["run_id"] != run or model_ms < 0 or call["elapsed_ms"] < 0:
            return None
        if not (first_ms is None or (_is_int(first_ms) and 0 <= first_ms <= model_ms)):
            return None
        bound = _read_scope([feedback, call["action"], _SCOPE])
        if bound is None or call["feedback"] not in _OUTCOMES:
            return None
        if not isinstance(call["changed"], list):
            return None
        changed = [] if previous is None else [name for name in _ARGUMENTS if previous[name] != bound[name]]
        if call["changed"] != changed:
            return None
        parent = None if previous is None else call_id - 1
        steps.append([call_id, parent, first_ms, changed, call["feedback"]])
        previous, feedback = bound, call["feedback"]
    return steps
