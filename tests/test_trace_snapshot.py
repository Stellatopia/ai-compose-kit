"""An accepted event stays immutable across all caller-owned views."""

import json
from copy import deepcopy
from pathlib import Path

import pytest

from ai_compose_kit.telemetry import TraceStore


@pytest.mark.parametrize("boundary", ["input", "query", "summary"])
def test_snapshot_integrity(boundary):
    fixture = json.loads((Path(__file__).parents[1] / "specs/observability/fixtures/trace.json").read_text())
    scope, run = tuple(fixture["scope"]), fixture["run_id"]
    store = TraceStore(scope)
    event = fixture["model"]
    event["cost"] = {"amount": "0.0125", "currency": "USD", "source": "provider"}
    original = deepcopy(event)
    for item in (fixture["root"], event):
        assert store.ingest(item, scope=scope) == "inserted"
    before = store.export()
    if boundary == "summary":
        view = store.summarize(run, scope=scope)
    else:
        view = event if boundary == "input" else store.query(run, scope=scope)[1]
        view["usage"].update(raw="synthetic", input_tokens=-42)
    view["cost"].update(amount="-1", raw="synthetic")
    assert store.export() == before
    assert store.query(run, scope=scope)[1] == original
    summary = store.summarize(run, scope=scope)
    assert summary["input_tokens"] == 0 and summary["cost"] == original["cost"]
    assert store.ingest(original, scope=scope) == "unchanged"


@pytest.mark.parametrize("field", ["usage", "cost", "event_id", "run_id", "parent_id"])
@pytest.mark.parametrize("prefix", ["Bearer ", "", "https://example.invalid/?key="])
def test_untrusted_text_rejected_before_export(field, prefix):
    from ai_compose_kit.errors import DefinitionError

    data = json.loads((Path(__file__).parents[1] / "specs/observability/fixtures/trace.json").read_text())
    scope = tuple(data["scope"])
    store = TraceStore(scope)
    store.ingest(data["root"], scope=scope)
    before = store.export()
    value = prefix + data["canary"]
    event = deepcopy(data["model"] if field not in ("run_id", "event_id") else data["root"])
    if field == "cost":
        event["cost"] = {"amount": "1", "currency": "USD", "source": value}
    elif field == "usage":
        event["usage"]["source"] = value
    elif field == "parent_id":
        event[field] = value
    else:
        event.update(event_id="another-root", run_id="another-run")
        event[field] = value
    with pytest.raises(DefinitionError) as failure:
        store.ingest(event, scope=scope)
    assert data["canary"] not in str(failure.value)
    assert store.export() == before
    assert store.ingest(data["model"], scope=scope) == "inserted"
