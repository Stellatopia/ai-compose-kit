"""One logical request has one immutable outcome, including no selection."""

import json
from unittest.mock import Mock
from uuid import uuid4

import pytest
from bridge import catalog_fixture
from buddy import Session

READ = json.dumps({"id": "inventory.lookup", "version": 1, "args": {"sku": "S2"}})


@pytest.mark.parametrize("invalid", ["\ud83d\ude00", "\ud83d", "test\ude00"])
def test_non_scalar_never_reaches_authorization(invalid):
    with catalog_fixture() as (_, client, discover, _):
        rows, rid, action = discover(), uuid4().hex, Mock(return_value="ok")
        assert Session().execute(rid, READ, rows, client, action, call_id="😀") == "ok"
        client.authorize = Mock(wraps=client.authorize)
        client.list_tools = Mock(wraps=client.list_tools)
        with pytest.raises(ValueError):
            Session().execute(rid, READ, rows, client, action, call_id=invalid)
        client.authorize.assert_not_called()
        client.list_tools.assert_not_called()
        action.assert_called_once()


@pytest.mark.parametrize(
    "first,second",
    [
        ("null", READ),
        (READ, "null"),
        ("{}", READ),
        (READ, "{}"),
        ("null", "{}"),
        ("{}", "null"),
    ],
)
def test_no_selection_cannot_reuse_call(first, second):
    with catalog_fixture() as (_, client, discover, _):
        rows, rid, action = discover(), uuid4().hex, Mock(return_value="ok")
        initial = Session().run(rid)
        result = initial.execute(first, rows, client, action, call_id="x")
        duplicate = Session().run(rid)
        repeated = " null\n" if first == "null" else first
        assert duplicate.execute(repeated, rows, client, action, call_id="x") == result
        assert duplicate.receipt() == initial.receipt()
        assert len(initial.receipt()["events"]) == (2 if first == READ else 1)
        other = Session().run(rid)
        with pytest.raises(ValueError):
            other.execute(second, rows, client, action, call_id="x")
        assert not other.receipt()["events"]
        assert action.call_count == int(first == READ)
        assert Session().execute(rid, READ, rows, client, action, call_id="y") == "ok"
        assert action.call_count == 1 + int(first == READ)


def test_two_sessions_racing_abstention_and_action():
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    with catalog_fixture() as (_, client, discover, _):
        rows, rid, action = discover(), uuid4().hex, Mock(return_value="ok")
        barrier = Barrier(2)

        def consume(raw):
            run = Session().run(rid)
            barrier.wait(timeout=10)
            try:
                run.execute(raw, rows, client, action, call_id="x")
            except ValueError as exc:
                assert "conflicting" in str(exc)
                assert not run.receipt()["events"]
                return False
            assert len(run.receipt()["events"]) == (2 if raw == READ else 1)
            return True

        with ThreadPoolExecutor(2) as pool:
            won = list(pool.map(consume, ["null", READ]))
        assert sum(won) == 1
        assert action.call_count == int(won[1])
