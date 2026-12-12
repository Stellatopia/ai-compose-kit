"""AI-F16 real PostgreSQL contract candidate. Run only on an explicitly disposable database."""

import importlib
import json
import os
import re
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest

from test_definition_contract import BUNDLE, GOLDEN, NATIVE, ROOT, encode

SCHEMA = "ai_compose_kit"
TABLE = SCHEMA + ".agent_definition_revision"
LEDGER = SCHEMA + ".schema_migration"
ID = re.compile(r"ack_test_[a-z0-9_]+")


def required_env(name):
    value = os.environ.get(name)
    if not value:
        pytest.fail("Missing required disposable-test setting: " + name)
    return value


def bundle(definition_id, revision=1, **changes):
    obj = json.loads(BUNDLE)
    obj.update(definition_id=definition_id, revision=revision, **changes)
    return encode(obj)


def command(*args, db=None, migration=None):
    env = os.environ.copy()
    for name in ("AICOMPOSEKIT_DATABASE_URL", "AICOMPOSEKIT_MIGRATION_URL"):
        env.pop(name, None)
    if db is not None:
        env["AICOMPOSEKIT_DATABASE_URL"] = db
    if migration is not None:
        env["AICOMPOSEKIT_MIGRATION_URL"] = migration
    return subprocess.run(
        [sys.executable, "-m", *args], cwd=ROOT, env=env,
        capture_output=True, timeout=30, check=False,
    )


