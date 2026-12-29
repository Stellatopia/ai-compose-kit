"""AI-F16 real PostgreSQL contract baseline. Run only on an explicitly disposable database."""

import hashlib
import importlib
import json
import os
import re
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest
from test_definition_contract import BUNDLE, GOLDEN, NATIVE, ROOT, encode

SCHEMA = "ai_compose_kit"
TABLE = SCHEMA + ".agent_definition_revision"
LEDGER = SCHEMA + ".schema_migration"
MIGRATION_SQL = ROOT / "ai_compose_kit" / "migrations" / "0001_agent_definition.sql"
MIGRATION_VERSION = MIGRATION_SQL.stem
IDENTITY_SQL = MIGRATION_SQL.with_name("0002_agent_identity.sql")
IDENTITY = SCHEMA + ".agent_identity"
ID = re.compile(r"ack_test_[a-z0-9_]+")
INSTANCE_IDENTITY_SQL = (
    "SELECT current_database() || '|' || d.oid || '|' || "
    "to_char(pg_postmaster_start_time() AT TIME ZONE 'UTC', 'YYYY-MM-DD\"T\"HH24:MI:SS.US\"Z\"') "
    "FROM pg_database d WHERE d.datname = current_database()"
)


def required_env(name):
    value = os.environ.get(name)
    if not value:
        pytest.fail("Missing required disposable-test setting: " + name)
    return value


def bundle(definition_id, revision=1, **changes):
    obj = json.loads(BUNDLE)
    obj.update(definition_id=definition_id, revision=revision, **changes)
    return encode(obj)


def expected_migration_checksum():
    return hashlib.sha256(MIGRATION_SQL.read_bytes()).hexdigest()


def expected_history():
    return [
        (MIGRATION_VERSION, expected_migration_checksum()),
        (IDENTITY_SQL.stem, hashlib.sha256(IDENTITY_SQL.read_bytes()).hexdigest()),
    ]


def grant_runtime_privileges(conn, sql, runtime_role):
    role = sql.Identifier(runtime_role)
    conn.execute(sql.SQL("GRANT USAGE ON SCHEMA ai_compose_kit TO {}").format(role))
    conn.execute(sql.SQL("GRANT SELECT ON ai_compose_kit.schema_migration TO {}").format(role))
    conn.execute(
        sql.SQL("GRANT SELECT, INSERT ON ai_compose_kit.agent_definition_revision TO {}").format(role)
    )
    conn.execute(sql.SQL("GRANT SELECT, INSERT ON ai_compose_kit.agent_identity TO {}").format(role))


def command(*args, db=None, migration=None):
    env = os.environ.copy()
    for name in ("AICOMPOSEKIT_DATABASE_URL", "AICOMPOSEKIT_MIGRATION_URL"):
        env.pop(name, None)
    if db is not None:
        env["AICOMPOSEKIT_DATABASE_URL"] = db
    if migration is not None:
        env["AICOMPOSEKIT_MIGRATION_URL"] = migration
    return subprocess.run(
        [sys.executable, "-m", *args],
        cwd=ROOT,
        env=env,
        capture_output=True,
        timeout=30,
        check=False,
    )


_VERIFIED_INSTANCE = pytest.StashKey[tuple]()


