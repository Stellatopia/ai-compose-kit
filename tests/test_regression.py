"""Reserve item A07: comparative regression over fixed recorded outcomes.

Literal oracle: specs/regression/fixtures/regression-v1.json.
"""

import copy
import json
from dataclasses import replace
from pathlib import Path

import pytest

from ai_compose_kit.errors import DefinitionError
from ai_compose_kit.regression import Metric, Plan, _differences, compare_runs, decide, validate_run

FIXTURE = Path(__file__).resolve().parents[1] / "specs" / "regression" / "fixtures"
DOCUMENT = json.loads((FIXTURE / "regression-v1.json").read_text(encoding="utf-8"))


def run(records, run_id, dataset=None):
    return {"run_id": run_id, "dataset": dataset or DOCUMENT["dataset"], "records": records}


def diagnostic(before, after, *, higher_is_better=None, tolerance=0.0):
    directions = higher_is_better or {}
    rules = {
        r["metric"]: Metric("fixture", directions.get(r["metric"], True), tolerance)
        for r in before["records"]
        if "metric" in r
    }
    return _differences(before, after, metrics=rules)


def compare(document=DOCUMENT, **overrides):
    options = {"higher_is_better": document["higher_is_better"], "tolerance": document["tolerance"]}
    options.update(overrides)
    return diagnostic(
        run(document["baseline"], "baseline-1"),
        run(document["candidate"], "candidate-1"),
        **options,
    )


def test_literal_comparison():
    report = compare()
    assert report.pop("changes")
    assert report == DOCUMENT["expected"]
    assert decide(report) == "reject"


def test_clean_candidate_is_kept():
    records = [
        {"case_id": "c1", "status": "PASS"},
        {"case_id": "c1", "metric": "m.accuracy", "value": 0.5},
    ]
    same = diagnostic(run(records, "a"), run(copy.deepcopy(records), "b"))
    assert same["regressed"] is False and same["regressions"] == []
    assert same["unchanged_count"] == 2 and decide(same) == "keep"


def test_direction_and_tolerance_control_numeric_regressions():
    baseline = run([{"case_id": "c1", "metric": "m.latency_ms", "value": 100}], "a")
    slower = run([{"case_id": "c1", "metric": "m.latency_ms", "value": 105}], "b")
    # Default direction is higher-is-better, so a higher latency counts as an improvement.
    assert diagnostic(baseline, slower)["regressed"] is False
    assert diagnostic(baseline, slower, higher_is_better={"m.latency_ms": False})["regressed"] is True
    # Within tolerance nothing changes, in either direction.
    assert diagnostic(baseline, slower, tolerance=5)["regressed"] is False
    assert diagnostic(baseline, slower, tolerance=4.99, higher_is_better={"m.latency_ms": False})["regressed"]


def test_missing_and_new_records():
    baseline = run([{"case_id": "c1", "status": "PASS"}, {"case_id": "c2", "status": "FAIL"}], "a")
    candidate = run([{"case_id": "c3", "status": "FAIL"}], "b")
    report = diagnostic(baseline, candidate)
    assert [entry["case_id"] for entry in report["missing_in_candidate"]] == ["c1", "c2"]
    assert [entry["case_id"] for entry in report["regressions"]] == ["c1"]
    assert [entry["case_id"] for entry in report["new_in_candidate"]] == ["c3"]
    assert decide(report) == "reject"


def test_both_failing_is_neither_fixed_nor_regressed():
    report = diagnostic(
        run([{"case_id": "c", "status": "FAIL"}], "a"), run([{"case_id": "c", "status": "ERROR"}], "b")
    )
    assert report["regressed"] is False and report["fixed"] == [] and report["unchanged_count"] == 1


@pytest.mark.parametrize(
    "name,records",
    [
        ("duplicate", [{"case_id": "c", "status": "PASS"}, {"case_id": "c", "status": "FAIL"}]),
        (
            "duplicate-metric",
            [{"case_id": "c", "metric": "m", "value": 1}, {"case_id": "c", "metric": "m", "value": 2}],
        ),
        ("bad-status", [{"case_id": "c", "status": "ok"}]),
        ("non-finite", [{"case_id": "c", "metric": "m", "value": "n/a"}]),
        ("nan", [{"case_id": "c", "metric": "m", "value": float("nan")}]),
        ("boolean-value", [{"case_id": "c", "metric": "m", "value": True}]),
        ("mixed-shape", [{"case_id": "c", "status": "PASS", "metric": "m"}]),
        ("empty-case-id", [{"case_id": "", "status": "PASS"}]),
    ],
)
def test_invalid_records_are_refused(name, records):
    with pytest.raises(DefinitionError):
        validate_run(run(records, "a"))


