import json

import pytest

from ai_compose_kit.request_timeline import Timeline


def test_gap_union_retry_and_denial():
    t = Timeline()
    t.model(0, 350, first=120)
    t.step(1, "requested", 350)
    t.step(1, "rejected", 370)
    t.model(400, 600)
    t.step(2, "requested", 600)
    t.step(2, "validated", 605)
    t.step(2, "authorized", 620)
    t.step(2, "executing", 620)
    t.step(2, "busy", 820)
    t.step(2, "retry_wait", 820)
    t.step(2, "validated", 920)
    t.step(2, "authorized", 940)
    t.step(2, "executing", 940)
    t.step(2, "ok", 1540)
    t.model(1550, 1800, first=1670)
    view = t.export()
    assert view["gaps_ms"] == [30, 10]
    assert view["tool_ms"] == 800
    assert view["requested"] == 2 and view["executions"] == 2
    assert [m["first_ms"] for m in view["models"]] == [120, None, 120]
    assert view["events"][-1]["attempt"] == 2
    assert view["events"][1]["executed"] is False
    view["events"].clear()
    assert t.export()["events"]


def test_overlap():
    t = Timeline()
    t.model(0, 20)
    for call_id in (1, 2):
        t.step(call_id, "requested", 20)
    t.step(1, "rejected", 40)
    t.step(2, "rejected", 50)
    t.model(60, 80)
    assert t.export()["gaps_ms"] == [10]


def test_invalid_and_cancelled():
    t = Timeline()
    t.model(0, 10)
    for bad in (True, -1, 1.1):
        with pytest.raises(ValueError):
            t.step(bad, "requested", 10)
    t.step(1, "requested", 10)
    with pytest.raises(ValueError):
        t.step(1, "requested", 11)
    with pytest.raises(ValueError):
        t.step(1, "executing", 12)
    with pytest.raises(ValueError):
        t.step(1, "secret-canary", 13)
    with pytest.raises(ValueError):
        t.model(14, 20, first=21)
    t.step(1, "validated", 14)
    t.step(1, "denied", 16)
    with pytest.raises(ValueError):
        t.step(1, "authorized", 17)
    t.model(18, 21, cancelled=True)
    assert t.export()["executions"] == 0
    assert "canary" not in json.dumps(t.export())


def test_stop_on_unknown_and_never_export_unvalidated_payloads():
    t = Timeline()
    t.model(0, 5)
    for at, state in enumerate(["requested", "validated", "authorized", "executing", "unknown"], 5):
        t.step(1, state, at)
    with pytest.raises(ValueError):
        t.step(1, "retry_wait", 11)
    with pytest.raises(ValueError):
        t.step(1, "requested", 11)
    with pytest.raises(ValueError):
        t.model(11, 12, cancelled="private")
    assert t.export()["executions"] == 1
    assert Timeline().run_id != t.run_id


def test_revoke_on_retry():
    t = Timeline()
    t.model(0, 1)
    for at, state in enumerate(
        ["requested", "validated", "authorized", "executing", "busy", "retry_wait", "validated", "denied"], 1
    ):
        t.step(1, state, at)
    assert t.export()["executions"] == 1
    assert t.export()["events"][-1]["executed"] is False
