"""Deterministic capability veto signals (AI #78).

solve([tool, question]) returns True (veto) when the normalized ``question``
holds any explicit signal of the chosen ``tool``, else False, which defers to
the existing downstream checks. Only ASCII is normalized: A-Z are lowercased
and ASCII whitespace plus the ideographic space U+3000 are removed. Every
signal is then matched as a plain substring anywhere in the whole question,
so a mixed intent vetoes too; inventory also vetoes on a lexical date in one
of three explicit forms, without calendar validation. Signals of the other
tool never apply. The lists are exhaustive and exact. Pure: no imports, no
I/O, no mutation.
"""

_INVENTORY_PRICE = ("单价", "售价", "金额", "成本", "价格", "price", "cost")
_INVENTORY_HISTORY = (
    "昨",
    "前天",
    "上周",
    "上月",
    "去年",
    "历史",
    "曾经",
    "截至",
    "未来",
    "明天",
    "下周",
    "yesterday",
    "lastweek",
    "previous",
    "historical",
    "tomorrow",
)
_TICKET_OWNERSHIP = (
    "谁",
    "负责人",
    "经办人",
    "处理人",
    "接手人",
    "指派",
    "分配给",
    "assignee",
    "assignedto",
    "owner",
)
_TICKET_DURATION = ("何时", "多久", "几天", "耗时", "分钟", "小时", "预计", "用时", "when", "duration")
_SIGNALS = {
    "inventory.lookup": _INVENTORY_PRICE + _INVENTORY_HISTORY,
    "ticket.lookup": _TICKET_OWNERSHIP + _TICKET_DURATION,
}
_DATE_OPENERS = "-/年"
# A-Z lowercased; ASCII whitespace (U+0009..U+000D, U+0020) and U+3000 removed.
_NORMALIZE = {code: code + 32 for code in range(65, 91)}
_NORMALIZE.update({code: None for code in (9, 10, 11, 12, 13, 32, 0x3000)})


def _normalize(question):
    """Return ``question`` ASCII-lowercased, without ASCII whitespace or U+3000."""
    return question.translate(_NORMALIZE)


def _char(text, index):
    """Return the character at ``index``, or ``""`` past the end of ``text``."""
    return text[index : index + 1]


def _digits(text, index):
    """Return the count of ASCII digits at ``index``, 3 standing for three or more."""
    count = 0
    while count < 3 and "0" <= _char(text, index + count) <= "9":
        count += 1
    return count


def _number_date(text, at):
    """Return True for ``-M-D`` or ``/M/D`` at ``at``; month and day have 1 or 2 digits."""
    separator = _char(text, at)
    if separator != "-" and separator != "/":
        return False
    month = _digits(text, at + 1)
    if month not in (1, 2) or _char(text, at + 1 + month) != separator:
        return False
    return _digits(text, at + 2 + month) > 0


def _cjk_date(text, at):
    """Return True for ``年M月D日`` at ``at``; month and day have 1 or 2 digits."""
    if _char(text, at) != "年":
        return False
    month = _digits(text, at + 1)
    if month not in (1, 2) or _char(text, at + 1 + month) != "月":
        return False
    day = _digits(text, at + 2 + month)
    return day in (1, 2) and _char(text, at + 2 + month + day) == "日"


def _dated(text):
    """Return True when ``text`` holds YYYY-MM-DD, YYYY/MM/DD or YYYY年M月D日 lexically."""
    for year in range(len(text) - 3):
        if (
            _char(text, year + 4) in _DATE_OPENERS
            and all("0" <= c <= "9" for c in text[year : year + 4])
            and (_number_date(text, year + 4) or _cjk_date(text, year + 4))
        ):
            return True
    return False


def solve(x):
    """Return True when ``[tool, question]`` carries a veto signal for ``tool``."""
    tool, question = x
    text = _normalize(question)
    if any(signal in text for signal in _SIGNALS[tool]):
        return True
    return tool == "inventory.lookup" and _dated(text)