def test_run_level_refusals():
    good = [{"case_id": "c", "status": "PASS"}]
    for broken in (
        {"run_id": "a", "records": good},
        {"run_id": "", "dataset": DOCUMENT["dataset"], "records": good},
        {"run_id": "a", "dataset": {"dataset_id": "d"}, "records": good},
        {"run_id": "a", "dataset": {"dataset_id": "d", "revision": 0}, "records": good},
        {"run_id": "a", "dataset": DOCUMENT["dataset"], "records": "no"},
        [1, 2],
    ):
        with pytest.raises(DefinitionError):
            validate_run(broken)
    with pytest.raises(DefinitionError):
        diagnostic(run(good, "a"), run(good, "a"))
    with pytest.raises(DefinitionError):
        diagnostic(run(good, "a"), run(good, "b", dataset={"dataset_id": "other", "revision": 1}))
    good = [*good, {"case_id": "c", "metric": "accuracy", "value": 1}]
    with pytest.raises(DefinitionError):
        diagnostic(run(good, "a"), run(good, "b"), tolerance=-1)
    with pytest.raises(DefinitionError):
        diagnostic(run(good, "a"), run(good, "b"), tolerance=float("inf"))


def test_inputs_are_not_mutated():
    baseline, candidate = run(DOCUMENT["baseline"], "a"), run(DOCUMENT["candidate"], "b")
    before = copy.deepcopy(baseline), copy.deepcopy(candidate)
    diagnostic(baseline, candidate, higher_is_better=DOCUMENT["higher_is_better"], tolerance=0.01)
    assert (baseline, candidate) == before


PLAN = Plan(
    expert="reader",
    application="A",
    task="summary",
    dataset_id="fixed",
    revision=1,
    rubric="v1",
    sources="snapshot-1",
    tools="tools-1",
    measurement="request-to-answer:all-calls-tools-retries",
    cases=("c1", "c2"),
    checks=("source", "coverage", "workflow"),
    skill="summarize",
    metrics={
        "accuracy": Metric("percentage points", True, 1, quality=True),
        "total_tokens": Metric("tokens", False, 0),
        "elapsed_ms": Metric("ms", False, 100),
        "steps": Metric("steps", False, 0),
        "skill_length": Metric("tokens", False, 0),
    },
    models=("L", "H"),
    efforts=("low", "high"),
)


def scored(run_id, plan=PLAN):
    records = []
    for case in plan.cases:
        records.append({"case_id": case, "status": "PASS"})
        for metric, value in {
            "accuracy": 90,
            "total_tokens": 1000,
            "elapsed_ms": 3000,
            "steps": 5,
            "skill_length": 400,
        }.items():
            records.append({"case_id": case, "metric": metric, "value": value})
    return {
        "run_id": run_id,
        "version": "r1",
        "configuration": run_id,
        "scope": plan,
        "dataset": {"dataset_id": "fixed", "revision": 1},
        "records": records,
        "checks": {case: dict.fromkeys(plan.checks, "PASS") for case in plan.cases},
        "calls": {
            case: [{"step": "answer", "model": "H", "effort": "high", "tokens": 800}] for case in plan.cases
        },
    }


def change(run, metric, value):
    next(r for r in run["records"] if r.get("metric") == metric)["value"] = value


def test_same_revision_token_gain():
    before, after = scored("a"), scored("b")
    change(after, "total_tokens", 850)
    after["records"].reverse()
    original = repr((before, after))
    report = compare_runs(before, after, plan=PLAN)
    assert report["decision"] == "accept" and report["improved_count"] == 1
    assert report["scope"].application == "A"
    assert report["baseline"]["version"] == report["candidate"]["version"] == "r1"
    assert report["baseline"]["configuration"] == "a" and report["candidate"]["configuration"] == "b"
    assert {
        "case_id": "c1",
        "metric": "total_tokens",
        "unit": "tokens",
        "from": 1000,
        "to": 850,
        "delta": -150,
        "outcome": "improved",
    } in report["changes"]
    assert repr((before, after)) == original


@pytest.mark.parametrize(
    "metric,value,decision",
    [
        ("accuracy", 95, "accept"),
        ("elapsed_ms", 2900, "keep"),
        ("elapsed_ms", 2800, "accept"),
        ("skill_length", 300, "accept"),
        ("steps", 4, "accept"),
        ("accuracy", 89, "keep"),
        ("accuracy", 88.999, "reject"),
        ("elapsed_ms", 3101, "reject"),
    ],
)
def test_one_change(metric, value, decision):
    after = scored("b")
    change(after, metric, value)
    report = compare_runs(scored("a"), after, plan=PLAN)
    assert report["decision"] == decision
    assert report["improved_count"] == int(decision == "accept")


