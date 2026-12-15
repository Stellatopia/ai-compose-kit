"""Reserve item A07: comparative regression over fixed recorded outcomes.

Literal oracle: specs/regression/fixtures/regression-v1.json.
"""

import copy
import json
from pathlib import Path

import pytest

from ai_compose_kit.errors import DefinitionError
from ai_compose_kit.regression import compare_runs, decide, validate_run

FIXTURE = Path(__file__).resolve().parents[1] / "specs" / "regression" / "fixtures"
DOCUMENT = json.loads((FIXTURE / "regression-v1.json").read_text(encoding="utf-8"))


def run(records, run_id, dataset=None):
    return {"run_id": run_id, "dataset": dataset or DOCUMENT["dataset"], "records": records}


def compare(document=DOCUMENT, **overrides):
    options = {"higher_is_better": document["higher_is_better"], "tolerance": document["tolerance"]}
    options.update(overrides)
    return compare_runs(
        run(document["baseline"], "baseline-1"),
        run(document["candidate"], "candidate-1"),
        **options,
    )


def test_literal_comparison():
    report = compare()
    assert report == DOCUMENT["expected"]
    assert decide(report) == "reject"


def test_clean_candidate_is_accepted():
    records = [
        {"case_id": "c1", "status": "PASS"},
        {"case_id": "c1", "metric": "m.accuracy", "value": 0.5},
    ]
    same = compare_runs(run(records, "a"), run(copy.deepcopy(records), "b"))
    assert same["regressed"] is False and same["regressions"] == []
    assert same["unchanged_count"] == 2 and decide(same) == "accept"


def test_direction_and_tolerance_control_numeric_regressions():
    baseline = run([{"case_id": "c1", "metric": "m.latency_ms", "value": 100}], "a")
    slower = run([{"case_id": "c1", "metric": "m.latency_ms", "value": 105}], "b")
    # Default direction is higher-is-better, so a higher latency counts as an improvement.
    assert compare_runs(baseline, slower)["regressed"] is False
    assert compare_runs(baseline, slower, higher_is_better={"m.latency_ms": False})["regressed"] is True
    # Within tolerance nothing changes, in either direction.
    assert compare_runs(baseline, slower, tolerance=5)["regressed"] is False
    assert compare_runs(baseline, slower, tolerance=4.99, higher_is_better={"m.latency_ms": False})[
        "regressed"
    ]


def test_missing_and_new_records():
    baseline = run([{"case_id": "c1", "status": "PASS"}, {"case_id": "c2", "status": "FAIL"}], "a")
    candidate = run([{"case_id": "c3", "status": "FAIL"}], "b")
    report = compare_runs(baseline, candidate)
    assert [entry["case_id"] for entry in report["missing_in_candidate"]] == ["c1", "c2"]
    assert [entry["case_id"] for entry in report["regressions"]] == ["c1"]
    assert [entry["case_id"] for entry in report["new_in_candidate"]] == ["c3"]
    assert decide(report) == "reject"


def test_both_failing_is_neither_fixed_nor_regressed():
    report = compare_runs(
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
        compare_runs(run(good, "a"), run(good, "a"))
    with pytest.raises(DefinitionError):
        compare_runs(run(good, "a"), run(good, "b", dataset={"dataset_id": "other", "revision": 1}))
    with pytest.raises(DefinitionError):
        compare_runs(run(good, "a"), run(good, "b"), tolerance=-1)
    with pytest.raises(DefinitionError):
        compare_runs(run(good, "a"), run(good, "b"), tolerance=float("inf"))


def test_inputs_are_not_mutated():
    baseline, candidate = run(DOCUMENT["baseline"], "a"), run(DOCUMENT["candidate"], "b")
    before = copy.deepcopy(baseline), copy.deepcopy(candidate)
    compare_runs(baseline, candidate, higher_is_better=DOCUMENT["higher_is_better"], tolerance=0.01)
    assert (baseline, candidate) == before