@pytest.fixture(scope="session")
def disposable_env(request):
    """Verify the job-owned disposable PostgreSQL 16 instance before any DDL or product call."""
    # Imported fixtures have distinct pytest definitions per module, even at session scope.
    if _VERIFIED_INSTANCE in request.session.stash:
        return request.session.stash[_VERIFIED_INSTANCE]
    assert required_env("AICOMPOSEKIT_TEST_DISPOSABLE") == "1"
    name = required_env("AICOMPOSEKIT_TEST_DATABASE_NAME")
    assert ID.fullmatch(name)
    expected_identity = required_env("AICOMPOSEKIT_TEST_INSTANCE_IDENTITY")
    runtime = required_env("AICOMPOSEKIT_TEST_DATABASE_URL")
    migration = required_env("AICOMPOSEKIT_TEST_MIGRATION_URL")

    pg = importlib.import_module("psycopg")
    sql = importlib.import_module("psycopg.sql")
    store_api = importlib.import_module("ai_compose_kit.store")
    migration_api = importlib.import_module("ai_compose_kit.migrate")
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
        identity = conn.execute(INSTANCE_IDENTITY_SQL).fetchone()[0]
        return role, identity

    with pg.connect(runtime, connect_timeout=5) as conn:
        runtime_role, runtime_identity = identify(conn)
    with pg.connect(migration, connect_timeout=5) as conn:
        migration_role, migration_identity = identify(conn)
        assert runtime_identity == migration_identity == expected_identity, (
            "Runtime and migration connections must bind to the exact disposable instance"
        )
        assert migration_role != runtime_role
        owner = conn.execute(
            "SELECT pg_get_userbyid(datdba) FROM pg_database WHERE datname = current_database()"
        ).fetchone()[0]
        assert owner == migration_role
        assert conn.execute("SELECT to_regnamespace(%s)", (SCHEMA,)).fetchone()[0] is None
        assert not conn.execute(
            "SELECT pg_has_role(%s, %s, 'MEMBER')", (runtime_role, migration_role)
        ).fetchone()[0]

    verified = (pg, sql, runtime, migration, runtime_role, migration_role, store_api, migration_api, error)
    request.session.stash[_VERIFIED_INSTANCE] = verified
    return verified


def test_uninitialized_schema_rejected_without_provisioning(disposable_env):
    pg, _, runtime, migration, _, _, store_api, _, error = disposable_env
    store = store_api.RevisionStore(runtime)
    with pytest.raises(error) as raised:
        store.get_bundle("ack-missing", 1)
    assert raised.value.code == "STORAGE_ERROR"
    with pytest.raises(error) as raised:
        store.list_revisions()
    assert raised.value.code == "STORAGE_ERROR"
    with pg.connect(migration, connect_timeout=5) as conn:
        assert conn.execute("SELECT to_regnamespace(%s)", (SCHEMA,)).fetchone()[0] is None


def test_failed_migration_rolls_back_atomically(disposable_env, tmp_path):
    pg, _, _, migration, _, _, _, migration_api, error = disposable_env
    broken = tmp_path / "broken-migration"
    broken.mkdir()
    (broken / "0001_failure.sql").write_text(
        "CREATE TABLE ai_compose_kit.rollback_probe (id integer);\nSELECT 1 / 0;\n",
        encoding="utf-8",
    )
    with pytest.raises(error) as raised:
        migration_api.apply(migration, migrations_dir=broken)
    assert raised.value.code == "STORAGE_ERROR"
    # Verify the SQL actually reached PostgreSQL; early validation failure is not rollback evidence.
    assert isinstance(raised.value.__cause__, pg.errors.DivisionByZero)
    with pg.connect(migration, connect_timeout=5) as conn:
        assert conn.execute("SELECT to_regnamespace(%s)", (SCHEMA,)).fetchone()[0] is None
        assert conn.execute("SELECT to_regclass(%s)", (LEDGER,)).fetchone()[0] is None
        assert conn.execute("SELECT to_regclass(%s)", (SCHEMA + ".rollback_probe",)).fetchone()[0] is None


def test_cli_migrate_requires_migration_url(disposable_env):
    result = command("ai_compose_kit.migrate")
    assert result.returncode == 4
    assert result.stdout == b""
    assert json.loads(result.stderr) == {"error": "STORAGE_ERROR"}


