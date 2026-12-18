"""Independent checks for the temporal scope decision (AI #78).

run(solve) feeds synthetic questions to ``solve`` and asserts the exact
veto, current_exclusion, defer and invalid results plus input immutability.
Pure: no I/O, nothing runs at import and diagnostics never echo inputs.
"""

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
_MARKS = "\u3002\uff1f\uff01\u003f\u0021\u002e"
_PREFIX = "今天的库存\uff0c"


def _decide(solve, questions):
    """Return the decisions for ``questions``."""
    return [solve({"question": question}) for question in questions]


def run(solve):
    """Assert the named veto, exclusion, defer and invalid cases; return the count."""
    checks = []

    def expect(label, actual, wanted):
        if actual != wanted:
            raise AssertionError(label)
        checks.append(label)

    expect(
        "every temporal signal vetoes",
        _decide(solve, ["A32 " + signal for signal in _SIGNALS]),
        ["veto"] * len(_SIGNALS),
    )
    expect(
        "spaced spelling vetoes",
        _decide(solve, ["A32 上 季 度", "A32\u3000上\u3000周", "A32 L A S T   WEEK"]),
        ["veto", "veto", "veto"],
    )
    expect(
        "current questions defer",
        _decide(solve, ["A32 库存", "A32 现在有多少", "A32 2024-12-01 的库存", "A32 的价格"]),
        ["defer", "defer", "defer", "defer"],
    )
    corrections = [
        _PREFIX + verb + day + tail
        for verb in ("不是", "不查", "不要查")
        for day in ("昨天", "昨日", "上周", "上月", "上个月")
        for tail in ("", "的")
    ]
    expect(
        "every narrow correction excludes history",
        _decide(solve, corrections),
        ["current_exclusion"] * len(corrections),
    )
    expect(
        "terminators and comma kinds",
        _decide(
            solve,
            [_PREFIX + "不是昨天的" + mark for mark in _MARKS]
            + ["当前余量,不查上月", "目前数量\uff0c不要查上个月的"],
        ),
        ["current_exclusion"] * 8,
    )
    expect(
        "nested history still vetoes",
        _decide(
            solve,
            [
                "当前库存和昨天的对比\uff0c不是上周的",
                "今天的库存和数量\uff0c不查此前",
                "现在的库存\uff0c不是昨天的\uff0c上周的呢",
                "目前的历史库存\uff0c不查昨日",
            ],
        ),
        ["veto"] * 4,
    )
    expect(
        "comparisons veto",
        _decide(solve, ["现在的库存和上周相比", "今天的库存\uff0c和昨天比", "当前数量 vs 上个月"]),
        ["veto"] * 3,
    )
    expect(
        "mixed intent vetoes",
        _decide(
            solve,
            [
                "今天的库存\uff0c不是昨天的\uff0c价格呢",
                "stock today, not yesterday",
                "今天的库存\uff0c不是昨天的\u3002请回答",
            ],
        ),
        ["veto"] * 3,
    )
    expect(
        "false refusals stay vetoed",
        _decide(
            solve,
            [
                "今天的库存\uff0c不是前天的",
                "现在的库存不是昨天的",
                "A32 的价格\uff0c不是昨天的",
                "今天的库存\uff0c不要查询昨天",
                "今天的库存\uff0c不是昨天了",
                "今天的库存\uff0c不是昨天的\uff1f\uff1f",
            ],
        ),
        ["veto"] * 6,
    )
    expect(
        "clauses without temporal scope defer",
        _decide(
            solve,
            [
                "今天的库存\uff0c不查",
                "今天的库存\uff0c",
                "今天的库存\uff0c不是的",
                "今天的库存\uff0c不是明日",
            ],
        ),
        ["defer"] * 4,
    )
    expect(
        "malformed inputs",
        [
            solve({}),
            solve({"question": ""}),
            solve({"question": "  "}),
            solve({"question": "\u3000"}),
            solve({"question": 5}),
            solve({"question": None}),
            solve({"question": "A32", "extra": 1}),
            solve(None),
            solve("A32"),
            solve([]),
        ],
        [None] * 10,
    )
    original = {"question": "今天的库存\uff0c不是昨天的"}
    expect(
        "input immutability",
        solve(original) == "current_exclusion" and original == {"question": "今天的库存\uff0c不是昨天的"},
        True,
    )
    return len(checks)
