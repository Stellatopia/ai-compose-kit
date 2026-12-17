"""#77 Aggregate counts alone are not evidence of admission and execution."""

import pytest
from counted_pages import exercise
from receipt_audit import audit


@pytest.mark.parametrize(
    "case", ["unauthorized", "duplicated", "skipped", "reordered", "missing", "extra", "tamper", "bool_id"]
)
def test_modified_history(case):
    result = exercise("direct", lambda _: "START")
    trace = result["trace"]
    events = trace["events"]
    if case == "unauthorized":
        events[2]["state"] = "denied"
    elif case == "duplicated":
        events.insert(1, dict(events[0]))
    elif case == "skipped":
        events.pop(2)
    elif case == "reordered":
        events[1], events[2] = events[2], events[1]
    elif case == "missing":
        events.pop(3)
    elif case == "extra":
        trace["models"].append(dict(trace["models"][0]))
        trace["requested"] += 1
    elif case == "tamper":
        trace["tool_ms"] += 10
    else:
        events[2]["call_id"] = True
    with pytest.raises(ValueError):
        audit(result)


def test_untrusted_run_id_is_not_exported():
    result = exercise("direct", lambda _: "START")
    result["trace"]["run_id"] = result["receipts"][0]["run_id"] = "private-record"
    with pytest.raises(ValueError):
        audit(result)


def test_unexecuted_step_also_needs_a_consistent_trace():
    result = exercise("pages", lambda _: "START", gate="revoked", at=1)
    result["trace"]["models"][0]["first_ms"] = -1
    with pytest.raises(ValueError):
        audit(result)
