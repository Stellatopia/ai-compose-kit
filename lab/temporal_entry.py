"""Temporal scope decision for inventory questions (AI #78): the ``solve(x)`` entry point.

x is exactly ``{question}`` with a nonblank string. The normalized question,
less a recognized narrow correction clause, is searched anywhere for a
historical or future signal: any signal left is 'veto'; without one, a
stripped correction is 'current_exclusion' and otherwise 'defer'. The
decision never authorizes an action; target and price restrictions stay with
the caller, and absolute dates and other tools are the host's. An invalid
input yields ``None``. Pure: no I/O, no mutation.
"""

from temporal_clause import solve as _clause

_KEYS = frozenset({"question"})
_SIGNALS = (
    "昨",
    "前天",
    "上周",
    "上星期",
    "上个月",
    "上月",
    "去年",
    "上季度",
    "上一季度",
    "上个季度",
    "历史",
    "曾经",
    "截至",
    "未来",
    "明天",
    "下周",
    "下个月",
    "下月",
    "过去",
    "此前",
    "当时",
    "yesterday",
    "lastweek",
    "lastmonth",
    "lastquarter",
    "previous",
    "historical",
    "tomorrow",
    "nextmonth",
)


def solve(x):
    """Return 'veto', 'current_exclusion' or 'defer' for ``x``, or ``None``."""
    if not isinstance(x, dict) or set(x) != _KEYS:
        return None
    question = x["question"]
    if not isinstance(question, str) or not question.strip():
        return None
    considered, stripped = _clause(question)
    if any(signal in considered for signal in _SIGNALS):
        return "veto"
    return "current_exclusion" if stripped else "defer"
