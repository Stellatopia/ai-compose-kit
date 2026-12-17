"""#77 one timeline per request, independent synthetic reader and bounded decisions."""

import json

import pytest
from counted_pages import exercise


@pytest.mark.parametrize(
    "scenario, actions, stop, count",
    [
        ("pages", ["START", "SHRINK", "NEXT"], "done", 3),
        ("empty", ["START", "ALTERNATE"], "done", 2),
        ("direct", ["START"], "done", 1),
        ("pages", ["START", "START"], "invalid", 1),
        ("direct", ["null"], "invalid", 0),
        ("empty", ["START", "NEXT"], "invalid", 1),
    ],
)
def test_decisions(scenario, actions, stop, count):
    seq = iter(actions)
    result = exercise(scenario, lambda _: next(seq))
    assert result["stop"] == stop
    assert len(result["receipts"]) == result["trace"]["executions"] == count
    assert all(r["run_id"] == result["trace"]["run_id"] for r in result["receipts"])
    assert result["hit"] is (stop == "done")
    assert "private-record" not in json.dumps(result)


@pytest.mark.parametrize("gate", ["revoked", "cancelled", "stale"])
@pytest.mark.parametrize("at", [1, 2, 3])
def test_gate(gate, at):
    seq = iter(["START", "SHRINK", "NEXT"])
    r = exercise("pages", lambda _: next(seq), gate=gate, at=at)
    assert r["stop"] == gate and not r["hit"]
    assert r["trace"]["requested"] == at
    assert r["trace"]["executions"] == len(r["receipts"]) == at - 1
    assert r["trace"]["events"][-1]["executed"] is False
