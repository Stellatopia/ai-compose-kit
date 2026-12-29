from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from threading import Barrier
from unittest.mock import Mock
from uuid import UUID

import psycopg
import pytest
import test_postgresql_contract as contract
from test_expert_creation import DECISION, P1
from test_postgresql_contract import bundle

from ai_compose_kit.agent_identity import ApprovedRequest, bind, lookup
from ai_compose_kit.errors import DefinitionError
from ai_compose_kit.expert_creation import Lookup, create_expert
from ai_compose_kit.migrate import expected_history, open_connection

disposable_env = contract.disposable_env
pg_store_db = contract.store_db

REQUEST = ApprovedRequest("app", "request", "candidate-1", "ack-analyst", 2, "private-1")


class Connection:
    """Scripted transaction for checking operation order without a database."""

    def __init__(self):
        self.rows = []
        self.writes = []
        self.commits = 0
        self.history = expected_history()
        self.revision = (bundle("ack-analyst", 2),)
        self.existing = None

    def execute(self, sql, params=()):
        if sql.startswith("SELECT version"):
            self.rows = self.history
        elif sql.startswith("SELECT bundle"):
            self.rows = [self.revision] if self.revision else []
        elif sql.startswith("SELECT instance_id"):
            self.rows = [self.existing] if self.existing else []
        elif sql.startswith("INSERT"):
            self.writes.append(params)
            self.rows = [(params[0],)] if not self.existing else []
        else:
            assert sql.startswith("SET ")
        return self

    def fetchall(self):
        return self.rows

    def fetchone(self):
        return self.rows[0] if self.rows else None

    def commit(self):
        self.commits += 1


@pytest.fixture
def connection(monkeypatch):
    conn = Connection()
    monkeypatch.setattr("ai_compose_kit.migrate.open_connection", lambda _: conn)
    conn.closed = False
    conn.close = lambda: None
    conn.rollback = lambda: None
    return conn


def test_lookup_miss_bind_reconnect(monkeypatch):
    connections = []

    def connect(_):
        conn = Connection()
        conn.closed = False
        conn.close = lambda: setattr(conn, "closed", True)
        conn.rollback = lambda: None
        connections.append(conn)
        return conn

    monkeypatch.setattr("ai_compose_kit.migrate.open_connection", connect)
    assert lookup("fixture", REQUEST) is None
    assert not connections[0].writes
    first = bind("fixture", REQUEST)
    assert len(connections[1].writes) == 1
    stored = connections[1].writes[0]

    def reconnect(info):
        conn = connect(info)
        conn.existing = (stored[0], *stored[3:])
        return conn

    monkeypatch.setattr("ai_compose_kit.migrate.open_connection", reconnect)
    assert lookup("fixture", REQUEST) == first
    assert len(connections) == 3
    assert all(conn.closed and conn.commits == 1 for conn in connections)
    assert not connections[2].writes


@pytest.mark.parametrize(
    "change",
    [
        {"private_ref": "private-2"},
        {"candidate_version": "candidate-2"},
        {"definition_id": "ack-other"},
        {"revision": 1},
    ],
)
def test_lookup_conflict_preserves_original(connection, change):
    connection.existing = (UUID(int=1), "candidate-1", "ack-analyst", 2, "private-1")
    original = lookup("fixture", REQUEST)
    changed = replace(REQUEST, **change)
    connection.revision = (bundle(changed.definition_id, changed.revision),)
    with pytest.raises(DefinitionError) as raised:
        lookup("fixture", changed)
    assert raised.value.code == "REVISION_CONFLICT"
    connection.revision = (bundle("ack-analyst", 2),)
    assert lookup("fixture", REQUEST) == original
    assert not connection.writes and connection.commits == 2


@pytest.mark.parametrize("present", [False, True])
@pytest.mark.parametrize("failure", ["connect", "select", "commit"])
def test_lookup_storage_failure(connection, monkeypatch, present, failure):
    if present:
        connection.existing = (UUID(int=1), "candidate-1", "ack-analyst", 2, "private-1")
        assert lookup("fixture", REQUEST).instance_id == UUID(int=1)

    def disconnect(*args, **kwargs):
        raise psycopg.OperationalError("disconnected")

    if failure == "connect":
        monkeypatch.setattr(psycopg, "connect", disconnect)
        monkeypatch.setattr("ai_compose_kit.migrate.open_connection", open_connection)
    elif failure == "select":
        execute = connection.execute

        def interrupted(sql, params=()):
            if sql.startswith("SELECT instance_id"):
                disconnect()
            return execute(sql, params)

        monkeypatch.setattr(connection, "execute", interrupted)
    else:
        monkeypatch.setattr(connection, "commit", disconnect)
    with pytest.raises(DefinitionError) as raised:
        lookup("fixture", REQUEST)
    assert raised.value.code == "STORAGE_ERROR"
    assert not connection.writes


