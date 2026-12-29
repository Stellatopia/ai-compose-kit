from dataclasses import replace
from unittest.mock import Mock, call

import pytest

from ai_compose_kit.errors import DefinitionError
from ai_compose_kit.expert_creation import (
    Approval,
    Lookup,
    Proposal,
    Receipt,
    create_expert,
)

T1 = Proposal("A", "T1", "Financial Analyst", 1, "analysis", "binding-1", "ack-finance", 2, "private-1")
APPROVED = Approval("Kover", T1, "create")
I2 = Receipt(T1, "I2")


@pytest.fixture
def flow():
    callbacks = Mock()
    callbacks.review.return_value = APPROVED
    callbacks.lookup.return_value = Lookup.ABSENT
    callbacks.submit.return_value = "I2"

    def run(proposal=T1, app="A"):
        return create_expert(
            app, proposal, read_approval=callbacks.review, lookup=callbacks.lookup, submit=callbacks.submit
        )

    return run, callbacks


@pytest.mark.parametrize("lost", [False, True])
def test_approved_and_replayed(flow, lost):
    run, callbacks = flow
    callbacks.lookup.side_effect = [Lookup.ABSENT, I2, I2]
    if lost:
        callbacks.submit.side_effect = TimeoutError
    assert run() == run() == "I2"
    assert callbacks.mock_calls == [
        call.review("A", "T1"),
        call.lookup("A", "T1"),
        call.submit(T1),
        call.lookup("A", "T1"),
        call.review("A", "T1"),
        call.lookup("A", "T1"),
    ]


def test_reuse(flow):
    run, callbacks = flow
    callbacks.review.return_value = Approval("Kover", T1, "reuse", "I1")
    assert run() == "I1"
    assert callbacks.mock_calls == [call.review("A", "T1")]


@pytest.mark.parametrize(
    "change",
    [
        {"app": "B"},
        {"request": "T2"},
        {"version": 2},
        {"duties": "audit"},
        {"binding": "binding-2"},
        {"definition_id": "ack-other"},
        {"revision": 3},
        {"private_ref": "private-2"},
    ],
)
def test_changed_proposal(flow, change):
    run, callbacks = flow
    with pytest.raises(DefinitionError, match="UNAUTHORIZED"):
        run(replace(T1, **change))
    callbacks.lookup.assert_not_called()
    callbacks.submit.assert_not_called()


@pytest.mark.parametrize(
    "review",
    [
        None,
        True,
        {"reviewer": "Kover", "approved": True},
        replace(APPROVED, reviewer="other"),
        replace(APPROVED, decision=True),
        replace(APPROVED, decision="deny"),
        replace(APPROVED, proposal=replace(T1, app="B")),
        replace(APPROVED, proposal=replace(T1, version=2)),
        replace(APPROVED, decision="reuse"),
        replace(APPROVED, reuse_id="I1"),
    ],
)
def test_invalid_review(flow, review):
    run, callbacks = flow
    callbacks.review.return_value = review
    with pytest.raises(DefinitionError, match="UNAUTHORIZED"):
        run()
    callbacks.lookup.assert_not_called()
    callbacks.submit.assert_not_called()


def test_wrong_trusted_app(flow):
    run, callbacks = flow
    with pytest.raises(DefinitionError, match="UNAUTHORIZED"):
        run(app="B")
    assert not callbacks.mock_calls


def test_unknown_then_recovery(flow):
    run, callbacks = flow
    callbacks.submit.side_effect = TimeoutError
    callbacks.lookup.side_effect = [Lookup.ABSENT, Lookup.UNKNOWN, TimeoutError, I2]
    assert run() is None
    assert run() is None
    assert run() == "I2"
    callbacks.submit.assert_called_once_with(T1)
    assert callbacks.lookup.call_args_list == [call("A", "T1")] * 4


@pytest.mark.parametrize(
    "readback",
    [
        Lookup.ABSENT,
        Lookup.UNKNOWN,
        Receipt(T1, "I3"),
        Receipt(replace(T1, revision=3), "I2"),
        Receipt(T1, ""),
    ],
)
def test_unconfirmed_response(flow, readback):
    run, callbacks = flow
    callbacks.lookup.side_effect = [Lookup.ABSENT, readback]
    assert run() is None
    callbacks.submit.assert_called_once_with(T1)


def test_existing_other_revision(flow):
    run, callbacks = flow
    callbacks.lookup.return_value = Receipt(replace(T1, version=2), "I2")
    assert run() is None
    callbacks.submit.assert_not_called()


def test_approval_withdrawn_before_replay(flow):
    run, callbacks = flow
    callbacks.lookup.side_effect = [Lookup.ABSENT, I2]
    callbacks.review.side_effect = [APPROVED, None]
    assert run() == "I2"
    with pytest.raises(DefinitionError, match="UNAUTHORIZED"):
        run()
    callbacks.submit.assert_called_once_with(T1)


@pytest.mark.parametrize(
    "change", [{"version": True}, {"revision": True}, {"request": ""}, {"private_ref": None}]
)
def test_invalid_proposal(change):
    with pytest.raises(DefinitionError) as error:
        replace(T1, **change)
    assert error.value.code == "INVALID_INPUT"


def test_unknown_before_submission(flow):
    run, callbacks = flow
    callbacks.lookup.return_value = Lookup.UNKNOWN
    assert run() is None
    callbacks.submit.assert_not_called()


def test_lost_reply_with_no_confirmation(flow):
    run, callbacks = flow
    callbacks.submit.return_value = None
    callbacks.lookup.side_effect = [Lookup.ABSENT, Lookup.UNKNOWN, Lookup.UNKNOWN, I2]
    assert run() is None
    assert run() is None
    assert run() == "I2"
    callbacks.submit.assert_called_once_with(T1)


def test_fresh_approval_for_changed_version(flow):
    run, callbacks = flow
    updated = replace(T1, version=2, duties="audit")
    callbacks.review.return_value = replace(APPROVED, proposal=updated)
    callbacks.lookup.side_effect = [Lookup.ABSENT, Receipt(updated, "I2")]
    assert run(updated) == "I2"
    callbacks.submit.assert_called_once_with(updated)
