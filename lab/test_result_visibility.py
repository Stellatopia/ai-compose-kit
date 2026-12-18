"""The registry may still allow a tool after its underlying document is withdrawn."""

import json
from unittest.mock import Mock
from uuid import uuid4

import pytest
from bridge import catalog_fixture
from buddy import Session, VisibleResult
from s02 import ToolInvokeError

RAW = json.dumps({"id": "inventory.lookup", "version": 1, "args": {"sku": "S1"}})


@pytest.mark.parametrize("after", [False, None, 1, TimeoutError("sensitive")])
def test_result_withdrawal_follows_cached_call(after):
    with catalog_fixture() as (admin, client, discover, _):
        rid, rows = uuid4().hex, discover()
        check = Mock(side_effect=[True, True, after])
        value = {"source": {"revision": 1}}
        adapter = Mock(return_value=VisibleResult(value, check))
        first = Session().execute(rid, RAW, rows, client, adapter)
        first["source"]["revision"] = 3
        # A new Session, omitting the adapter, cannot strip the original policy.
        assert Session().execute(rid, RAW, rows, client) == {"source": {"revision": 1}}
        denied = Session().run(rid)
        with pytest.raises(ToolInvokeError, match="RESULT_DENIED"):
            denied.execute(RAW, rows, client, adapter)
        assert denied.receipt()["events"] == []
        admin.grant("guest", "inventory.lookup", "invoke", False)
        with pytest.raises(ToolInvokeError, match="TOOL_DENIED"):
            Session().execute(rid, RAW, rows, client)
        assert check.call_count == 3
        assert all(c.args == ({"source": {"revision": 1}},) for c in check.call_args_list)
        adapter.assert_called_once()


def test_initial_denial_is_terminal_and_does_not_repeat_action():
    with catalog_fixture() as (_, client, discover, _):
        rid, rows = uuid4().hex, discover()
        adapter = Mock(return_value=VisibleResult("hidden", lambda _: False))
        run = Session().run(rid)
        with pytest.raises(ToolInvokeError, match="RESULT_DENIED"):
            run.execute(RAW, rows, client, adapter)
        assert run.receipt()["events"][-1]["status"] == "failed"
        with pytest.raises(ValueError, match="unknown"):
            Session().execute(rid, RAW, rows, client, adapter)
        adapter.assert_called_once()
