"""#77. Invalidate pending proposals at a model boundary, retain real late outcomes."""

import pytest

from ai_compose_kit.request_timeline import Timeline


def pending():
    t = Timeline()
    t.model(0, 1)
    for i, state in enumerate(("requested", "validated", "authorized"), 2):
        t.step(1, state, i)
    return t


def test_cancel_during_backoff():
    t = pending()
    t.step(1, "executing", 5)
    t.step(1, "busy", 6)
    t.step(1, "retry_wait", 7)
    t.model(10, 12, cancelled=True)
    with pytest.raises(ValueError):
        t.step(1, "validated", 13)
    assert t.export()["executions"] == 1
    assert t.export()["events"][-1]["state"] == "cancelled"
    assert t.export()["backoff_ms"] == 3
    with pytest.raises(ValueError):
        t.model(14, 15)


def test_stale_grant():
    t = pending()
    t.model(5, 6)
    with pytest.raises(ValueError):
        t.step(1, "executing", 7)
    t.step(2, "requested", 7)
    assert [(e["state"], e["model_step"]) for e in t.export()["events"][-2:]] == [
        ("superseded", 1),
        ("requested", 2),
    ]


def test_inflight_result_is_not_lost_or_retried():
    t = pending()
    t.step(1, "executing", 5)
    t.model(6, 7, cancelled=True)
    t.step(1, "busy", 9)
    with pytest.raises(ValueError):
        t.step(1, "retry_wait", 10)
    assert t.export()["tool_ms"] == 4
    assert t.export()["events"][-1]["model_step"] == 1


def test_attempt_limit():
    t = pending()
    for attempt in range(2):
        at = 5 + attempt * 5
        t.step(1, "executing", at)
        t.step(1, "busy", at + 1)
        if not attempt:
            t.step(1, "retry_wait", at + 2)
            t.step(1, "validated", at + 3)
            t.step(1, "authorized", at + 4)
    with pytest.raises(ValueError):
        t.step(1, "retry_wait", 12)
    assert t.export()["executions"] == 2
