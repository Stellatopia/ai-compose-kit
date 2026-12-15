"""AI-F56 comparative regression over fixed recorded outcomes.

Reserve item A07. Two recorded runs of the *same* dataset revision are compared
case by case and metric by metric. A record is either a status
(``PASS``/``FAIL``/``ERROR``/``NOT_RUN``) or a finite numeric metric value. The
runner reports what regressed, what was fixed, what is missing from the
candidate and what is new, and turns that into an accept or reject decision.
It never evaluates an output and never calls a model: the records are fixed
inputs produced elsewhere.
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from typing import Any

from ai_compose_kit.errors import DefinitionError

STATUSES = ("PASS", "FAIL", "ERROR", "NOT_RUN")
RUN_FIELDS = frozenset({"run_id", "dataset", "records"})
DATASET_FIELDS = frozenset({"dataset_id", "revision"})
STATUS_RECORD_FIELDS = frozenset({"case_id", "status"})
METRIC_RECORD_FIELDS = frozenset({"case_id", "metric", "value"})
MAX_RECORDS = 100000


def _invalid(message: str) -> DefinitionError:
    return DefinitionError("INVALID_INPUT", message)


def _record_key(record: Mapping[str, Any]) -> tuple[str, str]:
    return record["case_id"], record.get("metric", "")


def validate_run(run: object) -> dict[str, Any]:
    """Validate one recorded run and return a frozen deep copy."""
    if not isinstance(run, Mapping) or frozenset(run.keys()) != RUN_FIELDS:
        raise _invalid("run must have exactly run_id, dataset and records")
    dataset = run["dataset"]
    if not isinstance(run["run_id"], str) or not run["run_id"]:
        raise _invalid("run_id must be a non-empty string")
    if not isinstance(dataset, Mapping) or frozenset(dataset.keys()) != DATASET_FIELDS:
        raise _invalid("dataset must have exactly dataset_id and revision")
    if not isinstance(dataset["dataset_id"], str) or not dataset["dataset_id"]:
        raise _invalid("dataset_id must be a non-empty string")
    if type(dataset["revision"]) is not int or dataset["revision"] < 1:
        raise _invalid("dataset revision must be a positive integer")
    records = run["records"]
    if not isinstance(records, list) or len(records) > MAX_RECORDS:
        raise _invalid("records must be an array")
    seen: set[tuple[str, str]] = set()
    for record in records:
        if not isinstance(record, Mapping):
            raise _invalid("record must be an object")
        if not isinstance(record["case_id"], str) or not record["case_id"]:
            raise _invalid("case_id must be a non-empty string")
        if frozenset(record.keys()) == STATUS_RECORD_FIELDS:
            if record["status"] not in STATUSES:
                raise _invalid("invalid status")
        elif frozenset(record.keys()) == METRIC_RECORD_FIELDS:
            value = record["value"]
            if not isinstance(record["metric"], str) or not record["metric"]:
                raise _invalid("metric must be a non-empty string")
            if type(value) not in (int, float) or not math.isfinite(value):
                raise _invalid("metric value must be a finite number")
        else:
            raise _invalid("record must be a status or a metric record")
        key = _record_key(record)
        if key in seen:
            raise _invalid("duplicate record for a case")
        seen.add(key)
    return {
        "run_id": run["run_id"],
        "dataset": {"dataset_id": dataset["dataset_id"], "revision": dataset["revision"]},
        "records": [dict(record) for record in records],
    }


def compare_runs(
    baseline: object,
    candidate: object,
    *,
    higher_is_better: Mapping[str, bool] | None = None,
    tolerance: float = 0.0,
) -> dict[str, Any]:
    """Compare two recorded runs of one dataset revision.

    Status pairs: a candidate ``PASS`` over a non-pass baseline is *fixed*; a
    baseline ``PASS`` that is no longer ``PASS`` (or is missing) is *regressed*.
    Numeric pairs: the signed delta ``candidate - baseline`` is regressed when
    it moves against the metric direction by more than ``tolerance``. Records
    only in the baseline are *missing in the candidate* (a regression when the
    baseline passed or had a value); records only in the candidate are *new*.
    """
    if type(tolerance) not in (int, float) or not math.isfinite(tolerance) or tolerance < 0:
        raise _invalid("tolerance must be a finite non-negative number")
    directions = higher_is_better or {}
    before = validate_run(baseline)
    after = validate_run(candidate)
    if before["dataset"] != after["dataset"]:
        raise _invalid("runs must record the same dataset revision")
    if before["run_id"] == after["run_id"]:
        raise _invalid("baseline and candidate must be different runs")
    old = {_record_key(r): r for r in before["records"]}
    new = {_record_key(r): r for r in after["records"]}

    fixed: list[dict[str, Any]] = []
    regressions: list[dict[str, Any]] = []
    missing: list[dict[str, Any]] = []
    added: list[dict[str, Any]] = []
    unchanged = 0
    improved = 0
    for key in sorted(old.keys() | new.keys()):
        case_id, metric = key
        base, cand = old.get(key), new.get(key)
        if base is None:
            added.append({"case_id": case_id, "metric": metric or None})
            continue
        if cand is None:
            entry = {"case_id": case_id, "metric": metric or None}
            missing.append(entry)
            if base.get("status") == "PASS" or "value" in base:
                regressions.append(entry)
            continue
        if metric == "":
            was, now = base["status"], cand["status"]
            if was == now:
                unchanged += 1
            elif now == "PASS":
                fixed.append({"case_id": case_id})
            elif was == "PASS":
                regressions.append({"case_id": case_id, "from": was, "to": now})
            else:
                unchanged += 1  # both failing: neither fixed nor regressed
            continue
        delta = cand["value"] - base["value"]
        better = directions.get(metric, True)
        entry = {"case_id": case_id, "metric": metric, "delta": delta}
        if abs(delta) <= tolerance:
            unchanged += 1
        elif (delta > 0) == better:
            improved += 1
        else:
            regressions.append(entry)

    return {
        "dataset": before["dataset"],
        "baseline_run_id": before["run_id"],
        "candidate_run_id": after["run_id"],
        "regressed": bool(regressions),
        "fixed": fixed,
        "regressions": regressions,
        "missing_in_candidate": missing,
        "new_in_candidate": added,
        "improved_count": improved,
        "unchanged_count": unchanged,
    }


def decide(report: Mapping[str, Any]) -> str:
    """``accept`` when nothing regressed, otherwise ``reject``."""
    return "reject" if report["regressed"] else "accept"