def test_create_and_retry(connection):
    first = bind("fixture", REQUEST)
    assert isinstance(first.instance_id, UUID)
    assert first.request == REQUEST
    assert connection.writes == [
        (first.instance_id, "app", "request", "candidate-1", "ack-analyst", 2, "private-1")
    ]
    connection.existing = (first.instance_id, "candidate-1", "ack-analyst", 2, "private-1")
    assert bind("fixture", REQUEST) == first
    assert len(connection.writes) == 1
    assert connection.commits == 2


@pytest.mark.parametrize(
    "change",
    [
        {"application": " "},
        {"request_ref": ""},
        {"candidate_version": None},
        {"definition_id": "bad"},
        {"revision": True},
        {"private_ref": "bad\x00ref"},
        {"private_ref": "x" * 513},
        {"request_ref": " request"},
        {"application": "\ud800"},
    ],
)
def test_invalid_before_connect(monkeypatch, change):
    monkeypatch.setattr("ai_compose_kit.migrate.open_connection", lambda _: pytest.fail("connected"))
    with pytest.raises(DefinitionError) as raised:
        bind("fixture", replace(REQUEST, **change))
    assert raised.value.code == "INVALID_INPUT"


@pytest.mark.parametrize(
    "change",
    [
        {"candidate_version": "candidate-2"},
        {"private_ref": "private-2"},
        {"definition_id": "ack-other"},
        {"revision": 1},
    ],
)
def test_changed_request_before_write(connection, change):
    connection.existing = (UUID(int=1), "candidate-1", "ack-analyst", 2, "private-1")
    changed = replace(REQUEST, **change)
    connection.revision = (bundle(changed.definition_id, changed.revision),)
    with pytest.raises(DefinitionError) as raised:
        bind("fixture", changed)
    assert raised.value.code == "REVISION_CONFLICT"
    assert not connection.writes and not connection.commits


@pytest.mark.parametrize("state", ["missing_revision", "corrupt_revision", "old", "tampered", "empty"])
@pytest.mark.parametrize("operation", [bind, lookup])
def test_missing_or_corrupt_before_write(connection, state, operation):
    code = "STORAGE_ERROR"
    if state == "missing_revision":
        connection.revision = None
        code = "NOT_FOUND"
    elif state == "corrupt_revision":
        connection.revision = (bundle("ack-analyst", 1),)
    elif state == "old":
        connection.history = connection.history[:1]
    elif state == "tampered":
        connection.history[0] = (connection.history[0][0], "0" * 64)
    else:
        connection.history = []
    with pytest.raises(DefinitionError) as raised:
        operation("fixture", REQUEST)
    assert raised.value.code == code
    assert not connection.writes and not connection.commits


def test_losing_insert_rechecks_winner(connection, monkeypatch):
    original = connection.execute

    def race(sql, params=()):
        if sql.startswith("INSERT"):
            connection.existing = (UUID(int=1), "candidate-1", "ack-analyst", 2, "private-1")
        return original(sql, params)

    monkeypatch.setattr(connection, "execute", race)
    assert bind("fixture", REQUEST).instance_id == UUID(int=1)
    assert connection.commits == 1


def test_private_collision_without_request_winner(connection, monkeypatch):
    original = connection.execute

    def collision(sql, params=()):
        result = original(sql, params)
        if sql.startswith("INSERT"):
            connection.rows = []
        return result

    monkeypatch.setattr(connection, "execute", collision)
    with pytest.raises(DefinitionError) as raised:
        bind("fixture", REQUEST)
    assert raised.value.code == "REVISION_CONFLICT"
    assert len(connection.writes) == 1 and not connection.commits


