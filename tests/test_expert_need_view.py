import pytest

from ai_compose_kit.errors import DefinitionError
from ai_compose_kit.expert_need_view import review_need

TOPIC = "financial reports"
TASK = {"topic": TOPIC, "need_ref": "T1", "eligible": True}
HOST = dict(TASK, host="Alex", submitter="Alex")
SOURCE = ("private question", "private identity", "private link")


def review(catalog, tasks=(TASK,), reports=(), allowed=None):
    return review_need(TOPIC, "Financial Analyst", catalog, tasks, reports, allowed or {})


def test_first_task_retry_and_approval():
    expected = {
        "topic": TOPIC,
        "distinct_count": 1,
        "action": "gap",
        "candidate": "Financial Analyst",
        "experts": (),
        "sources": (SOURCE,),
    }
    assert review({}, allowed={"T1": SOURCE}) == expected
    assert review({}, [TASK, TASK], allowed={"T1": SOURCE}) == expected
    approved = review({"expert-1": "full"}, [TASK, TASK], allowed={"T1": SOURCE})
    assert approved == dict(expected, action="reuse", candidate=None, experts=("expert-1",))
    assert review({"expert-1": "full"}, []) == dict(approved, distinct_count=0, sources=())


def test_source_revocation_keeps_aggregate():
    other = ("approved context", "approved identity", "approved link")
    tasks = [TASK, dict(TASK, need_ref="T2")]
    before = review({}, tasks, allowed={"T1": SOURCE, "T2": other})
    assert before["sources"] == (SOURCE, other)
    assert review({}, tasks, allowed={"T2": other}) == dict(before, sources=(other,))


def test_cross_app_and_host_rules():
    app_a = [dict(TASK, need_ref=f"A{i}") for i in range(6)]
    app_b = [dict(HOST, need_ref=f"B{i}") for i in range(4)]
    participant = dict(HOST, submitter="guest", need_ref="extra")
    reports = app_b + [app_b[0], participant, dict(HOST, need_ref="A0")]
    assert review({}, app_a, reports, {"extra": SOURCE}) == {
        "topic": TOPIC,
        "distinct_count": 10,
        "action": "gap",
        "candidate": "Financial Analyst",
        "experts": (),
        "sources": (),
    }
    with pytest.raises(DefinitionError):
        review({}, app_a, reports + [dict(HOST, host="B", submitter="B", need_ref="B0")])


def test_coverage_and_unknown():
    assert review({"a": "joint", "b": "joint"})["action"] == "collaborate"
    for catalog in (None, {"Financial Analyst": "unknown"}):
        result = review(catalog)
        assert result["action"] == "pending"
        assert result["candidate"] is None
        assert result["distinct_count"] == 1


def test_direct_tasks_cannot_claim_hosts_or_default_to_eligible():
    for task in (HOST, dict(TASK, eligible=1), {"topic": TOPIC, "need_ref": "T1"}):
        with pytest.raises(DefinitionError):
            review({}, [task])
    assert review({}, [dict(TASK, eligible=False)], [dict(HOST, submitter="guest")])["distinct_count"] == 0