def test_explicit_migration_fresh_repeat_and_checksum(disposable_env, tmp_path):
    pg, sql, _, migration, runtime_role, _, _, _, _ = disposable_env
    with pg.connect(migration, connect_timeout=5) as conn:
        assert conn.execute("SELECT to_regnamespace(%s)", (SCHEMA,)).fetchone()[0] is None
    result = command("ai_compose_kit.migrate", migration=migration)
    assert result.returncode == 0, "Explicit test migration failed"
    assert result.stderr == b""
    expected = expected_history()
    with pg.connect(migration, connect_timeout=5) as conn:
        history = conn.execute("SELECT version, checksum FROM " + LEDGER + " ORDER BY version").fetchall()
        assert history == expected
        grant_runtime_privileges(conn, sql, runtime_role)
    repeat = command("ai_compose_kit.migrate", migration=migration)
    assert repeat.returncode == 0
    assert repeat.stderr == b""
    with pg.connect(migration, connect_timeout=5) as conn:
        assert (
            conn.execute("SELECT version, checksum FROM " + LEDGER + " ORDER BY version").fetchall()
            == expected
        )
        # Reset only the empty tables just created in this verified disposable database.
        assert conn.execute(INSTANCE_IDENTITY_SQL).fetchone()[0] == required_env(
            "AICOMPOSEKIT_TEST_INSTANCE_IDENTITY"
        )
        for table in (IDENTITY, TABLE):
            assert conn.execute("SELECT count(*) FROM " + table).fetchone()[0] == 0
        for table in (IDENTITY, TABLE, LEDGER):
            conn.execute("DROP TABLE " + table)
        conn.execute("DROP SCHEMA " + SCHEMA)

    from ai_compose_kit.agent_identity import ApprovedRequest, bind

    _, _, runtime, _, _, _, store_api, migration_api, error = disposable_env
    (tmp_path / MIGRATION_SQL.name).write_bytes(MIGRATION_SQL.read_bytes())
    assert migration_api.apply(migration, tmp_path) == [MIGRATION_VERSION]
    data = bundle("ack-upgrade", 2)
    request = ApprovedRequest("app", "upgrade", "candidate", "ack-upgrade", 2, "upgrade-private")
    with pg.connect(migration, connect_timeout=5) as conn:
        conn.execute("INSERT INTO " + TABLE + " VALUES (%s,%s,%s)", ("ack-upgrade", 2, data))
        conn.execute(
            sql.SQL("GRANT USAGE ON SCHEMA ai_compose_kit TO {}").format(sql.Identifier(runtime_role))
        )
        conn.execute(
            sql.SQL("GRANT SELECT ON ai_compose_kit.schema_migration TO {}").format(
                sql.Identifier(runtime_role)
            )
        )
    with pytest.raises(error) as raised:
        bind(runtime, request)
    assert raised.value.code == "STORAGE_ERROR"
    with pytest.raises(error) as raised:
        migration_api.apply(runtime)
    assert raised.value.code == "STORAGE_ERROR"
    with pg.connect(migration, connect_timeout=5) as conn:
        assert conn.execute("SELECT version, checksum FROM " + LEDGER).fetchall() == expected[:1]
        assert conn.execute("SELECT to_regclass(%s)", (IDENTITY,)).fetchone()[0] is None
    assert migration_api.apply(migration) == [IDENTITY_SQL.stem]
    with pg.connect(migration, connect_timeout=5) as conn:
        grant_runtime_privileges(conn, sql, runtime_role)
        assert (
            conn.execute("SELECT version, checksum FROM " + LEDGER + " ORDER BY version").fetchall()
            == expected
        )
    assert store_api.RevisionStore(runtime).get_bundle("ack-upgrade", 2) == data
    with pg.connect(migration, connect_timeout=5) as conn:
        conn.execute("DELETE FROM " + TABLE + " WHERE definition_id=%s", ("ack-upgrade",))


