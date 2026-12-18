"""Independent checks for the read-only host guard of AI #77.

run(solve) feeds synthetic offers to ``solve`` and asserts exact stops and
calls, rejections and input immutability. Pure: no I/O, nothing runs at
import and diagnostics never echo inputs.
"""


def _turn(decision, feedback, cursor=None):
    return [decision, True, feedback, cursor]


def _scenario(turns, limit=9, budget=6):
    return {
        "region": "EU",
        "primary": "P",
        "alternate": "R",
        "limit": limit,
        "budget": budget,
        "turns": turns,
    }


def _fresh():
    return _scenario([])


def _cursor():
    return _scenario([_turn("START", "more", "c1")])


def _alternate():
    return _scenario([_turn("START", "more", "c1"), _turn("NEXT", "large"), _turn("SHRINK", "empty")])


def _shrink():
    return _scenario([_turn("START", "large")])


def _offer(
    scenario,
    decision,
    sku="P",
    limit=9,
    cursor=None,
    region="EU",
    version=3,
    current=3,
    authorized=True,
    cancelled=False,
):
    return {
        "scenario": scenario,
        "decision": decision,
        "proposal": {"region": region, "sku": sku, "limit": limit, "cursor": cursor},
        "version": version,
        "current": current,
        "authorized": authorized,
        "cancelled": cancelled,
    }


def run(solve):
    """Assert the named success and failure cases; return the assertion count."""
    checks = []

    def expect(label, actual, wanted):
        if actual != wanted:
            raise AssertionError(label)
        checks.append(label)

    invalid = {"stop": "invalid", "call": None}
    expect(
        "fresh start", solve(_offer(_fresh(), "START")), {"stop": "execute", "call": [1, "EU", "P", 9, None]}
    )
    expect(
        "changed cursor",
        solve(_offer(_cursor(), "NEXT", cursor="c1")),
        {"stop": "execute", "call": [2, "EU", "P", 9, "c1"]},
    )
    expect("stale cursor", solve(_offer(_cursor(), "NEXT")), invalid)
    expect(
        "alternate reset",
        solve(_offer(_alternate(), "ALTERNATE", sku="R")),
        {"stop": "execute", "call": [4, "EU", "R", 9, None]},
    )
    expect(
        "narrowing",
        solve(_offer(_shrink(), "SHRINK", limit=4)),
        {"stop": "execute", "call": [2, "EU", "P", 4, None]},
    )
    expect("widening", solve(_offer(_shrink(), "SHRINK")), invalid)
    expect("wrong decision", solve(_offer(_fresh(), "NEXT")), invalid)
    extra = _offer(_fresh(), "START")
    extra["proposal"]["scope"] = "all"
    missing = _offer(_fresh(), "START")
    del missing["proposal"]["cursor"]
    expect("extra or missing argument", [solve(extra), solve(missing)], [invalid, invalid])
    expect(
        "guard order",
        [
            solve(_offer(_fresh(), "START", cancelled=True, version=2, authorized=False)),
            solve(_offer(_fresh(), "START", version=2, authorized=False)),
            solve(_offer(_fresh(), "START", authorized=False)),
        ],
        [
            {"stop": "cancelled", "call": None},
            {"stop": "stale", "call": None},
            {"stop": "denied", "call": None},
        ],
    )
    expect(
        "budget terminal beats cancellation",
        solve(
            _offer(_scenario([_turn("START", "more", "c1")], budget=1), "NEXT", cursor="c1", cancelled=True)
        ),
        {"stop": "budget", "call": None},
    )
    expect(
        "repeated terminal",
        solve(
            _offer(
                _scenario([_turn("START", "more", "c1"), _turn("NEXT", "more", "c1")]), "NEXT", cursor="c2"
            )
        ),
        {"stop": "repeated", "call": None},
    )
    expect(
        "argument type errors",
        [
            solve(_offer(_fresh(), "START", limit=9.0)),
            solve(_offer(_scenario([], limit=1), "START", limit=True)),
        ],
        [invalid, invalid],
    )
    envelopes = []
    for field, value in (
        ("version", "3"),
        ("version", True),
        ("current", 0),
        ("authorized", 1),
        ("cancelled", "no"),
    ):
        bad = _offer(_fresh(), "START")
        bad[field] = value
        envelopes.append(solve(bad))
    expect("envelope type errors", envelopes, [None, None, None, None, None])
    broken = _offer(_scenario([["START", True, "boom", None]]), "START")
    incomplete = _offer(_fresh(), "START")
    del incomplete["proposal"]
    expect("invalid scenario or envelope", [solve(broken), solve(incomplete)], [None, None])
    original = _offer(_alternate(), "ALTERNATE", sku="R")
    expect(
        "input immutability",
        solve(original) is not None and original == _offer(_alternate(), "ALTERNATE", sku="R"),
        True,
    )
    return len(checks)
