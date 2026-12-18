"""Audit only. A receipt does not authorize another execution."""

from page_session import solve as replay
from retry_chain import reconcile


def solve(x):
    if not isinstance(x, dict) or x.keys() != {"scenario", "attempts", "deadline", "cap"}:
        return None
    deadline, cap = x["deadline"], x["cap"]
    if type(deadline) is not int or deadline < 1 or type(cap) is not int or not 1 <= cap <= 3:
        return None
    plan = replay(x["scenario"])
    if plan is None or not isinstance(x["attempts"], list):
        return None
    return reconcile(plan, x["attempts"], deadline, cap)
