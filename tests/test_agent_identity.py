from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from threading import Barrier
from uuid import UUID

import pytest
import test_postgresql_contract as contract
from test_postgresql_contract import bundle

from ai_compose_kit.agent_identity import ApprovedRequest, bind
from ai_compose_kit.errors import DefinitionError
from ai_compose_kit.migrate import expected_history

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
def test_missing_or_corrupt_before_write(connection, state):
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
        bind("fixture", REQUEST)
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
    first = bind(runtime, REQUEST)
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