@pytest.fixture(scope="module")
def store_db(disposable_env):
    """Ensure schema and restricted runtime grants exist so store tests expose per-test Red/Green."""
    pg, sql, runtime, migration, runtime_role, _, store_api, migration_api, error = disposable_env
    with pg.connect(migration, connect_timeout=5) as conn:
        if conn.execute("SELECT to_regclass(%s)", (TABLE,)).fetchone()[0] is None:
            # Isolated fixture fallback using the exact versioned SQL asset when migration is still Red.
            # Product migration behavior itself is tested by test_explicit_migration_fresh_repeat_and_checksum.
            with conn.transaction():
                conn.execute("CREATE SCHEMA ai_compose_kit")
                conn.execute(
                    "CREATE TABLE ai_compose_kit.schema_migration ("
                    "version text PRIMARY KEY, "
                    "checksum text NOT NULL CHECK (checksum ~ '^[0-9a-f]{64}$'), "
                    "applied_at timestamptz NOT NULL DEFAULT now())"
                )
                for asset, entry in zip((MIGRATION_SQL, IDENTITY_SQL), expected_history(), strict=True):
                    conn.execute(asset.read_text(encoding="utf-8"), prepare=False)
                    conn.execute("INSERT INTO " + LEDGER + " (version, checksum) VALUES (%s, %s)", entry)
        grant_runtime_privileges(conn, sql, runtime_role)
    return pg, runtime, migration, runtime_role, store_api.RevisionStore(runtime), migration_api, error


def test_schema_ddl_constraints_and_metadata(store_db):
    pg, _, migration, _, _, _, _ = store_db
    with pg.connect(migration, connect_timeout=5) as conn:
        columns = conn.execute(
            "SELECT a.attname, pg_catalog.format_type(a.atttypid, a.atttypmod), a.attnotnull, c.collname "
            "FROM pg_attribute a "
            "LEFT JOIN pg_collation c ON c.oid = a.attcollation "
            "WHERE a.attrelid = %s::regclass AND a.attnum > 0 AND NOT a.attisdropped "
            "ORDER BY a.attnum",
            (TABLE,),
        ).fetchall()
        assert columns == [
            ("definition_id", "text", True, "C"),
            ("revision", "integer", True, None),
            ("bundle", "bytea", True, None),
        ]
        pk_cols = conn.execute(
            "SELECT a.attname "
            "FROM pg_constraint con "
            "CROSS JOIN LATERAL unnest(con.conkey) WITH ORDINALITY AS k(attnum, ord) "
            "JOIN pg_attribute a ON a.attrelid = con.conrelid AND a.attnum = k.attnum "
            "WHERE con.conrelid = %s::regclass AND con.contype = 'p' "
            "ORDER BY k.ord",
            (TABLE,),
        ).fetchall()
        assert [row[0] for row in pk_cols] == ["definition_id", "revision"]

        # Valid boundary row succeeds (rolled back so table remains clean).
        with conn.transaction(force_rollback=True):
            conn.execute(
                "INSERT INTO " + TABLE + " (definition_id, revision, bundle) VALUES (%s, %s, %s)",
                ("ack-" + "a" * 59, 2147483647, b"x" * 262144),
            )

        # Duplicate composite primary key rejected by PostgreSQL.
        with conn.transaction(force_rollback=True):
            conn.execute(
                "INSERT INTO " + TABLE + " (definition_id, revision, bundle) VALUES (%s, %s, %s)",
                ("ack-ddl-pk", 1, b"x"),
            )
            with pytest.raises(pg.errors.UniqueViolation), conn.transaction():
                conn.execute(
                    "INSERT INTO " + TABLE + " (definition_id, revision, bundle) VALUES (%s, %s, %s)",
                    ("ack-ddl-pk", 1, b"y"),
                )

        # CHECK constraint rejections: revision, definition_id grammar, bytea bounds, ledger checksum.
        invalid_rows = [
            ("ack-ddl-rev", 0, b"x"),
            ("ack-ddl-rev", -1, b"x"),
            ("invalid", 1, b"x"),
            ("ack-", 1, b"x"),
            ("ack-1", 1, b"x"),
            ("ack-A", 1, b"x"),
            ("ack-a\n", 1, b"x"),
            ("ack-é", 1, b"x"),
            ("ack-" + "a" * 60, 1, b"x"),
            ("ack-ddl-empty", 1, b""),
            ("ack-ddl-big", 1, b"x" * 262145),
        ]
        for def_id, rev, payload in invalid_rows:
            with pytest.raises(pg.errors.CheckViolation), conn.transaction(force_rollback=True):
                conn.execute(
                    "INSERT INTO " + TABLE + " (definition_id, revision, bundle) VALUES (%s, %s, %s)",
                    (def_id, rev, payload),
                )

        with pytest.raises(pg.errors.CheckViolation), conn.transaction(force_rollback=True):
            conn.execute(
                "INSERT INTO " + LEDGER + " (version, checksum) VALUES (%s, %s)",
                ("9999_bad", "not-a-sha256"),
            )