@pytest.fixture(scope="module")
def database(tmp_path_factory):
    # The operator provisions the disposable database and distinct test-only roles.
    # Never create/drop databases or roles, reuse a product DSN, or accept implicit defaults.
    assert required_env("AICOMPOSEKIT_TEST_DISPOSABLE") == "1"
    name = required_env("AICOMPOSEKIT_TEST_DATABASE_NAME")
    assert ID.fullmatch(name)
    runtime = required_env("AICOMPOSEKIT_TEST_DATABASE_URL")
    migration = required_env("AICOMPOSEKIT_TEST_MIGRATION_URL")
    pg = importlib.import_module("psycopg")
    sql = importlib.import_module("psycopg.sql")
    api = importlib.import_module("ai_compose_kit.store")
    error = importlib.import_module("ai_compose_kit.errors").DefinitionError

    def identify(conn):
        database_name, role = conn.execute("SELECT current_database(), current_user").fetchone()
        assert database_name == name and ID.fullmatch(role), "Not an isolated test identity"
        assert int(conn.execute("SHOW server_version_num").fetchone()[0]) // 10000 == 16
        assert conn.execute("SHOW server_encoding").fetchone()[0] == "UTF8"
        privileges = conn.execute(
            "SELECT rolsuper, rolcreatedb, rolcreaterole, rolreplication, rolbypassrls "
            "FROM pg_roles WHERE rolname = current_user"
        ).fetchone()
        assert privileges == (False, False, False, False, False)
        return role

    with pg.connect(runtime, connect_timeout=5) as conn:
        runtime_role = identify(conn)
    with pg.connect(migration, connect_timeout=5) as conn:
        migration_role = identify(conn)
        assert migration_role != runtime_role
        assert conn.execute("SELECT to_regnamespace(%s)", (SCHEMA,)).fetchone()[0] is None
        assert not conn.execute("SELECT pg_has_role(%s, %s, 'MEMBER')", (runtime_role, migration_role)).fetchone()[0]

    store = api.RevisionStore(runtime)
    with pytest.raises(error) as raised:
        store.get_bundle("ack-missing", 1)
    assert raised.value.code == "STORAGE_ERROR"

    with pg.connect(migration, connect_timeout=5) as conn:
        assert conn.execute("SELECT to_regnamespace(%s)", (SCHEMA,)).fetchone()[0] is None

    # Test actual transactional DDL failure before the successful fresh migration.
    migration_api = importlib.import_module("ai_compose_kit.migrate")
    broken = tmp_path_factory.mktemp("broken-migration")
    (broken / "0001_failure.sql").write_text(
        "CREATE TABLE ai_compose_kit.rollback_probe (id integer);\n"
        "SELECT 1 / 0;\n",
        encoding="utf-8",
    )
    with pytest.raises(error) as raised:
        migration_api.apply(migration, migrations_dir=broken)
    assert raised.value.code == "STORAGE_ERROR"
    # Verify the SQL actually reached the engine; early validation failure is not rollback evidence.
    assert isinstance(raised.value.__cause__, pg.errors.DivisionByZero)
    with pg.connect(migration, connect_timeout=5) as conn:
        assert conn.execute("SELECT to_regnamespace(%s)", (SCHEMA,)).fetchone()[0] is None
        assert conn.execute("SELECT to_regclass(%s)", (LEDGER,)).fetchone()[0] is None
        assert conn.execute("SELECT to_regclass(%s)", (SCHEMA + ".rollback_probe",)).fetchone()[0] is None

    result = command("ai_compose_kit.migrate", migration=migration)
    assert result.returncode == 0, "Explicit test migration failed"
    with pg.connect(migration, connect_timeout=5) as conn:
        # Test-only grants by the disposable schema owner, not runtime or global administration.
        role = sql.Identifier(runtime_role)
        conn.execute(sql.SQL("GRANT USAGE ON SCHEMA ai_compose_kit TO {}").format(role))
        conn.execute(sql.SQL("GRANT SELECT ON ai_compose_kit.schema_migration TO {}").format(role))
        conn.execute(sql.SQL("GRANT SELECT, INSERT ON ai_compose_kit.agent_definition_revision TO {}").format(role))
        history = conn.execute("SELECT version, checksum FROM " + LEDGER).fetchall()
        assert len(history) == 1
    assert command("ai_compose_kit.migrate", migration=migration).returncode == 0
    with pg.connect(migration, connect_timeout=5) as conn:
        assert conn.execute("SELECT version, checksum FROM " + LEDGER).fetchall() == history
    assert store.list_revisions() == []
    # Fresh-store native roundtrip against a fixed independent canonical oracle.
    definition = importlib.import_module("ai_compose_kit.definition")
    assert store.import_bundle(
        definition.import_native(NATIVE, name="Example Reviewer", revision=1)
    ) == "created"
    assert store.get_bundle("ack-reviewer", 1) == GOLDEN
    assert definition.export_native(GOLDEN) == encode(json.loads(NATIVE))
    return pg, runtime, migration, store, error


def test_revision_lifecycle(database):
    _, _, _, store, error = database
    first = bundle("ack-lifecycle")
    second = bundle("ack-lifecycle", 2, name="Revision two")
    assert store.import_bundle(first) == "created"
    assert store.import_bundle(first) == "unchanged"
    with pytest.raises(error) as raised:
        store.import_bundle(bundle("ack-lifecycle", name="Different configuration"))
    assert raised.value.code == "REVISION_CONFLICT"
    assert store.import_bundle(second) == "created"
    assert store.get_bundle("ack-lifecycle", 1) == first
    assert store.get_bundle("ack-lifecycle", 2) == second
    with pytest.raises(error) as raised:
        store.get_bundle("ack-lifecycle", 3)
    assert raised.value.code == "NOT_FOUND"


def test_concurrent_identical_and_conflicting_imports(database):
    _, _, _, store, error = database

    def race(left, right):
        barrier = Barrier(2, timeout=10)

        def insert(data):
            barrier.wait()
            try:
                return store.import_bundle(data)
            except error as exc:
                return exc.code

        with ThreadPoolExecutor(max_workers=2) as pool:
            a, b = pool.submit(insert, left), pool.submit(insert, right)
            return sorted([a.result(timeout=20), b.result(timeout=20)])

    first = bundle("ack-race-same")
    assert race(first, first) == ["created", "unchanged"]
    assert store.get_bundle("ack-race-same", 1) == first
    left = bundle("ack-race-different", name="Left")
    right = bundle("ack-race-different", name="Right")
    assert race(left, right) == ["REVISION_CONFLICT", "created"]
    winner = store.get_bundle("ack-race-different", 1)
    assert winner in (left, right)
    assert store.import_bundle(winner) == "unchanged"


