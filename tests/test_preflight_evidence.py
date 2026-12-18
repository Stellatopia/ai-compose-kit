"""Synthetic #77: preserve earlier calls and bind feedback to the independent reader."""

import json

import pytest
from counted_pages import exercise
from receipt_audit import audit


def choose(feedback):
    return {"fresh": "START", "too_large": "SHRINK", "more": "NEXT", "empty": "ALTERNATE"}[feedback]


@pytest.mark.parametrize("at", [1, 2, 3])
@pytest.mark.parametrize(
    "fault,reason", [(TimeoutError, "auth_timeout"), (ConnectionError, "auth_unavailable")]
)
def test_preflight_failure(at, fault, reason):
    checks = []

    def check():
        checks.append(True)
        if len(checks) == at:
            raise fault("private-record")
        return True

    result = exercise("pages", choose, preflight=check)
    assert len(checks) == at
    assert result["stop"] == reason and result["hit"] is False
    assert len(audit(result)) == len(result["receipts"]) == result["trace"]["executions"] == at - 1
    assert result["trace"]["events"][-1]["state"] == "denied"
    assert "private-record" not in json.dumps(result)


@pytest.mark.parametrize("scenario,lie", [("pages", "empty"), ("empty", "too_large")])
def test_denial_does_not_hide_false_first_feedback(scenario, lie):
    result = exercise(scenario, choose, gate="revoked", at=2)
    assert len(audit(result)) == 1
    result["decisions"][0] = ("START", lie)
    with pytest.raises(ValueError):
        audit(result)


@pytest.mark.parametrize("scenario,count", [("direct", 1), ("empty", 2), ("pages", 3)])
def test_independent_outcomes(scenario, count):
    result = exercise(scenario, choose)
    assert result["hit"] and len(audit(result)) == count
    assert result["receipts"][-1]["outcome"] == ["ok", 1, False]
    for bad in (["ok", True, False], ["ok", 1, 0], ["ok", 0, False], ["ok", 1, True], None):
        result["receipts"][-1]["outcome"] = bad
        with pytest.raises(ValueError):
            audit(result)