def test_fresh_store_empty_list_and_native_roundtrip(store_db):
    _, _, _, _, store, _, _ = store_db
    definition = importlib.import_module("ai_compose_kit.definition")
    assert store.list_revisions() == []
    assert (
        store.import_bundle(definition.import_native(NATIVE, name="Example Reviewer", revision=1))
        == "created"
    )
    assert store.get_bundle("ack-reviewer", 1) == GOLDEN
    assert definition.export_native(GOLDEN) == encode(json.loads(NATIVE))


def test_revision_lifecycle(store_db):
    _, _, _, _, store, _, error = store_db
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


def test_concurrent_identical_and_conflicting_imports(store_db):
    _, _, _, _, store, _, error = store_db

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


def test_lock_timeout_and_safe_retry(store_db):
    pg, runtime, _, _, store, _, error = store_db
    data = bundle("ack-locked")
    with pg.connect(runtime, connect_timeout=5) as conn:
        conn.execute(
            "INSERT INTO " + TABLE + " (definition_id, revision, bundle) VALUES (%s, %s, %s)",
            ("ack-locked", 1, data),
        )
        # The row is still uncommitted on a different connection; store must hit real lock_timeout (3s).
        start = time.monotonic()
        with pytest.raises(error) as raised:
            store.import_bundle(data)
        elapsed = time.monotonic() - start
        assert raised.value.code == "STORAGE_ERROR"
        assert isinstance(raised.value.__cause__, pg.errors.LockNotAvailable)
        assert 2.0 <= elapsed < 10.0
    # The fixture committed the first row. Exact retry must reconcile, not overwrite.
    assert store.import_bundle(data) == "unchanged"
    assert store.get_bundle("ack-locked", 1) == data


def test_transaction_isolation_statement_timeout_and_connection_failure(store_db, monkeypatch):
    pg, _, _, _, store, _, error = store_db
    real_commit = pg.Connection.commit
    observed = {}

    def inspect_settings_then_commit(conn):
        observed["isolation"] = conn.execute("SHOW transaction_isolation").fetchone()[0]
        observed["lock_timeout"] = conn.execute("SHOW lock_timeout").fetchone()[0]
        observed["statement_timeout"] = conn.execute("SHOW statement_timeout").fetchone()[0]
        return real_commit(conn)

    with monkeypatch.context() as patch:
        patch.setattr(pg.Connection, "commit", inspect_settings_then_commit)
        assert store.import_bundle(bundle("ack-settings-check")) == "created"
    assert observed == {
        "isolation": "read committed",
        "lock_timeout": "3s",
        "statement_timeout": "5s",
    }

    def trigger_statement_timeout(conn):
        conn.execute("SELECT pg_sleep(6)")
        return real_commit(conn)

    with monkeypatch.context() as patch:
        patch.setattr(pg.Connection, "commit", trigger_statement_timeout)
        start = time.monotonic()
        with pytest.raises(error) as raised:
            store.import_bundle(bundle("ack-stmt-timeout"))
        elapsed = time.monotonic() - start
        assert raised.value.code == "STORAGE_ERROR"
        assert isinstance(raised.value.__cause__, pg.errors.QueryCanceled)
        assert 4.5 <= elapsed < 10.0

    with pytest.raises(error) as raised:
        store.get_bundle("ack-stmt-timeout", 1)
    assert raised.value.code == "NOT_FOUND"

    # Distinct connection failure (not lock/statement timeout) with secret redaction.
    store_api = importlib.import_module("ai_compose_kit.store")
    unreachable = store_api.RevisionStore(
        "postgresql://ack_test_run:sentinel-conn-secret@127.0.0.1:1/ack_test_db"
    )
    with pytest.raises(error) as raised:
        unreachable.list_revisions()
    assert raised.value.code == "STORAGE_ERROR"
    assert isinstance(raised.value.__cause__, pg.OperationalError)
    assert not isinstance(raised.value.__cause__, (pg.errors.LockNotAvailable, pg.errors.QueryCanceled))
    assert "sentinel-conn-secret" not in str(raised.value)