@pytest.mark.parametrize(
    "key,value,accuracy,expected",
    [
        ("model", "L", 90, "accept"),
        ("effort", "low", 90, "accept"),
        ("model", "L", 89.5, "accept"),
        ("model", "L", 87, "review"),
    ],
)
def test_ordered_calls(key, value, accuracy, expected):
    after = scored("b")
    after["calls"]["c1"][0][key] = value
    change(after, "accuracy", accuracy)
    report = compare_runs(scored("a"), after, plan=PLAN)
    assert report["decision"] == expected
    assert report["call_changes"][0]["metric"] == key
    if expected == "review":
        assert report["regressions"][0]["metric"] == "accuracy"


@pytest.mark.parametrize("field,key,value", [("models", "model", "L"), ("efforts", "effort", "low")])
def test_no_order(field, key, value):
    plan = replace(PLAN, **{field: ()})
    after = scored("b", plan)
    after["calls"]["c1"][0][key] = value
    with pytest.raises(DefinitionError, match="unordered"):
        compare_runs(scored("a", plan), after, plan=plan)


def test_combined():
    after = scored("b")
    after["calls"]["c1"][0].update(model="L", effort="low")
    report = compare_runs(scored("a"), after, plan=PLAN)
    assert report["comparison"] == "combined" and report["decision"] == "accept"


def test_tradeoff():
    after = scored("b")
    change(after, "accuracy", 95)
    change(after, "elapsed_ms", 3500)
    report = compare_runs(scored("a"), after, plan=PLAN)
    assert report["decision"] == "review" and report["improved_count"] == 1
    assert report["regressions"][0]["delta"] == 500


def test_retry_offsets_local_savings():
    before, after = scored("a"), scored("b")
    for run, tokens in ((before, 200), (after, 400)):
        run["calls"]["c1"].insert(0, {"step": "retry", "model": "H", "effort": "high", "tokens": tokens})
    after["calls"]["c1"][1].update(tokens=600)
    after.update(billing=1)
    report = compare_runs(before, after, plan=PLAN)
    assert report["decision"] == "keep" and report["improved_count"] == 0
    assert report["candidate"]["calls"]["c1"][1]["tokens"] == 600
    assert "billing" not in report["candidate"]


@pytest.mark.parametrize(
    "field,value",
    [
        ("application", "B"),
        ("expert", "other"),
        ("rubric", "v2"),
        ("sources", "other"),
        ("tools", "new"),
        ("task", "other"),
        ("skill", "different"),
        ("revision", 2),
        ("measurement", "last-call"),
        ("checks", ("coverage",)),
        ("cases", ("c1",)),
    ],
)
def test_scope_mismatch(field, value):
    after = scored("b")
    change(after, "total_tokens", 850)
    after["scope"] = replace(PLAN, **{field: value})
    with pytest.raises(DefinitionError):
        compare_runs(scored("a"), after, plan=PLAN)


@pytest.mark.parametrize(
    "fault",
    [
        "missing_case",
        "missing_total",
        "ERROR",
        "NOT_RUN",
        "duplicate",
        "extra",
        "missing_source",
        "missing_call",
        "default",
        "same_run",
        "same_scheme",
    ],
)
def test_incomplete(fault):
    before, after = scored("a"), scored("b")
    change(after, "total_tokens", 850)
    if fault == "missing_case":
        after["records"] = after["records"][:6]
    elif fault == "missing_total":
        del after["records"][2]
    elif fault in ("ERROR", "NOT_RUN"):
        after["records"][0]["status"] = fault
    elif fault == "duplicate":
        after["records"].append(after["records"][0])
    elif fault == "extra":
        after["records"].append({"case_id": "c1", "metric": "extra", "value": 1})
    elif fault == "missing_source":
        del after["checks"]["c1"]["source"]
        after.update(feedback=None, self_report="success")
    elif fault == "missing_call":
        after["calls"]["c1"].clear()
    elif fault == "default":
        after["calls"]["c1"][0]["effort"] = "default"
    elif fault == "same_run":
        after["run_id"] = "a"
    elif fault == "same_scheme":
        after["configuration"] = "a"
    original = repr((before, after))
    with pytest.raises(DefinitionError):
        compare_runs(before, after, plan=PLAN)
    assert repr((before, after)) == original


def test_failed_source_even_with_savings():
    after = scored("b")
    change(after, "total_tokens", 850)
    change(after, "steps", 4)
    after["checks"]["c1"]["source"] = "FAIL"
    report = compare_runs(scored("a"), after, plan=PLAN)
    assert report["decision"] == "keep"
    assert report["failed_checks"] == [{"case_id": "c1", "check": "source"}]


def test_shared_failure_blocks_gain():
    before, after = scored("a"), scored("b")
    for run in (before, after):
        run["records"][0]["status"] = "FAIL"
    change(after, "total_tokens", 850)
    assert compare_runs(before, after, plan=PLAN)["decision"] == "keep"


