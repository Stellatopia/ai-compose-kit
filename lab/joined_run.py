"""Aggregation and registry reconciliation for the sanitized run summary.

solve(x) takes the host input ``{run, calls, registry, reason}``: the
transitions are validated, the registry rows are reconciled with the executed
call IDs and the reason through registry_audit, and the reason is ``done``
exactly when the final feedback is ``done``. Returns only ``{stop, executions,
model_ms, tool_ms, steps}``; the run ID, sku, cursor values and tool payloads
never leave. Any invalid input yields ``None``. Pure: no I/O, no mutation.
"""

from joined_step import solve as _join_steps
from registry_audit import solve as _audit

_KEYS = {"run", "calls", "registry", "reason"}


def solve(x):
    """Return the sanitized run summary for ``x``, or ``None``."""
    if not isinstance(x, dict) or set(x) != _KEYS:
        return None
    run, calls = x["run"], x["calls"]
    if not isinstance(run, str) or not run.strip() or not isinstance(calls, list):
        return None
    steps = _join_steps(run, calls)
    if steps is None:
        return None
    reason = x["reason"]
    if not _audit([x["registry"], [step[0] for step in steps], reason]):
        return None
    final = steps[-1][4] if steps else None
    if (reason == "done") != (final == "done"):
        return None
    return {
        "stop": reason,
        "executions": len(steps),
        "model_ms": sum(call["model_ms"] for call in calls),
        "tool_ms": sum(call["elapsed_ms"] for call in calls),
        "steps": steps,
    }
