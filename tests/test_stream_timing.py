"""#77 First-token evidence belongs to the same model step, even when denied."""

import time

from counted_pages import exercise
from receipt_audit import audit


def test_stream_and_late_denial():
    def choose(status, on_token):
        on_token()
        time.sleep(0.012)
        on_token()
        return {"fresh": "START", "too_large": "SHRINK"}[status]

    grants = iter([True, False])
    result = exercise("pages", choose, streaming=True, preflight=lambda: next(grants))
    report = audit(result)
    assert result["stop"] == "revoked"
    assert len(report) == 1
    models = result["trace"]["models"]
    assert len(models) == 2
    for model in models:
        assert 0 <= model["first_ms"] <= model["end"] - model["start"] - 8
    assert report[0]["first_ms"] == models[0]["first_ms"]


def test_silent_or_nonstreaming_has_no_fabricated_token():
    assert audit(exercise("direct", lambda status, token: "START", streaming=True))[0]["first_ms"] is None
    assert audit(exercise("direct", lambda status: "START"))[0]["first_ms"] is None