def test_lock_timeout_and_safe_retry(database):
    pg, runtime, _, store, error = database
    data = bundle("ack-locked")
    with pg.connect(runtime, connect_timeout=5) as conn:
        conn.execute("INSERT INTO " + TABLE + " (definition_id, revision, bundle) VALUES (%s, %s, %s)",
                     ("ack-locked", 1, data))
        # The row is still uncommitted on a different connection.
        with pytest.raises(error) as raised:
            store.import_bundle(data)
        assert raised.value.code == "STORAGE_ERROR"
    # The fixture committed the first row. Exact retry must reconcile, not overwrite.
    assert store.import_bundle(data) == "unchanged"
    assert store.get_bundle("ack-locked", 1) == data


def test_commit_ack_failure_after_real_commit(database, monkeypatch):
    pg, _, _, store, error = database
    data = bundle("ack-commit-unknown")
    commit = pg.Connection.commit
    committed = []

    def lose_ack(conn):
        commit(conn)
        committed.append(True)
        raise pg.OperationalError("synthetic commit acknowledgement failure")

    # Inject only the acknowledgement failure after a real commit; no simulated DB.
    with monkeypatch.context() as patch:
        patch.setattr(pg.Connection, "commit", lose_ack)
        with pytest.raises(error) as raised:
            store.import_bundle(data)
        assert raised.value.code == "STORAGE_ERROR"
        assert "synthetic commit acknowledgement failure" not in str(raised.value)
    assert committed == [True]
    assert store.get_bundle("ack-commit-unknown", 1) == data
    assert store.import_bundle(data) == "unchanged"


def test_pagination_and_runtime_permissions(database):
    pg, runtime, _, store, error = database
    for key, revision in [("ack-page-z", 1), ("ack-page-a", 10), ("ack-page-a", 2)]:
        assert store.import_bundle(bundle(key, revision)) == "created"
    with pg.connect(runtime, connect_timeout=5) as conn:
        rows = conn.execute("SELECT definition_id, revision, bundle FROM " + TABLE +
                            ' ORDER BY definition_id COLLATE "C", revision').fetchall()
    expected = [
        {key: obj[key] for key in ("definition_id", "revision", "name", "harness")}
        for _, _, data in rows for obj in [json.loads(data)]
    ]
    actual = []
    cursor = None
    while True:
        page = store.list_revisions(limit=2, after=cursor)
        if not page:
            break
        assert len(page) <= 2 and len(actual) + len(page) <= len(expected)
        actual.extend(page)
        cursor = (page[-1]["definition_id"], page[-1]["revision"])
    assert actual == expected
    for limit in (0, 101, True):
        with pytest.raises(error) as raised:
            store.list_revisions(limit=limit)
        assert raised.value.code == "INVALID_INPUT"
    for cursor in (("ack-page-a", 0), ("invalid", 1), ("ack-page-a", True)):
        with pytest.raises(error) as raised:
            store.list_revisions(after=cursor)
        assert raised.value.code == "INVALID_INPUT"
    for statement in (
        "UPDATE " + TABLE + " SET revision=revision",
        "DELETE FROM " + TABLE,
        "TRUNCATE " + TABLE,
        "UPDATE " + LEDGER + " SET checksum=checksum",
        "CREATE TABLE ai_compose_kit.must_not_create (x integer)",
        "ALTER TABLE " + TABLE + " ADD COLUMN must_not_add integer",
    ):
        with pg.connect(runtime, connect_timeout=5) as conn:
            # Roll back even unexpected permission success; do not destroy other fixtures.
            with pytest.raises(pg.errors.InsufficientPrivilege):
                with conn.transaction(force_rollback=True):
                    conn.execute(statement)
    assert store.get_bundle("ack-page-a", 2) == bundle("ack-page-a", 2)


