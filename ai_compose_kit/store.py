"""Explicit-connection PostgreSQL 16 revision store.

No connection or environment access at import or construction time.
Normal store operations validate migration readiness and never migrate or provision schema.
"""

from __future__ import annotations

import psycopg

from ai_compose_kit.definition import (
    parse_and_validate_bundle,
    validate_definition_id,
    validate_revision,
)
from ai_compose_kit.errors import DefinitionError
from ai_compose_kit.migrate import begin_bounded_transaction, expected_history, managed_connection

MIN_LIST_LIMIT = 1
MAX_LIST_LIMIT = 100


def _is_strict_int(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _verify_schema_ready(conn: psycopg.Connection) -> None:
    expected = expected_history()
    current = conn.execute(
        "SELECT version, checksum FROM ai_compose_kit.schema_migration ORDER BY version"
    ).fetchall()
    if current != expected:
        raise DefinitionError("STORAGE_ERROR", "Incompatible or missing migration history")


def _verify_stored_bundle(
    raw_bytes: bytes, expected_id: str, expected_revision: int
) -> tuple[dict[str, object], bytes]:
    try:
        envelope, canonical = parse_and_validate_bundle(raw_bytes)
    except DefinitionError as exc:
        raise DefinitionError("STORAGE_ERROR", "Stored bundle failed validation") from exc
    if raw_bytes != canonical:
        raise DefinitionError("STORAGE_ERROR", "Stored bundle is not canonical")
    if envelope["definition_id"] != expected_id or envelope["revision"] != expected_revision:
        raise DefinitionError("STORAGE_ERROR", "Stored bundle identity mismatch")
    return envelope, canonical


class RevisionStore:
    def __init__(self, conninfo: str) -> None:
        self._conninfo = conninfo

    def import_bundle(self, data: bytes) -> str:
        envelope, canonical = parse_and_validate_bundle(data)
        definition_id = envelope["definition_id"]
        revision = envelope["revision"]
        assert isinstance(definition_id, str)
        assert isinstance(revision, int)

        try:
            with managed_connection(self._conninfo) as conn:
                begin_bounded_transaction(conn)
                _verify_schema_ready(conn)
                inserted = conn.execute(
                    "INSERT INTO ai_compose_kit.agent_definition_revision "
                    "(definition_id, revision, bundle) VALUES (%s, %s, %s) "
                    "ON CONFLICT (definition_id, revision) DO NOTHING "
                    "RETURNING revision",
                    (definition_id, revision, canonical),
                ).fetchone()
                if inserted is not None:
                    conn.commit()
                    return "created"

                existing = conn.execute(
                    "SELECT bundle FROM ai_compose_kit.agent_definition_revision "
                    "WHERE definition_id = %s AND revision = %s",
                    (definition_id, revision),
                ).fetchone()
                if existing is None:
                    raise DefinitionError("STORAGE_ERROR", "Existing revision not readable")

                _, stored_canonical = _verify_stored_bundle(bytes(existing[0]), definition_id, revision)
                if stored_canonical == canonical:
                    conn.commit()
                    return "unchanged"
                conn.rollback()
                raise DefinitionError("REVISION_CONFLICT", "Revision already exists with differing bytes")
        except DefinitionError:
            raise
        except psycopg.Error as exc:
            raise DefinitionError("STORAGE_ERROR", "Database import failed") from exc

    def get_bundle(self, definition_id: str, revision: int) -> bytes:
        validated_id = validate_definition_id(definition_id)
        validated_revision = validate_revision(revision)

        try:
            with managed_connection(self._conninfo) as conn:
                begin_bounded_transaction(conn)
                _verify_schema_ready(conn)
                row = conn.execute(
                    "SELECT bundle FROM ai_compose_kit.agent_definition_revision "
                    "WHERE definition_id = %s AND revision = %s",
                    (validated_id, validated_revision),
                ).fetchone()
                conn.rollback()
        except DefinitionError:
            raise
        except psycopg.Error as exc:
            raise DefinitionError("STORAGE_ERROR", "Database read failed") from exc

        if row is None:
            raise DefinitionError("NOT_FOUND", "Definition revision not found")
        _, canonical = _verify_stored_bundle(bytes(row[0]), validated_id, validated_revision)
        return canonical

    def list_revisions(
        self,
        *,
        limit: int = MAX_LIST_LIMIT,
        after: tuple[str, int] | None = None,
    ) -> list[dict[str, object]]:
        if not _is_strict_int(limit) or not (MIN_LIST_LIMIT <= limit <= MAX_LIST_LIMIT):
            raise DefinitionError("INVALID_INPUT", "Invalid list limit")
        validated_after: tuple[str, int] | None = None
        if after is not None:
            if not isinstance(after, tuple) or len(after) != 2:
                raise DefinitionError("INVALID_INPUT", "Invalid cursor")
            validated_after = (validate_definition_id(after[0]), validate_revision(after[1]))

        try:
            with managed_connection(self._conninfo) as conn:
                begin_bounded_transaction(conn)
                _verify_schema_ready(conn)
                if validated_after is None:
                    rows = conn.execute(
                        "SELECT definition_id, revision, bundle "
                        "FROM ai_compose_kit.agent_definition_revision "
                        'ORDER BY definition_id COLLATE "C" ASC, revision ASC '
                        "LIMIT %s",
                        (limit,),
                    ).fetchall()
                else:
                    after_id, after_rev = validated_after
                    rows = conn.execute(
                        "SELECT definition_id, revision, bundle "
                        "FROM ai_compose_kit.agent_definition_revision "
                        'WHERE (definition_id COLLATE "C", revision) > (%s COLLATE "C", %s) '
                        'ORDER BY definition_id COLLATE "C" ASC, revision ASC '
                        "LIMIT %s",
                        (after_id, after_rev, limit),
                    ).fetchall()
                conn.rollback()
        except DefinitionError:
            raise
        except psycopg.Error as exc:
            raise DefinitionError("STORAGE_ERROR", "Database list failed") from exc

        result: list[dict[str, object]] = []
        for row_id, row_rev, raw_bundle in rows:
            envelope, _ = _verify_stored_bundle(bytes(raw_bundle), row_id, row_rev)
            result.append(
                {
                    "definition_id": envelope["definition_id"],
                    "revision": envelope["revision"],
                    "name": envelope["name"],
                    "harness": envelope["harness"],
                }
            )
        return result
