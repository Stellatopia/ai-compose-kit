"""Bind or look up a trusted application's approved request."""

from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from uuid import UUID, uuid4

import psycopg

from ai_compose_kit.definition import validate_definition_id, validate_revision
from ai_compose_kit.errors import DefinitionError
from ai_compose_kit.migrate import begin_bounded_transaction, managed_connection
from ai_compose_kit.store import _verify_schema_ready, _verify_stored_bundle


@dataclass(frozen=True)
class ApprovedRequest:
    application: str
    request_ref: str
    candidate_version: str
    definition_id: str
    revision: int
    private_ref: str

    def __post_init__(self):
        for value in (self.application, self.request_ref, self.candidate_version, self.private_ref):
            if not isinstance(value, str) or not value.strip() or value != value.strip() or "\x00" in value:
                raise DefinitionError("INVALID_INPUT")
            try:
                encoded = value.encode()
            except UnicodeEncodeError:
                raise DefinitionError("INVALID_INPUT") from None
            if len(encoded) > 512:
                raise DefinitionError("INVALID_INPUT")
        validate_definition_id(self.definition_id)
        validate_revision(self.revision)


@dataclass(frozen=True)
class Binding:
    instance_id: UUID
    request: ApprovedRequest


def _existing(conn: psycopg.Connection, request: ApprovedRequest) -> Binding | None:
    row = conn.execute(
        "SELECT instance_id, candidate_version, definition_id, revision, private_ref "
        "FROM ai_compose_kit.agent_identity WHERE application=%s AND request_ref=%s",
        (request.application, request.request_ref),
    ).fetchone()
    if row is None:
        return None
    if row[1:] != (request.candidate_version, request.definition_id, request.revision, request.private_ref):
        raise DefinitionError("REVISION_CONFLICT", "Approved request differs from stored binding")
    return Binding(row[0], request)


def _insert(conn: psycopg.Connection, request: ApprovedRequest) -> Binding:
    row = conn.execute(
        "INSERT INTO ai_compose_kit.agent_identity "
        "(instance_id, application, request_ref, candidate_version, definition_id, revision, private_ref) "
        "VALUES (%s, %s, %s, %s, %s, %s, %s) ON CONFLICT DO NOTHING RETURNING instance_id",
        (
            uuid4(),
            request.application,
            request.request_ref,
            request.candidate_version,
            request.definition_id,
            request.revision,
            request.private_ref,
        ),
    ).fetchone()
    if row is not None:
        return Binding(row[0], request)
    # READ COMMITTED gives this separate statement a snapshot after the competing insert.
    winner = _existing(conn, request)
    if winner is None:
        raise DefinitionError("REVISION_CONFLICT", "Instance or private reference already bound")
    return winner


@contextmanager
def _verified_transaction(conninfo: str, request: ApprovedRequest) -> Iterator[psycopg.Connection]:
    if type(request) is not ApprovedRequest:
        raise DefinitionError("INVALID_INPUT")
    try:
        with managed_connection(conninfo) as conn:
            begin_bounded_transaction(conn)
            _verify_schema_ready(conn)
            revision = conn.execute(
                "SELECT bundle FROM ai_compose_kit.agent_definition_revision "
                "WHERE definition_id=%s AND revision=%s",
                (request.definition_id, request.revision),
            ).fetchone()
            if revision is None:
                raise DefinitionError("NOT_FOUND")
            _verify_stored_bundle(bytes(revision[0]), request.definition_id, request.revision)
            yield conn
            conn.commit()
    except psycopg.Error:
        raise DefinitionError("STORAGE_ERROR", "Identity transaction failed") from None


def lookup(conninfo: str, request: ApprovedRequest) -> Binding | None:
    """Read the exact approved binding. Only a verified miss returns None."""
    with _verified_transaction(conninfo, request) as conn:
        return _existing(conn, request)


def bind(conninfo: str, request: ApprovedRequest) -> Binding:
    """Return only after commit. Retry an unknown outcome with the same approved fields."""
    with _verified_transaction(conninfo, request) as conn:
        return _existing(conn, request) or _insert(conn, request)
