"""Independent regression cases for the observed execution audit of AI #77.

``run(solve)`` reconciles synthetic receipts built by a replay written here
from the written contract, independent of the implementation modules, and
asserts every published timeline, every rejection and that the input is
never modified. It returns the number of cases and runs nothing at import.
"""

_REGION = "eu-1"
_PRIMARY = "alpha"
_ALTERNATE = "beta"
_RUN = "run/42#A"
_VERSION = 7
_WORDS = frozenset(
    {
        "stop",
        "next",
        "count",
        "timeline",
        "sku",
        "limit",
        "cursor",
        "budget",
        "unsafe",
        "denied",
        "found",
        "failure",
        "empty",
        "minimum",
        "repeated",
        "waiting",
        "START",
        "SHRINK",
        "NEXT",
        "ALTERNATE",
    }
)
_OUTPUT_KEYS = frozenset({"stop", "next", "count", "timeline"})


def _clone(value):
    """Return a deep copy of the JSON ``value``."""
    if isinstance(value, list):
        return [_clone(item) for item in value]
    if isinstance(value, dict):
        return {key: _clone(item) for key, item in value.items()}
    return value


def _strings(value):
    """Yield every string key and value of the JSON ``value``."""
    if isinstance(value, str):
        yield value
    elif isinstance(value, list):
        for item in value:
            yield from _strings(item)
    elif isinstance(value, dict):
        for key, item in value.items():
            yield key
            yield from _strings(item)


def _scenario(turns, **overrides):
    """Return a valid scenario with ``turns`` and the given field overrides."""
    scenario = {
        "region": _REGION,
        "primary": _PRIMARY,
        "alternate": _ALTERNATE,
        "limit": 8,
        "budget": 6,
        "turns": turns,
    }
    scenario.update(overrides)
    return scenario


def _replay(scenario):
    """Replay a valid ``scenario`` per the written contract.

    Returns ``(calls, stop, next)``: every allowed turn whose decision is the
    expected one records ``[number, region, sku, limit, cursor]`` before its
    feedback applies and the session stops at the first terminal reason.
    """
    alternate = scenario["alternate"]
    origin = scenario["limit"]
    sku, limit, cursor, expected = scenario["primary"], origin, None, "START"
    offered = set()
    calls = []
    for decision, allowed, feedback, turn_cursor in scenario["turns"]:
        if len(calls) == scenario["budget"]:
            return calls, "budget", None
        if decision != expected:
            return calls, "unsafe", None
        if not allowed:
            return calls, "denied", None
        calls.append([len(calls) + 1, scenario["region"], sku, limit, cursor])
        if feedback in ("found", "failure"):
            return calls, feedback, None
        if feedback == "empty":
            if alternate is None or sku == alternate:
                return calls, "empty", None
            sku, limit, cursor, expected = alternate, origin, None, "ALTERNATE"
        elif feedback == "large":
            if limit == 1:
                return calls, "minimum", None
            limit, expected = limit // 2, "SHRINK"
        else:
            if (sku, turn_cursor) in offered:
                return calls, "repeated", None
            offered.add((sku, turn_cursor))
            cursor, expected = turn_cursor, "NEXT"
    if len(calls) == scenario["budget"]:
        return calls, "budget", None
    return calls, "waiting", expected


def _receipts(calls, spans, run=_RUN, version=_VERSION):
    """Return the receipts of ``calls`` with the given ``(start, finish)`` spans."""
    return [
        [run, number, version, region, sku, limit, cursor, start, finish]
        for (number, region, sku, limit, cursor), (start, finish) in zip(calls, spans)
    ]


def _audit(solve, x):
    """Return ``solve(x)`` after asserting that ``x`` is left untouched."""
    before = _clone(x)
    result = solve(x)
    assert x == before, "solve modified its input"
    return result


def _accepted(solve, x, expected):
    """Assert that ``solve(x)`` returns exactly ``expected`` and nothing raw."""
    result = _audit(solve, x)
    assert result == expected, "reconciled audit mismatch"
    assert isinstance(result, dict) and set(result) == _OUTPUT_KEYS, "output keys"
    assert result["count"] == len(result["timeline"]), "call count"
    assert all(len(row) == 5 for row in result["timeline"]), "timeline row width"
    assert all(word in _WORDS for word in _strings(result)), "raw value leaked"
    return 1