def test_commit_ack_failure_after_real_commit(store_db, monkeypatch):
    pg, _, _, _, store, _, error = store_db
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


def test_pagination_and_runtime_permissions(store_db):
    pg, runtime, migration, _, store, _, error = store_db
    for key, revision in [("ack-page-z", 1), ("ack-page-a", 10), ("ack-page-a", 2)]:
        assert store.import_bundle(bundle(key, revision)) == "created"
    with pg.connect(runtime, connect_timeout=5) as conn:
        rows = conn.execute(
            "SELECT definition_id, revision, bundle FROM "
            + TABLE
            + ' ORDER BY definition_id COLLATE "C", revision'
        ).fetchall()
    expected = [
        {key: obj[key] for key in ("definition_id", "revision", "name", "harness")}
        for _, _, data in rows
        for obj in [json.loads(data)]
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

    with pg.connect(migration, connect_timeout=5) as conn:
        ledger_before = conn.execute(
            "SELECT version, checksum FROM " + LEDGER + " ORDER BY version"
        ).fetchall()

    # Positive allowed runtime DML: SELECT on ledger and revisions, INSERT on revisions (rolled back).
    with pg.connect(runtime, connect_timeout=5) as conn:
        assert (
            conn.execute("SELECT version, checksum FROM " + LEDGER + " ORDER BY version").fetchall()
            == ledger_before
        )
        assert conn.execute(
            "SELECT bundle FROM " + TABLE + " WHERE definition_id=%s AND revision=%s", ("ack-page-a", 2)
        ).fetchone()[0] == bundle("ack-page-a", 2)
        with conn.transaction(force_rollback=True):
            conn.execute(
                "INSERT INTO " + TABLE + " (definition_id, revision, bundle) VALUES (%s, %s, %s)",
                ("ack-runtime-dml-ok", 1, bundle("ack-runtime-dml-ok")),
            )

    # Denied runtime DML and DDL on both revisions and migration ledger.
    for statement in (
        "UPDATE " + IDENTITY + " SET revision=revision",
        "DELETE FROM " + IDENTITY,
        "TRUNCATE " + IDENTITY,
        "UPDATE " + TABLE + " SET revision=revision",
        "DELETE FROM " + TABLE,
        "TRUNCATE " + TABLE,
        "INSERT INTO " + LEDGER + " (version, checksum) VALUES ('9999_denied', repeat('0', 64))",
        "UPDATE " + LEDGER + " SET checksum=checksum",
        "DELETE FROM " + LEDGER,
        "TRUNCATE " + LEDGER,
        "CREATE TABLE ai_compose_kit.must_not_create (x integer)",
        "ALTER TABLE " + TABLE + " ADD COLUMN must_not_add integer",
        "DROP TABLE " + TABLE,
        "DROP SCHEMA " + SCHEMA,
    ):
        # Roll back even unexpected permission success; do not destroy other fixtures.
        with (
            pg.connect(runtime, connect_timeout=5) as conn,
            pytest.raises(pg.errors.InsufficientPrivilege),
            conn.transaction(force_rollback=True),
        ):
            conn.execute(statement)

    # Verify both data and ledger state remain unchanged after all denied attempts.
    assert store.get_bundle("ack-page-a", 2) == bundle("ack-page-a", 2)
    with pg.connect(migration, connect_timeout=5) as conn:
        assert (
            conn.execute("SELECT version, checksum FROM " + LEDGER + " ORDER BY version").fetchall()
            == ledger_before
        )


def test_cli_native_storage_roundtrip_and_errors(store_db, tmp_path):
    _, runtime, _, _, store, _, _ = store_db
    native = json.loads(NATIVE)
    native["agents"]["ack-cli"] = native["agents"].pop("ack-reviewer")
    native_bytes = encode(native)
    path = tmp_path / "native.json"
    path.write_bytes(native_bytes)

    result = command(
        "ai_compose_kit",
        "import-native",
        "--name",
        "Example Reviewer",
        "--revision",
        "1",
        str(path),
        db=runtime,
    )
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
    assert result.stderr == b""

    # CLI revision conflict preserves stored bytes and emits sanitized exit 3.
    conflict_path = tmp_path / "conflict.json"
    conflict_path.write_bytes(bundle("ack-cli", 1, name="Conflicting Reviewer"))
    result = command("ai_compose_kit", "import-bundle", str(conflict_path), db=runtime)
    assert result.returncode == 3 and result.stdout == b""
    assert json.loads(result.stderr) == {"error": "REVISION_CONFLICT"}
    assert store.get_bundle("ack-cli", 1) == expected

    result = command("ai_compose_kit", "list", "--limit", "1", db=runtime)
    assert result.returncode == 0 and json.loads(result.stdout) == store.list_revisions(limit=1)

    result = command("ai_compose_kit", "export-bundle", "--id", "ack-cli", "--revision", "2", db=runtime)
    assert (
        result.returncode == 3
        and result.stdout == b""
        and json.loads(result.stderr) == {"error": "NOT_FOUND"}
    )

    # CLI storage error on unreachable DSN redacts credentials.
    bad_dsn = "postgresql://ack_test_run:sentinel-db-secret@127.0.0.1:1/ack_test_db"
    result = command("ai_compose_kit", "list", db=bad_dsn)
    assert result.returncode == 4 and result.stdout == b""
    assert json.loads(result.stderr) == {"error": "STORAGE_ERROR"}
    assert b"sentinel-db-secret" not in result.stderr


def test_invalid_stored_bytes_identity_and_ledger_history(store_db):
    pg, runtime, migration, _, store, migration_api, error = store_db
    # Distinct stored corruption modes: mismatched id, mismatched revision, malformed bytes, non-canonical bytes.
    pretty_noncanonical = json.dumps(json.loads(bundle("ack-noncanonical-pretty", 1)), indent=2).encode()
    corrupt_rows = [
        ("ack-invalid-id", 1, GOLDEN),
        ("ack-invalid-rev", 2, bundle("ack-invalid-rev", 1)),
        ("ack-malformed-bytes", 1, b"not-valid-json"),
        ("ack-noncanonical-lf", 1, bundle("ack-noncanonical-lf", 1)[:-1]),
        ("ack-noncanonical-pretty", 1, pretty_noncanonical),
    ]
    for def_id, rev, payload in corrupt_rows:
        with pg.connect(runtime, connect_timeout=5) as conn:
            conn.execute(
                "INSERT INTO " + TABLE + " (definition_id, revision, bundle) VALUES (%s, %s, %s)",
                (def_id, rev, payload),
            )
        try:
            with pytest.raises(error) as raised:
                store.get_bundle(def_id, rev)
            assert raised.value.code == "STORAGE_ERROR"
            if def_id == "ack-malformed-bytes":
                with pytest.raises(error) as raised:
                    store.list_revisions()
                assert raised.value.code == "STORAGE_ERROR"
        finally:
            with pg.connect(migration, connect_timeout=5) as conn:
                conn.execute(
                    "DELETE FROM " + TABLE + " WHERE definition_id=%s AND revision=%s", (def_id, rev)
                )

    # 1) Tampered checksum: migrate and runtime refuse without rewriting ledger.
    with pg.connect(migration, connect_timeout=5) as conn:
        version, checksum = conn.execute(
            "SELECT version, checksum FROM " + LEDGER + " ORDER BY version"
        ).fetchone()
        assert (version, checksum) == expected_history()[0]
        wrong = "0" * 64 if checksum != "0" * 64 else "1" * 64
        conn.execute("UPDATE " + LEDGER + " SET checksum=%s WHERE version=%s", (wrong, version))
    try:
        res = command("ai_compose_kit.migrate", migration=migration)
        assert (
            res.returncode == 4 and res.stdout == b"" and json.loads(res.stderr) == {"error": "STORAGE_ERROR"}
        )
        with pytest.raises(error) as raised:
            store.list_revisions()
        assert raised.value.code == "STORAGE_ERROR"
        from ai_compose_kit.agent_identity import ApprovedRequest, bind

        with pytest.raises(error) as raised:
            bind(runtime, ApprovedRequest("app", "tamper", "candidate", "ack-analyst", 2, "private"))
        assert raised.value.code == "STORAGE_ERROR"
        with pg.connect(migration, connect_timeout=5) as conn:
            assert (
                conn.execute("SELECT checksum FROM " + LEDGER + " WHERE version=%s", (version,)).fetchone()[0]
                == wrong
            )
    finally:
        with pg.connect(migration, connect_timeout=5) as conn:
            conn.execute("UPDATE " + LEDGER + " SET checksum=%s WHERE version=%s", (checksum, version))

    # 2) Unknown ledger version: migrate and runtime refuse without rewriting ledger.
    unknown_row = ("9999_unknown", "a" * 64)
    with pg.connect(migration, connect_timeout=5) as conn:
        conn.execute("INSERT INTO " + LEDGER + " (version, checksum) VALUES (%s, %s)", unknown_row)
    try:
        with pytest.raises(error) as raised:
            migration_api.apply(migration)
        assert raised.value.code == "STORAGE_ERROR"
        with pytest.raises(error) as raised:
            store.list_revisions()
        assert raised.value.code == "STORAGE_ERROR"
        with pg.connect(migration, connect_timeout=5) as conn:
            rows = conn.execute("SELECT version, checksum FROM " + LEDGER + " ORDER BY version").fetchall()
            assert rows == [*expected_history(), unknown_row]
    finally:
        with pg.connect(migration, connect_timeout=5) as conn:
            conn.execute("DELETE FROM " + LEDGER + " WHERE version=%s", (unknown_row[0],))

    # 3) Missing ledger history while product table exists: runtime and migrate refuse without rewriting ledger.
    with pg.connect(migration, connect_timeout=5) as conn:
        conn.execute("DELETE FROM " + LEDGER)
    try:
        with pytest.raises(error) as raised:
            store.list_revisions()
        assert raised.value.code == "STORAGE_ERROR"
        with pytest.raises(error) as raised:
            migration_api.apply(migration)
        assert raised.value.code == "STORAGE_ERROR"
        with pg.connect(migration, connect_timeout=5) as conn:
            assert conn.execute("SELECT version, checksum FROM " + LEDGER).fetchall() == []
    finally:
        with pg.connect(migration, connect_timeout=5) as conn:
            for entry in expected_history():
                conn.execute("INSERT INTO " + LEDGER + " (version, checksum) VALUES (%s, %s)", entry)
