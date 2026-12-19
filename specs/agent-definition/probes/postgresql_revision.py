"""AI-F16 feasibility only: test actual PostgreSQL primitives, not product behavior.

Run exclusively on the disposable CI service/database and synthetic roles.
The product schema and migrations are not implemented by this probe.
"""

import os
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import psycopg
from psycopg import sql

OWNER = "ack_test_mig"
RUNTIME = "ack_test_run"
DATABASE = "ack_test_db"
TABLE = "ack_probe.revision"
FIXTURE = b'{"synthetic":"revision"}\n'


def connect(setting, role):
    conn = psycopg.connect(os.environ[setting], connect_timeout=5)
    try:
        assert conn.execute("SELECT current_database(), current_user").fetchone() == (DATABASE, role)
        assert int(conn.execute("SHOW server_version_num").fetchone()[0]) // 10000 == 16
        assert conn.execute("SHOW server_encoding").fetchone()[0] == "UTF8"
        assert conn.execute(
            "SELECT rolsuper, rolcreatedb, rolcreaterole, rolreplication, rolbypassrls "
            "FROM pg_roles WHERE rolname=current_user"
        ).fetchone() == (False, False, False, False, False)
        conn.rollback()
        return conn
    except BaseException:
        conn.close()
        raise


def insert(payload, key="ack-probe"):
    with connect("AICOMPOSEKIT_TEST_DATABASE_URL", RUNTIME) as conn:
        conn.execute("SET TRANSACTION ISOLATION LEVEL READ COMMITTED")
        conn.execute("SET LOCAL lock_timeout = '3s'")
        conn.execute("SET LOCAL statement_timeout = '5s'")
        row = conn.execute(
            "INSERT INTO " + TABLE + " (definition_id, revision, bundle) VALUES (%s, 1, %s) "
            "ON CONFLICT (definition_id, revision) DO NOTHING RETURNING revision",
            (key, payload),
        ).fetchone()
        if row:
            result = "created"
        else:
            existing = conn.execute(
                "SELECT bundle FROM " + TABLE + " WHERE definition_id=%s AND revision=1", (key,)
            ).fetchone()
            assert existing is not None
            result = "unchanged" if existing[0] == payload else "conflict"
        conn.commit()
        return result


def main():
    assert os.environ["AICOMPOSEKIT_TEST_DISPOSABLE"] == "1"
    with connect("AICOMPOSEKIT_TEST_DATABASE_URL", RUNTIME):
        pass
    with connect("AICOMPOSEKIT_TEST_MIGRATION_URL", OWNER) as conn:
        assert conn.execute("SELECT to_regnamespace('ack_probe')").fetchone()[0] is None
        conn.rollback()
        try:
            with conn.transaction():
                conn.execute("CREATE SCHEMA ack_probe")
                conn.execute("CREATE TABLE ack_probe.rollback_test (id integer)")
                conn.execute("SELECT 1 / 0")
        except psycopg.errors.DivisionByZero:
            pass
        else:
            raise AssertionError("Expected PostgreSQL division-by-zero")
        assert conn.execute("SELECT to_regnamespace('ack_probe')").fetchone()[0] is None
        conn.rollback()
        with conn.transaction():
            conn.execute("CREATE SCHEMA ack_probe")
            conn.execute(
                'CREATE TABLE ack_probe.revision (definition_id text COLLATE "C" NOT NULL, '
                "revision integer NOT NULL CHECK (revision > 0), bundle bytea NOT NULL, "
                "PRIMARY KEY (definition_id, revision))"
            )
            conn.execute(sql.SQL("GRANT USAGE ON SCHEMA ack_probe TO {}").format(sql.Identifier(RUNTIME)))
            conn.execute(
                sql.SQL("GRANT SELECT, INSERT ON ack_probe.revision TO {}").format(sql.Identifier(RUNTIME))
            )
        version = conn.execute("SHOW server_version").fetchone()[0]
    print("PostgreSQL:", version, "psycopg:", psycopg.__version__)
    assert insert(FIXTURE) == "created"
    assert insert(FIXTURE) == "unchanged"
    assert insert(b"different") == "conflict"
    with connect("AICOMPOSEKIT_TEST_DATABASE_URL", RUNTIME) as conn:
        assert (
            conn.execute("SELECT bundle FROM " + TABLE + " WHERE definition_id='ack-probe'").fetchone()[0]
            == FIXTURE
        )
        for statement in (
            "UPDATE " + TABLE + " SET revision=revision",
            "DELETE FROM " + TABLE,
            "TRUNCATE " + TABLE,
            "CREATE TABLE ack_probe.forbidden (x integer)",
        ):
            try:
                with conn.transaction(force_rollback=True):
                    conn.execute(statement)
            except psycopg.errors.InsufficientPrivilege:
                pass
            else:
                raise AssertionError("Unexpected runtime privilege")
    barrier = Barrier(2, timeout=10)

    def compete(payload):
        barrier.wait()
        return insert(payload, "ack-race")

    with ThreadPoolExecutor(max_workers=2) as pool:
        a = pool.submit(compete, b"first")
        b = pool.submit(compete, b"second")
        assert sorted((a.result(timeout=15), b.result(timeout=15))) == ["conflict", "created"]
    print("PASS: real DDL rollback, BYTEA roundtrip, duplicate conflict, concurrent insert, restricted role")


if __name__ == "__main__":
    main()