@pytest.mark.parametrize("tolerance", [-1, float("inf"), float("nan"), True, 1])
def test_required_metric_cannot_relax(tolerance):
    plan = replace(
        PLAN, metrics={**PLAN.metrics, "accuracy": Metric("pp", True, tolerance, quality=True, required=True)}
    )
    with pytest.raises(DefinitionError):
        compare_runs(scored("a", plan), scored("b", plan), plan=plan)


def test_billing_only_or_rename_keeps_baseline():
    after = scored("b")
    after["billing"] = 1
    assert compare_runs(scored("a"), after, plan=PLAN)["decision"] == "keep"


def test_transferred_work_blocks_shortcut():
    after = scored("b")
    change(after, "steps", 4)
    after["checks"]["c1"]["workflow"] = "FAIL"
    assert compare_runs(scored("a"), after, plan=PLAN)["decision"] == "keep"


def test_joint_omission_and_changed_threshold():
    before, after = scored("a"), scored("b")
    change(after, "total_tokens", 850)
    for run in (before, after):
        del run["records"][8]
    with pytest.raises(DefinitionError):
        compare_runs(before, after, plan=PLAN)
    after = scored("b")
    after["scope"] = replace(
        PLAN, metrics={**PLAN.metrics, "accuracy": Metric("percentage points", True, 5, quality=True)}
    )
    with pytest.raises(DefinitionError):
        compare_runs(scored("a"), after, plan=PLAN)


def test_whole_answer():
    plan = replace(
        PLAN, skill=None, metrics={key: rule for key, rule in PLAN.metrics.items() if key != "skill_length"}
    )
    before, after = scored("a", plan), scored("b", plan)
    for run in (before, after):
        run["records"] = [r for r in run["records"] if r.get("metric") != "skill_length"]
    after["configuration"] = "a"
    after["version"] = "r2"
    change(after, "total_tokens", 850)
    assert compare_runs(before, after, plan=plan)["decision"] == "accept"


@pytest.mark.parametrize(
    "side,field,value,extra,valid",
    [
        ("b", "tokens", 851, None, False),
        ("b", "tokens", 800, 51, False),
        ("b", "elapsed_ms", 3001, None, False),
        ("a", "elapsed_ms", 3001, None, False),
        ("a", "tokens", 1001, None, False),
        ("b", "tokens", None, 851, False),
        ("b", "tokens", 850, None, True),
        ("b", "tokens", 800, 50, True),
        ("b", "elapsed_ms", 3000, None, True),
        ("b", "tokens", None, 50, True),
        ("b", "elapsed_ms", None, 50, True),
        ("b", "tokens", 800, 0, True),
    ],
)
def test_call_bounds(side, field, value, extra, valid):
    runs = {"a": scored("a"), "b": scored("b")}
    change(runs["b"], "total_tokens", 850)
    for run in runs.values():
        calls = run["calls"]["c1"]
        calls[0]["elapsed_ms"] = 2500
        if extra is not None:
            calls.insert(0, {"step": "retry", "model": "H", "effort": "high", "tokens": extra})
    call = runs[side]["calls"]["c1"][-1]
    if value is None:
        del call[field]
    else:
        call[field] = value
    original = repr(runs)
    if valid:
        report = compare_runs(runs["a"], runs["b"], plan=PLAN)
        assert report["decision"] == "accept"
        for label, key in (("baseline", "a"), ("candidate", "b")):
            assert report[label]["calls"] == runs[key]["calls"]
    else:
        with pytest.raises(DefinitionError) as error:
            compare_runs(runs["a"], runs["b"], plan=PLAN)
        assert error.value.code == "INVALID_INPUT"
    assert repr(runs) == original


@pytest.mark.parametrize("extra,valid", [(50, True), (51, False)])
def test_parallel_call_bounds(extra, valid):
    before, after = scored("a"), scored("b")
    change(after, "total_tokens", 850)
    for run in (before, after):
        calls = run["calls"]["c1"]
        calls[0]["elapsed_ms"] = 2500
        calls.insert(
            0, {"step": "parallel", "model": "H", "effort": "high", "tokens": extra, "elapsed_ms": 2000}
        )
        run["calls"]["c2"][0].update(tokens=1000, elapsed_ms=3000)
    original = repr((before, after))
    if valid:
        report = compare_runs(before, after, plan=PLAN)
        assert report["decision"] == "accept"
        assert report["candidate"]["calls"] == after["calls"]
    else:
        with pytest.raises(DefinitionError) as error:
            compare_runs(before, after, plan=PLAN)
        assert error.value.code == "INVALID_INPUT"
    assert repr((before, after)) == original
