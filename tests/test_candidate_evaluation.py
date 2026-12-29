import hashlib
import json
from dataclasses import replace
from types import SimpleNamespace

import pytest
from test_run_command import MODEL, PROMPT, bundle

from ai_compose_kit.candidate_evaluation import Target, submit
from ai_compose_kit.definition import import_native
from ai_compose_kit.errors import DefinitionError
from ai_compose_kit.model import ModelResponse, ModelSettings
from ai_compose_kit.regression import Metric, Plan
from ai_compose_kit.run import RunRequest, run

AGENT = "ack-sample"
LOW = Target(2, MODEL)
HIGH = Target(2, "test/a/b#high")
PLAN = Plan(
    AGENT,
    "A",
    "task",
    "suite",
    1,
    "rubric-v1",
    "public",
    "none",
    "request-to-answer:all-calls-tools-retries",
    ("q",),
    ("source", "workflow"),
    {
        "quality": Metric("score", True, 0, quality=True),
        "total_tokens": Metric("tokens", False, 0),
        "elapsed_ms": Metric("ms", False, 0),
        "steps": Metric("steps", False, 0),
    },
    models=("test/a/b", "test/a/c"),
    efforts=("low", "high"),
)


def register(revision, **changes):
    config = json.loads(bundle(**changes))["native_config"]
    native = json.dumps({"agents": {AGENT: config}}).encode()
    return import_native(native, name="Sample", revision=revision)


@pytest.fixture
def source():
    rows = {2: bundle(), 3: register(3, system="new"), 4: register(4, system="later")}

    def read(agent, revision):
        assert agent == AGENT
        if revision not in rows:
            raise DefinitionError("NOT_FOUND")
        return rows[revision]

    assert read(AGENT, 2) == bundle()
    assert read(AGENT, 3) == register(3, system="new")
    return SimpleNamespace(get_bundle=read, rows=rows)


def ordinary(source):
    model = SimpleNamespace(
        complete=lambda request: ModelResponse(
            "ordinary", "stop", request.model, None, 0, 1, (), 1, request.model
        )
    )
    record, code = run(
        source,
        RunRequest(AGENT, 2, None, MODEL, None, PROMPT),
        ModelSettings("unused", (), "test", 20, 10),
        model,
    )
    assert code == 0 and record["output"] == "ordinary"
    assert record["definition_digest"] == hashlib.sha256(bundle()).hexdigest()


class Evaluator:
    def __init__(self, tokens=850):
        self.tokens = tokens
        self.requests = []
        self.prompts = []

    def __call__(self, pair):
        self.requests.append(pair)
        answer = "expected-answer"

        def answer_question(system, question, materials):
            self.prompts.append((system, question, materials))
            return "expected-answer"

        def score(side, label, tokens):
            config = json.loads(side.bundle)["native_config"]
            prompt = (config["system"], PROMPT, "allowed")
            assert answer not in str(prompt)
            passed = answer_question(*prompt) == answer
            model, effort = side.target.configuration.split("#")
            records = [{"case_id": "q", "status": "PASS" if passed else "FAIL"}]
            for metric, value in {
                "quality": int(passed),
                "total_tokens": tokens,
                "elapsed_ms": 10,
                "steps": 1,
            }.items():
                records.append({"case_id": "q", "metric": metric, "value": value})
            return {
                "run_id": label,
                "scope": pair.plan,
                "version": str(side.target.revision),
                "configuration": side.target.configuration,
                "digest": side.digest,
                "dataset": {"dataset_id": "suite", "revision": 1},
                "records": records,
                "checks": {"q": {"source": "PASS", "workflow": "PASS"}},
                "calls": {"q": [{"step": "answer", "model": model, "effort": effort, "tokens": tokens}]},
            }

        return score(pair.current, "old", 1000), score(pair.candidate, "new", self.tokens)


def test_pair(source):
    evaluator = Evaluator()
    source.rows[3] = register(3, system="new")
    assert source.get_bundle(AGENT, 3) == source.rows[3]
    assert not evaluator.requests
    ordinary(source)
    assert not evaluator.requests
    result = submit(source, PLAN, LOW, Target(3, MODEL), evaluator)
    [pair] = evaluator.requests
    assert pair.plan == PLAN
    assert pair.current.target == LOW and pair.candidate.target == Target(3, MODEL)
    for side in (pair.current, pair.candidate):
        assert side.digest == hashlib.sha256(source.rows[side.target.revision]).hexdigest()
    assert evaluator.prompts == [
        (json.loads(bundle())["native_config"]["system"], PROMPT, "allowed"),
        ("new", PROMPT, "allowed"),
    ]
    assert result["decision"] == "accept"
    assert result["pair"] == pair
    assert result["improved_count"] == 1
    [saving] = [row for row in result["changes"] if row["metric"] == "total_tokens"]
    assert saving["delta"] == -150
    ordinary(source)
    assert len(evaluator.requests) == 1


