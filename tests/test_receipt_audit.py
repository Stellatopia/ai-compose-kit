"""#77 Bind independent synthetic execution records to their model decisions."""

import json

import pytest
from counted_pages import exercise
from receipt_audit import audit


def run(case="pages", **options):
    actions = {"fresh": "START", "too_large": "SHRINK", "more": "NEXT", "empty": "ALTERNATE"}
    return exercise(case, actions.get, **options)


@pytest.mark.parametrize(
    "case, sequence",
    [("pages", ["START", "SHRINK", "NEXT"]), ("empty", ["START", "ALTERNATE"]), ("direct", ["START"])],
)
def test_join(case, sequence):
    report = audit(run(case))
    assert [r["action"] for r in report] == sequence
    assert [r["call_id"] for r in report] == list(range(1, len(sequence) + 1))
    assert all(r["elapsed_ms"] >= 0 for r in report)
    assert not any(value in json.dumps(report) for value in ("R77", "R88", "page_B", "private-record"))


@pytest.mark.parametrize("gate", ["revoked", "stale", "cancelled"])
def test_no_receipt_after_stop(gate):
    result = run(gate=gate, at=2)
    assert len(audit(result)) == 1
    result["receipts"].append(dict(result["receipts"][0], call_id=2))
    with pytest.raises(ValueError):
        audit(result)


@pytest.mark.parametrize(
    "index,key,value",
    [
        (0, "call_id", True),
        (1, "call_id", 1),
        (0, "run_id", "other"),
        (1, "limit", 4),
        (2, "limit", True),
        (2, "cursor", "injected"),
        (0, "sku", "R88"),
        (2, "region", "other"),
        (1, "body", "private-record"),
    ],
)
def test_same_count_wrong_evidence(index, key, value):
    result = run()
    result["receipts"][index][key] = value
    with pytest.raises(ValueError):
        audit(result)