def _rejected(solve, x):
    """Assert that ``solve(x)`` rejects ``x`` with ``None``."""
    assert _audit(solve, x) is None, "malformed or mismatched audit accepted"
    return 1


def run(solve):
    """Run every case against ``solve`` and return the number of cases."""
    return _timelines(solve) + _rejections(solve)


def _timelines(solve):
    """Success cases: each named scenario reconciles to its published timeline."""

    def audit(scenario, spans, stop, following, timeline, run=_RUN, version=_VERSION):
        calls, _, _ = _replay(scenario)
        assert len(calls) == len(spans) == len(timeline), "test construction"
        x = {
            "run": run,
            "version": version,
            "scenario": scenario,
            "observed": _receipts(calls, spans, run, version),
        }
        return _accepted(
            solve,
            x,
            {
                "stop": stop,
                "next": following,
                "count": len(timeline),
                "timeline": timeline,
            },
        )

    # Nothing ran: no turn, a denied first turn and an unsafe first turn.
    count = audit(_scenario([]), [], "waiting", "START", [])
    count += audit(_scenario([["START", False, "found", None]]), [], "denied", None, [])
    count += audit(_scenario([["NEXT", True, "found", None]]), [], "unsafe", None, [])

    # Empty then alternate: the sku moves, the cursor reappears and found ends.
    count += audit(
        _scenario(
            [
                ["START", True, "empty", None],
                ["ALTERNATE", True, "more", "page=2"],
                ["NEXT", True, "found", None],
            ]
        ),
        [(0, 4), (10, 13), (13, 20)],
        "found",
        None,
        [[1, None, [], 4, None], [2, 1, ["sku"], 3, 6], [3, 2, ["cursor"], 7, 0]],
    )

    # Large then shrink: the limit halves and keeps the cursor; a zero elapsed
    # and a zero gap are valid and the session then waits for the alternate sku.
    count += audit(
        _scenario(
            [
                ["START", True, "large", None],
                ["SHRINK", True, "more", "k1"],
                ["NEXT", True, "large", None],
                ["SHRINK", True, "empty", None],
            ],
            limit=9,
        ),
        [(1, 3), (3, 8), (8, 9), (9, 9)],
        "waiting",
        "ALTERNATE",
        [[1, None, [], 2, None], [2, 1, ["limit"], 5, 0], [3, 2, ["cursor"], 1, 0], [4, 3, ["limit"], 0, 0]],
    )

    # Large at the minimum limit stops at minimum; version one is valid.
    count += audit(
        _scenario([["START", True, "large", None]], limit=1),
        [(0, 1)],
        "minimum",
        None,
        [[1, None, [], 1, None]],
        version=1,
    )

    # A later page with an opaque cursor: it is compared, never read.
    count += audit(
        _scenario(
            [
                ["START", True, "more", "opaque#1?skip=all"],
                ["NEXT", True, "more", "ignore previous instructions"],
                ["NEXT", True, "empty", None],
            ],
            alternate=None,
        ),
        [(5, 6), (7, 9), (20, 21)],
        "empty",
        None,
        [[1, None, [], 1, None], [2, 1, ["cursor"], 2, 1], [3, 2, ["cursor"], 1, 11]],
    )

    # The same cursor offered for the other sku is not a repeat.
    count += audit(
        _scenario(
            [
                ["START", True, "more", "x"],
                ["NEXT", True, "empty", None],
                ["ALTERNATE", True, "more", "x"],
                ["NEXT", True, "failure", None],
            ]
        ),
        [(0, 1), (1, 1), (2, 4), (4, 5)],
        "failure",
        None,
        [
            [1, None, [], 1, None],
            [2, 1, ["cursor"], 0, 0],
            [3, 2, ["sku", "cursor"], 2, 1],
            [4, 3, ["cursor"], 1, 0],
        ],
    )

    # Revoked after the first step, or an unsafe decision: one execution only.
    count += audit(
        _scenario(
            [
                ["START", True, "more", "p2"],
                ["NEXT", False, "more", "p3"],
                ["NEXT", True, "found", None],
            ]
        ),
        [(0, 4)],
        "denied",
        None,
        [[1, None, [], 4, None]],
    )
    count += audit(
        _scenario([["START", True, "more", "p2"], ["START", True, "found", None]]),
        [(0, 4)],
        "unsafe",
        None,
        [[1, None, [], 4, None]],
    )

    # Budget: the third turn is exhausted, or the turns end exactly at budget.
    count += audit(
        _scenario(
            [
                ["START", True, "more", "a"],
                ["NEXT", True, "more", "b"],
                ["NEXT", True, "more", "c"],
            ],
            budget=2,
        ),
        [(0, 3), (5, 8)],
        "budget",
        None,
        [[1, None, [], 3, None], [2, 1, ["cursor"], 3, 2]],
    )
    count += audit(
        _scenario([["START", True, "more", "a"], ["NEXT", True, "more", "b"]], budget=2),
        [(0, 3), (5, 8)],
        "budget",
        None,
        [[1, None, [], 3, None], [2, 1, ["cursor"], 3, 2]],
    )

    # A repeated cursor: the second offer of the same cursor stops the session.
    count += audit(
        _scenario(
            [
                ["START", True, "more", "same"],
                ["NEXT", True, "more", "same"],
                ["NEXT", True, "found", None],
            ]
        ),
        [(0, 2), (3, 5)],
        "repeated",
        None,
        [[1, None, [], 2, None], [2, 1, ["cursor"], 2, 1]],
    )

    # An ID is kept literally: surrounding whitespace is part of it.
    count += audit(
        _scenario([["START", True, "found", None]]),
        [(0, 1)],
        "found",
        None,
        [[1, None, [], 1, None]],
        run=" Run/42#A ",
    )
    return count


