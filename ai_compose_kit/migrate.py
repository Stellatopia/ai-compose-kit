"""Explicit operator migration command; never invoked by normal import or read."""

from __future__ import annotations

import contextlib
import functools
import hashlib
import json
import os
import sys
from collections.abc import Iterator
from pathlib import Path

import psycopg

from ai_compose_kit.errors import EXIT_CODES, DefinitionError

MIGRATIONS = Path(__file__).with_name("migrations")
CONNECT_TIMEOUT_SECONDS = 5
LOCK_TIMEOUT = "3s"
STATEMENT_TIMEOUT = "5s"

SCHEMA = "ai_compose_kit"
LEDGER_TABLE = "ai_compose_kit.schema_migration"


def migration_plan(migrations_dir: Path | None = None) -> list[tuple[str, str, str]]:
    """Return ordered ``(version, sha256_hex, sql_text)`` tuples hashed on exact bytes."""
    directory = Path(migrations_dir) if migrations_dir is not None else MIGRATIONS
    try:
        if not directory.is_dir():
            raise DefinitionError("STORAGE_ERROR", "Migration directory not found")
        paths = sorted(directory.glob("*.sql"))
        if not paths:
            raise DefinitionError("STORAGE_ERROR", "No SQL migrations found")
        plan: list[tuple[str, str, str]] = []
        for path in paths:
            raw = path.read_bytes()
            checksum = hashlib.sha256(raw).hexdigest()
            plan.append((path.stem, checksum, raw.decode("utf-8")))
        return plan
    except DefinitionError:
        raise
    except (OSError, UnicodeDecodeError) as exc:
        raise DefinitionError("STORAGE_ERROR", "Failed to load migration assets") from exc


@functools.lru_cache(maxsize=1)
def _default_expected_history() -> tuple[tuple[str, str], ...]:
    return tuple((version, checksum) for version, checksum, _ in migration_plan(None))


def expected_history(migrations_dir: Path | None = None) -> list[tuple[str, str]]:
    if migrations_dir is None:
        return list(_default_expected_history())
    return [(version, checksum) for version, checksum, _ in migration_plan(migrations_dir)]


def open_connection(conninfo: str) -> psycopg.Connection:
    if not isinstance(conninfo, str) or not conninfo.strip():
        raise DefinitionError("STORAGE_ERROR", "Database connection configuration is required")
    try:
        return psycopg.connect(conninfo, connect_timeout=CONNECT_TIMEOUT_SECONDS)
    except psycopg.Error as exc:
        raise DefinitionError("STORAGE_ERROR", "Database connection failed") from exc


@contextlib.contextmanager
def managed_connection(conninfo: str) -> Iterator[psycopg.Connection]:
    """Own connection lifecycle without psycopg.__exit__'s implicit extra commit."""
    conn = open_connection(conninfo)
    try:
        yield conn
    except BaseException:
        if not conn.closed:
            with contextlib.suppress(psycopg.Error):
                conn.rollback()
        raise
    finally:
        if not conn.closed:
            conn.close()


def begin_bounded_transaction(conn: psycopg.Connection) -> None:
    conn.execute("SET TRANSACTION ISOLATION LEVEL READ COMMITTED")
    conn.execute(f"SET LOCAL lock_timeout = '{LOCK_TIMEOUT}'")
    conn.execute(f"SET LOCAL statement_timeout = '{STATEMENT_TIMEOUT}'")


def apply(conninfo: str, migrations_dir: Path | None = None) -> list[str]:
    """Apply ordered migrations atomically using an explicitly authorized migration connection."""
    plan = migration_plan(migrations_dir)
    expected = [(version, checksum) for version, checksum, _ in plan]
    completed: list[str] = []

    try:
        with managed_connection(conninfo) as conn:
            begin_bounded_transaction(conn)
            schema_exists = conn.execute(
                "SELECT to_regnamespace(%s) IS NOT NULL", (SCHEMA,)
            ).fetchone()[0]
            ledger_exists = conn.execute(
                "SELECT to_regclass(%s) IS NOT NULL", (LEDGER_TABLE,)
            ).fetchone()[0]

            if not schema_exists:
                conn.execute("CREATE SCHEMA ai_compose_kit")
                conn.execute(
                    "CREATE TABLE ai_compose_kit.schema_migration ("
                    "version text PRIMARY KEY, "
                    "checksum text NOT NULL CHECK (checksum ~ '^[0-9a-f]{64}$'), "
                    "applied_at timestamptz NOT NULL DEFAULT now())"
                )
                conn.execute("LOCK TABLE ai_compose_kit.schema_migration IN EXCLUSIVE MODE")
                current: list[tuple[str, str]] = []
            elif not ledger_exists:
                raise DefinitionError("STORAGE_ERROR", "Product schema exists without migration ledger")
            else:
                conn.execute("LOCK TABLE ai_compose_kit.schema_migration IN EXCLUSIVE MODE")
                current = conn.execute(
                    "SELECT version, checksum FROM ai_compose_kit.schema_migration ORDER BY version"
                ).fetchall()
                if not current:
                    raise DefinitionError("STORAGE_ERROR", "Migration ledger history is missing")
                if len(current) > len(expected) or current != expected[: len(current)]:
                    raise DefinitionError("STORAGE_ERROR", "Incompatible or tampered migration history")

            for version, checksum, sql_text in plan[len(current) :]:
                conn.execute(sql_text, prepare=False)
                conn.execute(
                    "INSERT INTO ai_compose_kit.schema_migration (version, checksum) VALUES (%s, %s)",
                    (version, checksum),
                )
                completed.append(version)

            conn.commit()
            return completed
    except DefinitionError:
        raise
    except psycopg.Error as exc:
        raise DefinitionError("STORAGE_ERROR", "Migration transaction failed") from exc


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if args:
        payload = json.dumps({"error": "USAGE"}, separators=(",", ":")) + "\n"
        sys.stderr.write(payload)
        sys.stderr.flush()
        return EXIT_CODES["USAGE"]

    conninfo = os.environ.get("AICOMPOSEKIT_MIGRATION_URL", "")
    try:
        completed = apply(conninfo)
    except DefinitionError as exc:
        payload = json.dumps({"error": exc.code}, separators=(",", ":")) + "\n"
        sys.stderr.write(payload)
        sys.stderr.flush()
        return EXIT_CODES.get(exc.code, 4)

    out = json.dumps({"applied": completed}, separators=(",", ":")) + "\n"
    sys.stdout.buffer.write(out.encode("utf-8"))
    sys.stdout.buffer.flush()
    return 0


if __name__ == "__main__":
    sys.exit(main())