def test_cli_native_storage_roundtrip(database, tmp_path):
    _, runtime, _, store, _ = database
    native = json.loads(NATIVE)
    native["agents"]["ack-cli"] = native["agents"].pop("ack-reviewer")
    native_bytes = encode(native)
    path = tmp_path / "native.json"
    path.write_bytes(native_bytes)
    result = command("ai_compose_kit", "import-native", "--name", "Example Reviewer",
                     "--revision", "1", str(path), db=runtime)
    assert result.returncode == 0 and json.loads(result.stdout) == {"status": "created"}
    assert result.stderr == b""
    expected = GOLDEN.replace(b"ack-reviewer", b"ack-cli")
    assert store.get_bundle("ack-cli", 1) == expected
    result = command("ai_compose_kit", "export-bundle", "--id", "ack-cli", "--revision", "1", db=runtime)
    assert result.returncode == 0 and result.stdout == expected and result.stderr == b""
    result = command("ai_compose_kit", "export-native", "--id", "ack-cli", "--revision", "1", db=runtime)
    assert result.returncode == 0 and result.stdout == native_bytes and result.stderr == b""
    path.write_bytes(expected)
    result = command("ai_compose_kit", "import-bundle", str(path), db=runtime)
    assert result.returncode == 0 and json.loads(result.stdout) == {"status": "unchanged"}
    result = command("ai_compose_kit", "list", "--limit", "1", db=runtime)
    assert result.returncode == 0 and json.loads(result.stdout) == store.list_revisions(limit=1)
    result = command("ai_compose_kit", "export-bundle", "--id", "ack-cli", "--revision", "2", db=runtime)
    assert result.returncode == 3 and result.stdout == b"" and json.loads(result.stderr) == {"error": "NOT_FOUND"}


def test_invalid_stored_identity_and_ledger(database):
    pg, runtime, migration, store, error = database
    # Only the disposable schema owner may clean up injected invalid fixtures.
    with pg.connect(runtime, connect_timeout=5) as conn:
        conn.execute("INSERT INTO " + TABLE + " (definition_id, revision, bundle) VALUES (%s, %s, %s)",
                     ("ack-invalid-row", 1, GOLDEN))
    try:
        with pytest.raises(error) as raised:
            store.get_bundle("ack-invalid-row", 1)
        assert raised.value.code == "STORAGE_ERROR"
    finally:
        with pg.connect(migration, connect_timeout=5) as conn:
            conn.execute("DELETE FROM " + TABLE + " WHERE definition_id=%s", ("ack-invalid-row",))

    with pg.connect(migration, connect_timeout=5) as conn:
        version, checksum = conn.execute("SELECT version, checksum FROM " + LEDGER).fetchone()
        wrong = "0" * 64 if checksum != "0" * 64 else "1" * 64
        conn.execute("UPDATE " + LEDGER + " SET checksum=%s WHERE version=%s", (wrong, version))
    try:
        assert command("ai_compose_kit.migrate", migration=migration).returncode != 0
        with pytest.raises(error) as raised:
            store.list_revisions()
        assert raised.value.code == "STORAGE_ERROR"
        with pg.connect(migration, connect_timeout=5) as conn:
            assert conn.execute("SELECT checksum FROM " + LEDGER + " WHERE version=%s", (version,)).fetchone()[0] == wrong
    finally:
        with pg.connect(migration, connect_timeout=5) as conn:
            conn.execute("UPDATE " + LEDGER + " SET checksum=%s WHERE version=%s", (checksum, version))
