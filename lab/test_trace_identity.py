"""Exercise the public Session boundary with a real registry and a counted adapter."""

import json
from unittest.mock import Mock
from uuid import uuid4

import pytest
from bridge import catalog_fixture
from buddy import Session
from s02 import ToolInvokeError


def request(item):
    return json.dumps({"id": "inventory.lookup", "version": 1, "args": {"sku": item}})


@pytest.mark.parametrize("size", [123, 124, 128])
def test_run_and_call_correlation(size):
    with catalog_fixture() as (admin, client, discover, _):
        rows = discover()
        rid = uuid4().hex.ljust(size, "r")
        adapter = Mock(side_effect=lambda _name, _version, args: args["sku"])
        all_ids = set()
        for index, call in enumerate(("a", "b"), 1):
            sku = "S" + str(index)
            run = Session().run(rid)
            assert run.execute(request(sku), rows, client, adapter, call_id=call) == sku
            events = run.receipt()["events"]
            assert [e["run_id"] for e in events] == [rid, rid]
            root, child = events
            assert child["parent_id"] == root["event_id"]
            all_ids.update(e["event_id"] for e in events)
            assert len(all_ids) == index * 2
            duplicate = Session().run(rid)
            assert duplicate.execute(request(sku), rows, client, adapter, call_id=call) == sku
            assert duplicate.receipt()["events"] == events
            assert adapter.call_count == index
        admin.grant("guest", "inventory.lookup", "invoke", False)
        with pytest.raises(ToolInvokeError, match="TOOL_DENIED"):
            Session().execute(rid, request("S2"), rows, client, adapter, call_id="b")
        assert adapter.call_count == 2


@pytest.mark.parametrize("rid", ["x" * 129, "not valid", "sk-private", ""])
def test_bad_identity_rejected_before_authorization(rid):
    client, action = Mock(), Mock()
    with pytest.raises(ValueError):
        Session().execute(rid, request("S1"), [{"id": "inventory.lookup", "version": 1}], client, action)
    assert not client.mock_calls
    action.assert_not_called()


def test_long_abstention_still_has_a_trace():
    run = Session().run("s" * 128)
    assert run.execute("null", [], Mock()) is None
    assert run.receipt()["events"][0]["status"] == "ok"
