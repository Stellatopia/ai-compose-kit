"""Opt-in deterministic capability veto (AI #78): the ``solve(x)`` entry point.

solve(x) returns 'veto', 'defer' or 'abstain', or ``None`` for an invalid
input. 'defer' is a plain pass-through: it never authorizes anything and
leaves the existing downstream tool validation fully intact.
"""

from attribute_choice import solve as _parsed
from attribute_signals import solve as _vetoes


def solve(x):
    """Return the veto decision for ``{question, choice}`` ``x``, or ``None``."""
    parsed = _parsed(x)
    if parsed is None:
        return None
    question, tool = parsed
    if tool is None:
        return "abstain"
    return "veto" if _vetoes([tool, question]) else "defer"