def test_postgres_bindings(pg_store_db):
    pg, runtime, _, _, store, _, _ = pg_store_db
    assert store.import_bundle(bundle("ack-analyst", 2)) in {"created", "unchanged"}
    assert store.import_bundle(bundle("ack-analyst", 1)) in {"created", "unchanged"}
    assert lookup(runtime, REQUEST) is None
    with pg.connect(runtime, connect_timeout=5) as conn:
        assert conn.execute(
            "SELECT count(*) FROM ai_compose_kit.agent_identity WHERE application=%s AND request_ref=%s",
            (REQUEST.application, REQUEST.request_ref),
        ).fetchone() == (0,)
    first = bind(runtime, REQUEST)
    assert lookup(runtime, REQUEST) == first
    with pytest.raises(DefinitionError) as raised:
        lookup(runtime, replace(REQUEST, private_ref="private-2"))
    assert raised.value.code == "REVISION_CONFLICT"
    assert lookup(runtime, REQUEST) == first
    assert bind(runtime, REQUEST) == first
    second = bind(runtime, replace(REQUEST, request_ref="other", private_ref="private-2"))
    assert first.instance_id != second.instance_id
    for change, code in [
        ({"candidate_version": "other"}, "REVISION_CONFLICT"),
        ({"revision": 1}, "REVISION_CONFLICT"),
        ({"revision": 3}, "NOT_FOUND"),
        ({"request_ref": "new"}, "REVISION_CONFLICT"),
        ({"application": "another"}, "REVISION_CONFLICT"),
    ]:
        with pytest.raises(DefinitionError) as raised:
            bind(runtime, replace(REQUEST, **change))
        assert raised.value.code == code
    assert bind(runtime, REQUEST) == first
    with pg.connect(runtime, connect_timeout=5) as conn:
        rows = conn.execute(
            "SELECT instance_id, revision, private_ref FROM ai_compose_kit.agent_identity WHERE request_ref IN ('request', 'other', 'new')"
        ).fetchall()
    assert len(rows) == 2
    assert set(rows) == {(first.instance_id, 2, "private-1"), (second.instance_id, 2, "private-2")}


def test_postgres_concurrent_and_lost_ack(pg_store_db, monkeypatch):
    pg, runtime, _, _, store, _, _ = pg_store_db
    store.import_bundle(bundle("ack-analyst", 2))
    request = replace(REQUEST, request_ref="race", private_ref="race-private")
    barrier = Barrier(2, timeout=10)

    def deliver():
        barrier.wait()
        return bind(runtime, request)

    with ThreadPoolExecutor(max_workers=2) as pool:
        left, right = pool.submit(deliver), pool.submit(deliver)
        first = left.result(timeout=20)
        assert right.result(timeout=20) == first

    lost = replace(request, request_ref="lost", private_ref="lost-private")
    commit = pg.Connection.commit

    def disconnect(conn):
        commit(conn)
        conn.close()
        raise pg.OperationalError("lost acknowledgement")

    with monkeypatch.context() as patch:
        patch.setattr(pg.Connection, "commit", disconnect)
        with pytest.raises(DefinitionError) as raised:
            bind(runtime, lost)
        assert raised.value.code == "STORAGE_ERROR"
    recovered = bind(runtime, lost)
    with pg.connect(runtime, connect_timeout=5) as conn:
        rows = conn.execute(
            "SELECT instance_id FROM ai_compose_kit.agent_identity WHERE request_ref IN ('lost', 'race')"
        ).fetchall()
    assert len(rows) == 2
    assert set(rows) == {(first.instance_id,), (recovered.instance_id,)}


def test_postgres_creation_recovers_lost_receipt_by_lookup(pg_store_db):
    _, runtime, _, _, store, _, _ = pg_store_db
    store.import_bundle(bundle("ack-analyst", 2))
    request = ApprovedRequest("A", "P1", "1", "ack-analyst", 2, "L1")
    claim = Mock(side_effect=[True])
    receipts = []

    def read(app, ref):
        assert (app, ref) == ("A", "P1")
        binding = lookup(runtime, request)
        receipts.append(binding)
        return Lookup.ABSENT if binding is None else binding

    def lose_receipt(value):
        assert value == request
        bind(runtime, value)
        raise TimeoutError

    submit = Mock(side_effect=lose_receipt)

    def run():
        return create_expert(
            "A", P1, read_approval=lambda *_: DECISION, lookup=read, claim_first=claim, submit=submit
        )

    assert run() is None
    assert receipts[0] is None
    committed = receipts[1]
    assert committed is not None
    assert run() == str(committed.instance_id)
    assert receipts == [None, committed, committed]
    claim.assert_called_once_with("A", "P1")
    submit.assert_called_once_with(request)
