"""Entry point for the sanitized run summary (AI #77).

solve(x) returns the sanitized run summary for the host input
``{run, calls, registry, reason}``, or ``None`` for any invalid input.
"""

from joined_run import solve

__all__ = ["solve"]
