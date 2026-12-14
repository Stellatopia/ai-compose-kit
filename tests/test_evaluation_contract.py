"""Evaluation protected baseline candidate (Work Package V).

Every oracle is literal and fixed from the fixture file and the test design. The seams
raise ``NotImplementedError`` carrying a named marker, so before implementation every
``test_v*`` case is a behavior Red, never an import or fixture error. Outcomes are
supplied literally; nothing here is evidence of native runtime execution.
"""

import copy
import hashlib
import json
import re
from pathlib import Path

import pytest

from ai_compose_kit import evaluation
from ai_compose_kit.errors import DefinitionError

FIXTURE = json.loads(
    (Path(__file__).resolve().parents[1] / "specs" / "evaluation" / "fixtures" / "evaluation.json").read_text(
        encoding="utf-8"
    )
)
DATASET, EVALUATOR = FIXTURE["dataset"], FIXTURE["evaluator"]
BASELINE, CANDIDATE = FIXTURE["baseline_outcomes"], FIXTURE["candidate_outcomes"]
DIGEST_A, DIGEST_B = "a" * 64, "b" * 64
CANARY = "GT-CANARY-7781"


def evaluate(outcomes=None, *, dataset=None, evaluator=None, digest=DIGEST_A):
    return evaluation.evaluate(
        dataset if dataset is not None else DATASET,
        evaluator if evaluator is not None else EVALUATOR,
        list(BASELINE if outcomes is None else outcomes),
        definition_digest=digest,
    )


def code_of(callable_, code):
    with pytest.raises(DefinitionError) as raised:
        callable_()
    assert raised.value.code == code