@pytest.mark.parametrize("model", ["test/a/c#low", "test/a/b#high"])
def test_registered_model_or_effort(source, model):
    source.rows[3] = register(3, model=model)
    evaluator = Evaluator()
    result = submit(source, PLAN, LOW, Target(3, model), evaluator)
    assert len(evaluator.requests) == 1
    assert result["decision"] == "review"
    assert len(result["call_changes"]) == 1


def test_app_default(source):
    evaluator = Evaluator()
    reads = []
    read = source.get_bundle

    def track(agent, revision):
        reads.append(revision)
        return read(agent, revision)

    source.get_bundle = track
    result = submit(source, PLAN, LOW, HIGH, evaluator)
    assert reads == [2]
    [pair] = evaluator.requests
    assert pair.current.digest == pair.candidate.digest
    assert result["decision"] == "review"
    assert result["call_changes"][0]["to"] == "high"
    ordinary(source)


def test_tie_and_no_change(source):
    evaluator = Evaluator(1000)
    assert submit(source, PLAN, LOW, LOW, evaluator)["decision"] == "keep"
    assert not evaluator.requests
    assert submit(source, PLAN, LOW, Target(3, MODEL), evaluator)["decision"] == "keep"
    assert len(evaluator.requests) == 1
    ordinary(source)


@pytest.mark.parametrize("failure", ["absent", "timeout", "empty"])
def test_unavailable(source, failure):
    attempts = []

    def unavailable(pair):
        attempts.append(pair)
        if failure == "timeout":
            raise TimeoutError

    result = submit(source, PLAN, LOW, Target(3, MODEL), None if failure == "absent" else unavailable)
    assert result["decision"] == "unverified"
    assert len(attempts) == int(failure != "absent")
    ordinary(source)


@pytest.mark.parametrize("change", ["revision", "rubric", "suite", "digest", "current", "swapped"])
def test_stale(source, change):
    target = Target(3, MODEL)
    evaluator = Evaluator()
    assert submit(source, PLAN, LOW, target, evaluator)["decision"] == "accept"
    old, new = evaluator(evaluator.requests[0])
    plan = PLAN
    if change == "revision":
        target = Target(4, MODEL)
    elif change == "rubric":
        plan = replace(PLAN, rubric="rubric-v2")
    elif change == "suite":
        plan = replace(PLAN, revision=2)
    elif change == "digest":
        source.rows[3] = register(3, system="changed")
    elif change == "current":
        old["digest"] = new["digest"]
    else:
        old, new = new, old
    snapshot = source.rows.copy()
    result = submit(source, plan, LOW, target, lambda pair: (old, new))
    assert result["decision"] == "unverified"
    assert source.rows == snapshot
    ordinary(source)


@pytest.mark.parametrize(
    "change", ["application", "both", "configuration", "actual", "incomplete", "missing_calls"]
)
def test_wrong_default_evidence(source, change):
    def wrong(pair):
        old, new = Evaluator()(pair)
        if change in ("application", "both"):
            scope = replace(PLAN, application="B", rubric="old" if change == "both" else PLAN.rubric)
            old["scope"] = new["scope"] = scope
        elif change == "configuration":
            new["configuration"] = "test/a/c#high"
        elif change == "actual":
            new["calls"]["q"][0]["effort"] = "low"
        elif change == "missing_calls":
            del new["calls"]
        else:
            new["records"].pop()
        return old, new

    assert submit(source, PLAN, LOW, HIGH, wrong)["decision"] == "unverified"
    ordinary(source)


def test_wrong_bundle_before_evaluation(source):
    source.rows[3] = source.rows[2]
    evaluator = Evaluator()
    with pytest.raises(DefinitionError, match="wrong definition"):
        submit(source, PLAN, LOW, Target(3, MODEL), evaluator)
    assert not evaluator.requests


def test_failed_check_blocks_savings(source):
    def failed(pair):
        old, new = Evaluator()(pair)
        new["checks"]["q"]["source"] = "FAIL"
        return old, new

    result = submit(source, PLAN, LOW, Target(3, MODEL), failed)
    assert result["decision"] == "keep"
    assert result["failed_checks"] == [{"case_id": "q", "check": "source"}]
    ordinary(source)


def test_missing_revision_before_evaluation(source):
    del source.rows[3]
    evaluator = Evaluator()
    with pytest.raises(DefinitionError) as error:
        submit(source, PLAN, LOW, Target(3, MODEL), evaluator)
    assert error.value.code == "NOT_FOUND"
    assert not evaluator.requests
