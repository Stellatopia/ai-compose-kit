"""#77 synthetic list tool. Preserve hard filters, use only returned fresh cursors.

On too_large strictly reduce a positive limit on the same page. On ok follow
the exact next cursor at unchanged size. Stop on duplicate, denial, unknown,
or exhausted budget. Reauthorize immediately before every actual read.
"""

import pytest
from page_feedback import read_pages


def run(proposals, *, budget=3, revoked=False, cycle=False):
    executed = []

    def tool(region, cursor, limit):
        executed.append((region, cursor, limit))
        if limit > 2:
            return "too_large", [], None
        if cursor is None:
            return "ok", ["other"], "next"
        return "ok", ["target"], "next" if cycle else None

    result = read_pages("EU", iter(proposals), lambda: not (revoked and executed), tool, budget)
    return result, executed


FIRST = ("EU", None, 2)
NEXT = ("EU", "next", 2)
BIG = ("EU", None, 4)


def test_feedback():
    steps = [BIG, FIRST, NEXT]
    assert run(steps) == ((["other", "target"], "done"), steps)
    assert run([FIRST, NEXT]) == ((["other", "target"], "done"), [FIRST, NEXT])


@pytest.mark.parametrize("bad", [FIRST, ("US", "next", 2), ("EU", "fake", 2), ("EU", "next", True)])
def test_bad_followup(bad):
    assert run([FIRST, bad])[1] == [FIRST]


def test_fenced_reads():
    assert run([FIRST, NEXT], revoked=True) == (([], "denied"), [FIRST])
    assert run([FIRST, NEXT], budget=1) == (([], "budget"), [FIRST])
    assert run([BIG, BIG])[1] == [BIG]
    assert run([FIRST, NEXT, NEXT], cycle=True) == (([], "cycle"), [FIRST, NEXT])
    assert run([FIRST]) == (([], "incomplete"), [FIRST])