def dataset_digest(dataset):
    canonical = json.dumps(dataset, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


# --- oracle guards (Green) -------------------------------------------------


def test_oracle_fixture_baseline_is_literal():
    """The fixture itself: c3 differs from its expectation only by a trailing space."""
    outcomes = {item["case_id"]: item for item in BASELINE}
    assert outcomes["c3"]["output"] == DATASET["cases"][2]["expected"] + " "
    assert [item["expected"] for item in DATASET["cases"]][3] == CANARY


def test_oracle_seams_are_named_rejecting_seams():
    marker = re.escape(evaluation.NOT_IMPLEMENTED)
    with pytest.raises(NotImplementedError, match=marker):
        evaluation.prepare_inputs(DATASET)
    with pytest.raises(NotImplementedError, match=marker):
        evaluate()
    with pytest.raises(NotImplementedError, match=marker):
        evaluation.compare({}, {})
    with pytest.raises(NotImplementedError, match=marker):
        evaluation.canonical_json({})


# --- V-04 literal evaluation ----------------------------------------------


def test_v04_baseline_matches_literal_fixture():
    out = evaluate()
    assert [case["status"] for case in out["cases"]] == FIXTURE["expected"]["baseline"]["cases"]
    assert out["summary"] == FIXTURE["expected"]["baseline"]["summary"]
    assert [case["case_id"] for case in out["cases"]] == ["c1", "c2", "c3", "c4"]


def test_v04_candidate_matches_literal_fixture():
    out = evaluate(CANDIDATE)
    assert [case["status"] for case in out["cases"]] == FIXTURE["expected"]["candidate"]["cases"]
    assert out["summary"] == FIXTURE["expected"]["candidate"]["summary"]


def test_v04_result_envelope_is_closed():
    out = evaluate()
    assert set(out) == {
        "dataset_id",
        "dataset_revision",
        "dataset_digest",
        "evaluator",
        "definition_digest",
        "cases",
        "summary",
    }
    assert out["dataset_id"] == "tech-review-001" and out["dataset_revision"] == 1
    assert out["evaluator"] == {"id": "exact-match", "revision": 1}
    assert out["definition_digest"] == DIGEST_A
    assert out["dataset_digest"] == dataset_digest(DATASET)
    assert set(out["summary"]) == evaluation.SUMMARY_FIELDS
    assert all(set(case) == {"case_id", "status", "reason"} for case in out["cases"])


def test_v04_literal_reasons():
    out = evaluate()
    assert [case["reason"] for case in out["cases"]] == [None, None, "MISMATCH", "OUTCOME_ERROR"]


def test_v04_equality_is_literal_no_trim():
    trimmed = [{**BASELINE[2], "output": "DONE"}, *BASELINE[:2], BASELINE[3]]
    out = evaluate(trimmed)
    assert [case["status"] for case in out["cases"][:3]] == ["PASS", "PASS", "PASS"]


def test_v04_not_run_is_retained_in_the_denominator():
    out = evaluate(BASELINE[:3])  # no outcome for c4
    assert out["cases"][3]["status"] == "NOT_RUN" and out["cases"][3]["reason"] == "NOT_RUN"
    assert out["summary"] == {
        "pass_count": 2,
        "fail_count": 1,
        "error_count": 0,
        "not_run_count": 1,
        "total": 4,
        "pass_rate": 0.5,
        "coverage": 0.75,
    }  # total is the dataset size: failures and missing runs are never dropped


def test_v04_rerun_of_supplied_results_is_deterministic():
    first, second = evaluate(), evaluate()
    assert first == second
    assert evaluation.canonical_json(first) == evaluation.canonical_json(second)


def test_v04_canonical_json_shape():
    text = evaluation.canonical_json({"b": 1, "a": {"é": [1, 2]}})
    assert text == '{"a":{"é":[1,2]},"b":1}\n'


def test_v04_dataset_was_not_mutated():
    before = copy.deepcopy(DATASET)
    evaluate()
    assert DATASET == before


# --- V-03 projection: ground truth never enters the input -----------------


def test_v03_inputs_carry_only_case_id_and_input():
    inputs = evaluation.prepare_inputs(DATASET)
    assert inputs == [{"case_id": case["case_id"], "input": case["input"]} for case in DATASET["cases"]]
    assert CANARY not in json.dumps(inputs)
    assert all(set(item) == {"case_id", "input"} for item in inputs)


def test_v03_ground_truth_canary_differs_from_the_input_that_requests_it():
    """The canary is expected output only; its input names the word, never the marker."""
    assert CANARY not in DATASET["cases"][3]["input"] and DATASET["cases"][3]["expected"] == CANARY


# --- V-01/V-02/V-03 invalid, duplicate, unknown ---------------------------


@pytest.mark.parametrize(
    "label, mutate",
    [
        ("empty_cases", lambda d: {**d, "cases": []}),
        ("duplicate_case", lambda d: {**d, "cases": [*d["cases"][:3], d["cases"][0]]}),
        (
            "missing_expected",
            lambda d: {**d, "cases": [{k: v for k, v in d["cases"][0].items() if k != "expected"}]},
        ),
        ("unknown_field", lambda d: {**d, "authorized": False}),
        ("owner_field", lambda d: {**d, "owner": "x"}),
        ("revision_zero", lambda d: {**d, "revision": 0}),
        ("revision_bool", lambda d: {**d, "revision": True}),
        ("revision_float", lambda d: {**d, "revision": 1.0}),
        ("blank_id", lambda d: {**d, "dataset_id": " "}),
    ],
)
def test_v01_invalid_dataset_is_rejected_by_every_entry(label, mutate):
    bad = mutate(DATASET)
    code_of(lambda: evaluation.prepare_inputs(bad), "INVALID_INPUT")
    code_of(lambda: evaluate(dataset=bad), "INVALID_INPUT")


@pytest.mark.parametrize(
    "label, evaluator",
    [("llm_judge", {"id": "llm-judge", "revision": 1}), ("semantic", {"id": "semantic", "revision": 1})],
)
def test_v02_unsupported_evaluator_is_unsupported_policy(label, evaluator):
    code_of(lambda: evaluate(evaluator=evaluator), "UNSUPPORTED_POLICY")


@pytest.mark.parametrize(
    "label, evaluator",
    [
        ("revision_two", {"id": "exact-match", "revision": 2}),
        ("revision_bool", {"id": "exact-match", "revision": True}),
        ("unknown_field", {"id": "exact-match", "revision": 1, "trim": True}),
        ("missing_revision", {"id": "exact-match"}),
    ],
)
def test_v02_malformed_evaluator_is_invalid_input(label, evaluator):
    code_of(lambda: evaluate(evaluator=evaluator), "INVALID_INPUT")


@pytest.mark.parametrize(
    "label, outcomes",
    [
        ("unknown_case", [*BASELINE, {"case_id": "c9", "status": "ok", "output": "x", "error": None}]),
        ("repeated_case", [*BASELINE, BASELINE[0]]),
        (
            "ok_without_output",
            [*BASELINE[:3], {"case_id": "c4", "status": "ok", "output": None, "error": None}],
        ),
        (
            "error_without_error",
            [*BASELINE[:3], {"case_id": "c4", "status": "error", "output": None, "error": None}],
        ),
        (
            "error_with_output",
            [*BASELINE[:3], {"case_id": "c4", "status": "error", "output": "x", "error": "RUN_FAILED"}],
        ),
        (
            "unknown_field",
            [*BASELINE[:3], {"case_id": "c4", "status": "ok", "output": "x", "error": None, "score": 1}],
        ),
        ("status_done", [*BASELINE[:3], {"case_id": "c4", "status": "done", "output": "x", "error": None}]),
    ],
)
def test_v03_invalid_outcomes_are_rejected(label, outcomes):
    code_of(lambda: evaluate(outcomes), "INVALID_INPUT")


# --- V-05 comparison -------------------------------------------------------


def test_v05_compare_baseline_and_candidate():
    report = evaluation.compare(evaluate(BASELINE), evaluate(CANDIDATE, digest=DIGEST_B))
    assert report == {
        "dataset_id": "tech-review-001",
        "dataset_revision": 1,
        "evaluator": {"id": "exact-match", "revision": 1},
        "baseline_definition_digest": DIGEST_A,
        "candidate_definition_digest": DIGEST_B,
        "baseline_pass_rate": 0.5,
        "candidate_pass_rate": 0.75,
        "delta": 0.25,
    }


def test_v05_compare_of_a_result_with_itself_is_zero():
    report = evaluation.compare(evaluate(), evaluate())
    assert report["delta"] == 0.0


@pytest.mark.parametrize(
    "label, mutate",
    [
        ("other_revision", lambda r: {**r, "dataset_revision": 2}),
        ("other_content", lambda r: {**r, "dataset_digest": "0" * 64}),
        ("other_evaluator", lambda r: {**r, "evaluator": {"id": "exact-match", "revision": 2}}),
        ("other_cases", lambda r: {**r, "cases": r["cases"][:3]}),
    ],
)
def test_v05_incomparable_results_are_rejected_not_reported_as_uplift(label, mutate):
    code_of(lambda: evaluation.compare(evaluate(), mutate(evaluate(CANDIDATE))), "INVALID_INPUT")
