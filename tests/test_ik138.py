from dataclasses import replace
from types import SimpleNamespace
from uuid import UUID

import psycopg
import pytest
from test_agent_identity import Connection
from test_expert_creation import DECISION, P1

from ai_compose_kit import agent_identity as identity
from ai_compose_kit import expert_creation as creation
from ai_compose_kit.errors import DefinitionError


@pytest.mark.parametrize("mode", ["raw", "normal", "lost", "withdraw", "reuse", "first_failure"])
def test_chain(monkeypatch, mode):
    connections = []
    rows = []
    claims = []
    submits = []
    reviews = []
    request = identity.ApprovedRequest("A", "P1", "1", "ack-analyst", 2, "L1")

    def connect(info):
        assert info == "fixture"
        conn = Connection()
        connections.append(conn)
        conn.closed = False
        conn.close = lambda: setattr(conn, "closed", True)
        conn.rollback = lambda: None
        if rows:
            stored = rows[0]
            conn.existing = (stored[0], *stored[3:])
        if mode == "lost" and len(connections) == 3:
            conn.existing = None

        def commit():
            if conn.writes:
                rows.extend(conn.writes)
                if mode == "lost":
                    raise psycopg.OperationalError()
            conn.commits += 1

        conn.commit = commit
        return conn

    monkeypatch.setattr("ai_compose_kit.migrate.open_connection", connect)

    def review(*key):
        assert key == ("A", "P1")
        reviews.append(key)
        if mode == "withdraw" and len(reviews) == 2:
            return None
        if mode == "reuse":
            return replace(DECISION, decision="reuse", reuse_id="existing")
        return DECISION

    def lookup(*key):
        assert key == ("A", "P1")
        if mode == "first_failure" or (mode == "lost" and len(connections) == 2 and len(reviews) == 2):
            monkeypatch.setattr("ai_compose_kit.migrate.open_connection", fail)
        try:
            result = identity.lookup("fixture", request)
        finally:
            monkeypatch.setattr("ai_compose_kit.migrate.open_connection", connect)
        return creation.Lookup.ABSENT if result is None else result

    def fail(_):
        raise DefinitionError("STORAGE_ERROR")

    def claim(*key):
        assert key == ("A", "P1")
        claims.append(key)
        return len(claims) == 1

    def submit(value):
        submits.append(value)
        assert type(value) is identity.ApprovedRequest
        assert value == request
        return identity.bind("fixture", value)

    def run(proposal=P1):
        return creation.create_expert(
            "A", proposal, read_approval=review, lookup=lookup, claim_first=claim, submit=submit
        )

    if mode == "withdraw":
        with pytest.raises(DefinitionError) as error:
            run()
        assert error.value.code == "UNAUTHORIZED"
        assert not submits and not rows
        return
    if mode in {"reuse", "first_failure"}:
        assert run() == ("existing" if mode == "reuse" else None)
        assert not submits and not claims and not rows
        return
    first = run()
    assert len(rows) == 1
    uid = str(rows[0][0])
    if mode == "lost":
        assert first is None
        assert run() is None
    else:
        assert first == uid
    assert run() == uid
    assert submits == [request]
    assert len(rows) == 1
    assert all(conn.closed for conn in connections)
    assert [len(conn.writes) for conn in connections] == [0, 1, 0, 0]
    with pytest.raises(DefinitionError, match="UNAUTHORIZED"):
        run(replace(P1, duties="D2"))
    with pytest.raises(DefinitionError) as error:
        identity.lookup("fixture", replace(request, private_ref="L2"))
    assert error.value.code == "REVISION_CONFLICT"
    assert run() == uid
    assert len(submits) == len(rows) == 1


def test_foreign_types(monkeypatch):
    request = identity.ApprovedRequest("A", "P1", "1", "ack-analyst", 2, "L1")
    foreign = SimpleNamespace(**vars(request))
    monkeypatch.setattr(
        "ai_compose_kit.migrate.open_connection", lambda _: pytest.fail("unexpected connection")
    )
    with pytest.raises(DefinitionError, match="INVALID_INPUT"):
        identity.bind("fixture", foreign)
    binding = identity.Binding(UUID(int=1), request)
    for result in (SimpleNamespace(**vars(binding)), replace(binding, request=foreign)):
        assert (
            creation.create_expert(
                "A",
                P1,
                read_approval=lambda *_: DECISION,
                lookup=lambda *_, value=result: value,
                claim_first=lambda *_: pytest.fail("unexpected claim"),
                submit=lambda _: pytest.fail("unexpected write"),
            )
            is None
        )
