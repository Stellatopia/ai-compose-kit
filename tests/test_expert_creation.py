from dataclasses import replace
from unittest.mock import Mock, call
from uuid import UUID

import pytest

from ai_compose_kit.errors import DefinitionError
from ai_compose_kit.expert_creation import (
    Approval,
    ApprovedRequest,
    Binding,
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


P1 = Proposal("A", "P1", "Financial Analyst", 1, "D", "F", "ack-analyst", 2, "L1", task="T1")
DECISION = Approval("Kover", P1, "create")
REQUEST = ApprovedRequest("A", "P1", "1", "ack-analyst", 2, "L1")
ROW = Binding(UUID("aabbccdd-1234-4321-8123-0123456789ab"), REQUEST)


@pytest.fixture
def host():
    callbacks = Mock()
    callbacks.review.return_value = DECISION
    callbacks.lookup.return_value = Lookup.ABSENT
    callbacks.claim.side_effect = [True, False]
    callbacks.bind.return_value = ROW

    def run(proposal=P1):
        return create_expert(
            "A",
            proposal,
            read_approval=callbacks.review,
            lookup=callbacks.lookup,
            claim_first=callbacks.claim,
            submit=callbacks.bind,
        )

    return run, callbacks


def test_first_and_reconnect(host):
    run, callbacks = host
    callbacks.lookup.side_effect = [Lookup.ABSENT, ROW, ROW]
    assert run() == run() == str(ROW.instance_id)
    callbacks.bind.assert_called_once_with(REQUEST)
    callbacks.claim.assert_called_once_with("A", "P1")
    assert callbacks.lookup.call_args_list == [call("A", "P1")] * 3


def test_reuse_without_write(host):
    run, callbacks = host
    callbacks.review.return_value = replace(DECISION, decision="reuse", reuse_id="I1")
    assert run() == "I1"
    assert callbacks.mock_calls == [call.review("A", "P1")]


@pytest.mark.parametrize(
    "change", [{"duties": "D2"}, {"binding": "F2"}, {"task": "T2"}, {"private_ref": "L2"}]
)
def test_snapshot_conflict(host, change):
    run, callbacks = host
    with pytest.raises(DefinitionError, match="UNAUTHORIZED"):
        run(replace(P1, **change))
    callbacks.lookup.assert_not_called()
    callbacks.bind.assert_not_called()


def test_withdrawn_before_bind(host):
    run, callbacks = host
    callbacks.review.side_effect = [DECISION, None]
    with pytest.raises(DefinitionError, match="UNAUTHORIZED"):
        run()
    callbacks.bind.assert_not_called()


def test_uncertain_commit(host):
    run, callbacks = host
    callbacks.bind.side_effect = DefinitionError("STORAGE_ERROR")
    callbacks.lookup.side_effect = [Lookup.ABSENT, TimeoutError, Lookup.ABSENT, ROW]
    assert run() is None
    assert run() is None
    assert run() == str(ROW.instance_id)
    callbacks.bind.assert_called_once_with(REQUEST)


@pytest.mark.parametrize("failure", [DefinitionError("STORAGE_ERROR"), TimeoutError, Lookup.UNKNOWN])
def test_first_read_failure(host, failure):
    run, callbacks = host
    callbacks.lookup.side_effect = [failure]
    assert run() is None
    callbacks.claim.assert_not_called()
    callbacks.bind.assert_not_called()


@pytest.mark.parametrize("change", [{"private_ref": "L2"}, {"candidate_version": "01"}, {"revision": 3}])
def test_different_row(host, change):
    run, callbacks = host
    callbacks.lookup.side_effect = [Lookup.ABSENT, replace(ROW, request=replace(REQUEST, **change))]
    assert run() is None
    callbacks.bind.assert_called_once_with(REQUEST)


@pytest.mark.parametrize("reply", [None, TimeoutError, replace(ROW, instance_id=UUID(int=1))])
def test_pending_until_reentry(host, reply):
    run, callbacks = host
    callbacks.bind.side_effect = [reply]
    callbacks.lookup.side_effect = [Lookup.ABSENT, ROW, ROW]
    assert run() is None
    assert run() == str(ROW.instance_id)
    callbacks.bind.assert_called_once_with(REQUEST)


@pytest.mark.parametrize("eligible", [None, False])
def test_absence_without_eligibility(host, eligible):
    run, callbacks = host
    callbacks.claim.side_effect = [eligible]
    assert run() is None
    callbacks.bind.assert_not_called()


def test_conflicting_key(host):
    run, callbacks = host
    callbacks.lookup.side_effect = DefinitionError("REVISION_CONFLICT")
    with pytest.raises(DefinitionError, match="REVISION_CONFLICT"):
        run()
    callbacks.bind.assert_not_called()


def test_non_uuid(host):
    run, callbacks = host
    callbacks.lookup.return_value = replace(ROW, instance_id=str(ROW.instance_id))
    assert run() is None
    callbacks.bind.assert_not_called()
