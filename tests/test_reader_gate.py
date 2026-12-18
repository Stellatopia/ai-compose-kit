"""The host must recheck each read against a discovery-bound capability."""

import pytest
from counted_pages import exercise
from receipt_audit import audit


def choose(status):
    return {"fresh": "START", "too_large": "SHRINK", "more": "NEXT"}[status]


@pytest.mark.parametrize("allowed", [False, None, 1, "yes"])
def test_explicit_permission_only(allowed):
    result = exercise("pages", choose, preflight=lambda: allowed)
    assert result["stop"] == "revoked"
    assert audit(result) == []


@pytest.mark.parametrize("admitted", [1, 2, 3])
def test_recheck_after_feedback(admitted):
    checks = iter([True] * admitted + [False])
    result = exercise("pages", choose, preflight=lambda: next(checks))
    assert len(audit(result)) == admitted
    assert result["hit"] is (admitted == 3)


def test_cancel_before_external_check():
    def forbidden():
        pytest.fail("cancelled requests must not make another request")

    assert audit(exercise("pages", choose, preflight=forbidden, gate="cancelled", at=1)) == []
