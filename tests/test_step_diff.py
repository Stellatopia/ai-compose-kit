"""#77 Show changes without exposing the original tool parameters."""

import json

import pytest
from counted_pages import exercise
from receipt_audit import audit


def read(case):
    return exercise(case, {"fresh": "START", "too_large": "SHRINK", "more": "NEXT", "empty": "ALTERNATE"}.get)


@pytest.mark.parametrize(
    "case,changes",
    [
        ("pages", [[], ["limit"], ["cursor"]]),
        ("empty", [[], ["sku"]]),
        ("direct", [[]]),
    ],
)
def test_changed_keys(case, changes):
    result = read(case)
    report = audit(result)
    assert [e["changed"] for e in report] == changes
    for step, model in zip(report, result["trace"]["models"], strict=True):
        assert step["model_step"] == model["model_step"]
        assert step["model_ms"] == model["end"] - model["start"]
        assert step["first_ms"] == model["first_ms"]
        assert step["run_id"] == result["trace"]["run_id"]
    assert all(
        secret not in json.dumps(report) for secret in ("page_B", "R77", "R88", "EU", "private-record")
    )


@pytest.mark.parametrize("change", ["swap", "negative", "late_token", "overlap", "short"])
def test_inconsistent_model_trace(change):
    result = read("pages")
    models = result["trace"]["models"]
    if change == "swap":
        models.reverse()
    elif change == "negative":
        models[0]["start"] = models[0]["end"] + 1
    elif change == "late_token":
        models[0]["first_ms"] = models[0]["end"] + 1
    elif change == "overlap":
        models[1]["start"] = 0
    else:
        models.pop()
    with pytest.raises(ValueError):
        audit(result)
