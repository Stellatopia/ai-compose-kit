"""A counted attempt alone cannot establish a successful read."""

import pytest
from counted_pages import exercise
from receipt_audit import audit


@pytest.mark.parametrize("feedback", ["private-record", "done", "more", "empty"])
def test_feedback_must_match_chain(feedback):
    result = exercise("pages", iter_action())
    result["decisions"][0] = ("START", feedback)
    with pytest.raises(ValueError):
        audit(result)


def iter_action():
    return {"fresh": "START", "too_large": "SHRINK", "more": "NEXT"}.get


@pytest.mark.parametrize("stop,hit", [("done", True), ("done", False), ("revoked", True), ("unknown", False)])
def test_revoked_is_not_success(stop, hit):
    result = exercise("pages", iter_action(), gate="revoked", at=2)
    result.update(stop=stop, hit=hit)
    with pytest.raises(ValueError):
        audit(result)


def test_zero_reads_and_rejected_followup():
    assert audit(exercise("direct", lambda _: "invalid")) == []
    assert len(audit(exercise("pages", lambda _: "START"))) == 1