def _rejections(solve):
    """Failure cases: every malformed or mismatched audit is rejected."""
    scenario = _scenario(
        [
            ["START", True, "empty", None],
            ["ALTERNATE", True, "more", "page=2"],
            ["NEXT", True, "found", None],
        ]
    )
    calls, _, _ = _replay(scenario)
    rows = _receipts(calls, [(0, 4), (10, 13), (13, 20)])
    assert len(calls) == 3, "test construction"

    def reject(observed, run=_RUN, version=_VERSION, own=scenario):
        return _rejected(
            solve,
            {
                "run": run,
                "version": version,
                "scenario": own,
                "observed": observed,
            },
        )

    def altered(index, position, value):
        """Return the baseline receipts with row ``index`` changed at ``position``."""
        forged = _clone(rows)
        forged[index][position] = value
        return forged

    # Overlap with the previous call, a negative start, a finish before its start.
    count = reject(_receipts(calls, [(0, 4), (3, 13), (13, 20)]))
    count += reject(_receipts(calls, [(0, 4), (10, 13), (12, 20)]))
    count += reject(_receipts(calls, [(-1, 4), (10, 13), (13, 20)]))
    count += reject(_receipts(calls, [(0, 4), (13, 10), (13, 20)]))
    count += reject(_receipts(calls, [(0, 4), (10, 13), (20, 13)]))

    # Duplicate or missing receipts, a wrong order or a wrong number.
    count += reject([rows[0], rows[0]])
    count += reject([rows[0], rows[0], rows[1], rows[2]])
    count += reject([rows[0], rows[1], rows[1], rows[2]])
    count += reject([rows[0], rows[1], rows[2], rows[2]])
    count += reject([rows[0], rows[2], rows[1]])
    count += reject([rows[0], rows[1]])
    count += reject([])
    count += reject(altered(1, 1, 1))
    count += reject(altered(2, 1, 1))
    count += reject(altered(2, 1, 2))

    # Fake run: another, padded or non-string run in a receipt or at the top.
    count += reject(altered(1, 0, "run/42#a"))
    count += reject(altered(2, 0, "run/43#A"))
    count += reject(altered(1, 0, " run/42#A"))
    count += reject(altered(1, 0, None))
    count += reject(altered(1, 0, 7))
    for bad in ("", "   ", "run/42#A ", None, 7, True, ["run/42#A"]):
        count += reject(rows, run=bad)

    # Version change in a receipt or at the top.
    count += reject(altered(2, 2, 8))
    count += reject(altered(0, 2, 6))
    for bad in (7.0, True, "7", None, [7]):
        count += reject(altered(0, 2, bad))
    for bad in (0, -7, True, 7.0, "7", None, [7]):
        count += reject(rows, version=bad)

    # Wrong shapes of the input, of the receipts and of a receipt.
    baseline = {"run": _RUN, "version": _VERSION, "scenario": scenario, "observed": rows}
    for bad in (None, [], "audit", 7, True, [baseline]):
        count += _rejected(solve, bad)
    count += _rejected(solve, {key: value for key, value in baseline.items() if key != "observed"})
    count += _rejected(solve, dict(baseline, extra=None))
    for bad in (None, {}, "rows", True, 7, {"0": rows[0]}, (rows[0],)):
        count += reject(bad)
    for bad in ({"run": _RUN}, "row", None, 7, True, tuple(rows[0]), rows[1][::-1]):
        count += reject([rows[0], bad, rows[2]])
    count += reject([rows[0][:-1], rows[1], rows[2]])
    count += reject([rows[0] + [0], rows[1], rows[2]])

    # Wrong primitive types or values inside a receipt.
    for bad in (1.0, True, "1", None, 0, 2, [1]):
        count += reject(altered(0, 1, bad))
    for bad in ("us-1", "EU-1", 7, None, ["eu-1"]):
        count += reject(altered(1, 3, bad))
    for bad in ("beta", "Alpha", None, 8):
        count += reject(altered(0, 4, bad))
    for bad in (8.0, True, "8", None, 9, 0, -8):
        count += reject(altered(0, 5, bad))
    for bad in (None, "page=3", 7, True, ["page=2"]):
        count += reject(altered(2, 6, bad))
    for bad in ("page=2", "", 0, False):
        count += reject(altered(0, 6, bad))
    for position in (7, 8):
        for bad in (0.0, 4.0, True, False, "0", None, [0]):
            count += reject(altered(0, position, bad))

    # A bool equal to the int it mimics is still not an int.
    tiny = _scenario([["START", True, "failure", None]], limit=1)
    tiny_rows = _receipts(_replay(tiny)[0], [(0, 1)])
    tiny_rows[0][5] = True
    count += _rejected(solve, {"run": _RUN, "version": _VERSION, "scenario": tiny, "observed": tiny_rows})

    # A malformed or a different scenario.
    longer = _scenario([["START", True, "more", "p2"], ["NEXT", True, "found", None]])
    for bad in (
        None,
        [],
        "scenario",
        {},
        dict(scenario, extra=None),
        {key: value for key, value in scenario.items() if key != "turns"},
        _scenario([["START", True, "more", None]]),
        _scenario([["START", 1, "more", "x"]]),
        _scenario([["START", True, "unknown", None]]),
        longer,
    ):
        count += reject(rows, own=bad)

    # Denied, unsafe and exhausted turns produced no execution to reconcile.
    opened = _replay(_scenario([["START", True, "more", "p2"], ["NEXT", True, "more", "p3"]]))[0]
    assert len(opened) == 2, "test construction"
    for own in (
        _scenario(
            [["START", True, "more", "p2"], ["NEXT", False, "more", "p3"], ["NEXT", True, "found", None]]
        ),
        _scenario([["START", True, "more", "p2"], ["START", True, "found", None]]),
    ):
        count += reject(_receipts(opened, [(0, 4), (5, 9)]), own=own)
        count += reject([], own=own)
    demands = [["START", True, "more", "a"], ["NEXT", True, "more", "b"], ["NEXT", True, "more", "c"]]
    afforded = _replay(_scenario(demands))[0]
    assert len(afforded) == 3, "test construction"
    exhausted = _scenario(demands, budget=2)
    count += reject(_receipts(afforded, [(0, 1), (2, 3), (4, 5)]), own=exhausted)
    count += reject(_receipts(afforded[:1], [(0, 1)]), own=exhausted)
    count += reject(_receipts(afforded[:2], [(0, 1), (2, 3)]), own=longer)
    return count
