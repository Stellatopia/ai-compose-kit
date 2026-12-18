"""Regression examples for the bounded paging session of AI #77.

``run(solve)`` feeds business scenarios and malformed inputs to the passed
``solve`` and asserts the exact outputs, raising AssertionError on any
difference or on mutation of the caller's data. Nothing runs on import.
"""


def _scenario(turns, **overrides):
    """Return a fresh valid scenario around ``turns`` with optional overrides."""
    case = {
        "region": "EU",
        "primary": "R77",
        "alternate": "R88",
        "limit": 5,
        "budget": 6,
        "turns": turns,
    }
    case.update(overrides)
    return case


def _result(calls, stop, following=None):
    """Return an expected session output."""
    return {"calls": calls, "stop": stop, "next": following}


def _expect(solve, name, case, expected):
    """Raise AssertionError unless ``solve(case)`` returns ``expected``; return 1."""
    actual = solve(case)
    if actual != expected:
        raise AssertionError(f"{name}: expected {expected!r}, got {actual!r}")
    return 1


def run(solve):
    """Assert the scenarios and negative cases on ``solve``; return the check count."""
    shrunk = [
        [1, "EU", "R77", 5, None],
        [2, "EU", "R77", 2, None],
        [3, "EU", "R77", 2, "p7"],
    ]
    scenarios = [
        (
            "found after shrink and next",
            [["START", True, "large", None], ["SHRINK", True, "more", "p7"], ["NEXT", True, "found", None]],
            {},
            _result(shrunk, "found"),
        ),
        (
            "denied second call",
            [["START", True, "large", None], ["SHRINK", False, "found", None]],
            {},
            _result([[1, "EU", "R77", 5, None]], "denied"),
        ),
        (
            "alternate then found",
            [["START", True, "empty", None], ["ALTERNATE", True, "found", None]],
            {},
            _result([[1, "EU", "R77", 5, None], [2, "EU", "R88", 5, None]], "found"),
        ),
        (
            "repeated cursor",
            [["START", True, "large", None], ["SHRINK", True, "more", "p7"], ["NEXT", True, "more", "p7"]],
            {},
            _result(shrunk, "repeated"),
        ),
        (
            "budget stops before a further call",
            [["START", True, "large", None], ["SHRINK", True, "found", None]],
            {"budget": 1},
            _result([[1, "EU", "R77", 5, None]], "budget"),
        ),
        (
            "waiting names the next expected decision",
            [["START", True, "large", None]],
            {},
            _result([[1, "EU", "R77", 5, None]], "waiting", "SHRINK"),
        ),
        (
            "unknown decision is unsafe and makes no call",
            [["START", True, "more", "p1"], ["LATER", True, "found", None]],
            {},
            _result([[1, "EU", "R77", 5, None]], "unsafe"),
        ),
        (
            "halving reaches the minimum",
            [
                ["START", True, "large", None],
                ["SHRINK", True, "large", None],
                ["SHRINK", True, "large", None],
            ],
            {},
            _result(
                [[1, "EU", "R77", 5, None], [2, "EU", "R77", 2, None], [3, "EU", "R77", 1, None]], "minimum"
            ),
        ),
        (
            "empty without an alternate",
            [["START", True, "empty", None]],
            {"alternate": None},
            _result([[1, "EU", "R77", 5, None]], "empty"),
        ),
        (
            "empty again on the alternate",
            [["START", True, "empty", None], ["ALTERNATE", True, "empty", None]],
            {},
            _result([[1, "EU", "R77", 5, None], [2, "EU", "R88", 5, None]], "empty"),
        ),
        ("failure", [["START", True, "failure", None]], {}, _result([[1, "EU", "R77", 5, None]], "failure")),
        ("no turns waits for START", [], {}, _result([], "waiting", "START")),
        (
            "arbitrary bindings halve down",
            [
                ["START", True, "large", None],
                ["SHRINK", True, "large", None],
                ["SHRINK", True, "large", None],
            ],
            {"region": "APAC", "primary": "SKU-1", "alternate": "SKU-2", "limit": 7},
            _result(
                [[1, "APAC", "SKU-1", 7, None], [2, "APAC", "SKU-1", 3, None], [3, "APAC", "SKU-1", 1, None]],
                "minimum",
            ),
        ),
        (
            "a cursor repeats only within the same sku",
            [
                ["START", True, "more", "p7"],
                ["NEXT", True, "empty", None],
                ["ALTERNATE", True, "more", "p7"],
                ["NEXT", True, "found", None],
            ],
            {},
            _result(
                [
                    [1, "EU", "R77", 5, None],
                    [2, "EU", "R77", 5, "p7"],
                    [3, "EU", "R88", 5, None],
                    [4, "EU", "R88", 5, "p7"],
                ],
                "found",
            ),
        ),
        (
            "terminal reason wins on the final budget call",
            [["START", True, "large", None], ["SHRINK", True, "found", None]],
            {"budget": 2},
            _result([[1, "EU", "R77", 5, None], [2, "EU", "R77", 2, None]], "found"),
        ),
        (
            "budget when the turns end after the final call",
            [["START", True, "large", None], ["SHRINK", True, "more", "p7"]],
            {"budget": 2},
            _result([[1, "EU", "R77", 5, None], [2, "EU", "R77", 2, None]], "budget"),
        ),
        (
            "large keeps the same cursor",
            [["START", True, "more", "p7"], ["NEXT", True, "large", None], ["SHRINK", True, "found", None]],
            {},
            _result(
                [[1, "EU", "R77", 5, None], [2, "EU", "R77", 5, "p7"], [3, "EU", "R77", 2, "p7"]], "found"
            ),
        ),
    ]
    checked = 0
    for name, turns, overrides, expected in scenarios:
        checked += _expect(solve, name, _scenario(turns, **overrides), expected)
    negatives = [
        ("extra key", _scenario([], extra=1)),
        ("missing key", {key: value for key, value in _scenario([]).items() if key != "budget"}),
        ("alternate equals primary", _scenario([], alternate="R77")),
        ("blank alternate", _scenario([], alternate=" ")),
        ("non-string alternate", _scenario([], alternate=5)),
        ("blank region", _scenario([], region="")),
        ("limit zero", _scenario([], limit=0)),
        ("limit above 100", _scenario([], limit=101)),
        ("bool limit", _scenario([], limit=True)),
        ("float limit", _scenario([], limit=5.0)),
        ("budget zero", _scenario([], budget=0)),
        ("budget above 8", _scenario([], budget=9)),
        ("bool budget", _scenario([], budget=True)),
        ("float budget", _scenario([], budget=2.0)),
        ("tuple turns", _scenario(())),
        ("thirteen turns", _scenario([["NEXT", True, "more", "p1"]] * 13)),
        ("tuple turn", _scenario([("START", True, "found", None)])),
        ("short turn", _scenario([["START", True, "found"]])),
        ("long turn", _scenario([["START", True, "found", None, 1]])),
        ("blank decision", _scenario([[" ", True, "found", None]])),
        ("non-string decision", _scenario([[7, True, "found", None]])),
        ("int allowed", _scenario([["START", 1, "found", None]])),
        ("string allowed", _scenario([["START", "true", "found", None]])),
        ("unknown feedback", _scenario([["START", True, "ok", None]])),
        ("null feedback", _scenario([["START", True, None, None]])),
        ("more without a cursor", _scenario([["START", True, "more", None]])),
        ("more with a blank cursor", _scenario([["START", True, "more", " "]])),
        ("found with a cursor", _scenario([["START", True, "found", "p7"]])),
        ("empty with a cursor", _scenario([["START", True, "empty", "p7"]])),
        (
            "malformed feedback after a stop",
            _scenario([["START", True, "found", None], ["NEXT", True, "ok", None]]),
        ),
        ("short turn after a stop", _scenario([["START", True, "found", None], ["NEXT"]])),
        ("int allowed after a stop", _scenario([["START", True, "found", None], ["NEXT", 1, "more", "p1"]])),
        ("null input", None),
        ("list input", []),
    ]
    for name, case in negatives:
        checked += _expect(solve, name, case, None)
    turns = [["START", True, "large", None], ["SHRINK", True, "more", "p7"], ["NEXT", True, "found", None]]
    original = _scenario(turns)
    untouched = _scenario([list(turn) for turn in turns])
    solve(original)
    if original != untouched:
        raise AssertionError("caller data was mutated")
    return checked + 1
