"""Offline comparison of independently scored runs under one evaluator-owned plan."""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass
from decimal import Decimal
from types import MappingProxyType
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
    """Copy the original status and metric envelope for validation."""
    if not isinstance(run, Mapping) or frozenset(run.keys()) != RUN_FIELDS:
        raise _invalid("run must have exactly run_id, dataset and records")
    dataset = run["dataset"]
    if not _text(run["run_id"]):
        raise _invalid("run_id must be a non-empty string")
    if not isinstance(dataset, Mapping) or frozenset(dataset.keys()) != DATASET_FIELDS:
        raise _invalid("dataset must have exactly dataset_id and revision")
    if not _text(dataset["dataset_id"]):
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
        if not _text(record.get("case_id")):
            raise _invalid("case_id must be a non-empty string")
        if frozenset(record.keys()) == STATUS_RECORD_FIELDS:
            if record["status"] not in STATUSES:
                raise _invalid("invalid status")
        elif frozenset(record.keys()) == METRIC_RECORD_FIELDS:
            value = record["value"]
            if not _text(record["metric"]):
                raise _invalid("metric must be a non-empty string")
            if not _finite(value):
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


def _differences(
    baseline: object,
    candidate: object,
    *,
    metrics: Mapping[str, Metric],
) -> dict[str, Any]:
    """Pair records for diagnostics, including incomplete historical samples."""
    if any(not _finite(rule.tolerance) or rule.tolerance < 0 for rule in metrics.values()):
        raise _invalid("invalid tolerance")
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
    changes = []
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
        rule = metrics[metric]
        delta = Decimal(str(cand["value"])) - Decimal(str(base["value"]))
        better = rule.higher_is_better
        tolerance = Decimal(str(rule.tolerance))
        entry = {"case_id": case_id, "metric": metric, "delta": float(delta)}
        changes.append({**entry, "unit": rule.unit, "from": base["value"], "to": cand["value"]})
        if abs(delta) <= tolerance:
            changes[-1]["outcome"] = "equal"
            unchanged += 1
        elif (delta > 0) == better:
            changes[-1]["outcome"] = "improved"
            improved += 1
        else:
            changes[-1]["outcome"] = "regressed"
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
        "changes": changes,
        "unchanged_count": unchanged,
    }


def _text(value: object) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _finite(value: object) -> bool:
    return type(value) in (int, float) and abs(value) <= 1e308 and math.isfinite(value)


@dataclass(frozen=True)
class Metric:
    unit: str
    higher_is_better: bool
    tolerance: float
    quality: bool = False
    required: bool = False


@dataclass(frozen=True)
class Plan:
    expert: str
    application: str
    task: str
    dataset_id: str
    revision: int
    rubric: str
    sources: str
    tools: str
    measurement: str
    cases: tuple[str, ...]
    checks: tuple[str, ...]
    metrics: Mapping[str, Metric]
    skill: str | None = None
    models: tuple[str, ...] = ()
    efforts: tuple[str, ...] = ()

    def __post_init__(self):
        if isinstance(self.metrics, Mapping):
            object.__setattr__(self, "metrics", MappingProxyType(dict(self.metrics)))


def _names(names: tuple[str, ...]) -> bool:
    return type(names) is tuple and all(map(_text, names)) and len(set(names)) == len(names)


def _validate_plan(plan: Plan) -> None:
    if not isinstance(plan, Plan):
        raise _invalid("missing plan")
    scope = (
        plan.expert,
        plan.application,
        plan.task,
        plan.dataset_id,
        plan.rubric,
        plan.sources,
        plan.tools,
        plan.measurement,
    )
    if not all(map(_text, scope)):
        raise _invalid("missing evaluation scope")
    if plan.measurement != "request-to-answer:all-calls-tools-retries":
        raise _invalid("unknown measurement scope")
    if type(plan.revision) is not int or plan.revision < 1 or not plan.cases or not plan.checks:
        raise _invalid("missing revision, cases or checks")
    if not all(map(_names, (plan.cases, plan.checks, plan.models, plan.efforts))):
        raise _invalid("invalid cases, checks or ordering")
    if "source" not in plan.checks or "workflow" not in plan.checks:
        raise _invalid("missing source or workflow check")
    if not isinstance(plan.metrics, Mapping):
        raise _invalid("missing metric rules")
    for name, rule in plan.metrics.items():
        if not _text(name) or not isinstance(rule, Metric) or not _text(rule.unit):
            raise _invalid("invalid metric")
        if any(type(flag) is not bool for flag in (rule.higher_is_better, rule.quality, rule.required)):
            raise _invalid("invalid metric flags")
        if not _finite(rule.tolerance) or rule.tolerance < 0 or (rule.required and rule.tolerance):
            raise _invalid("invalid tolerance")
    if not any(rule.quality for rule in plan.metrics.values()):
        raise _invalid("missing quality metric")
    for name, unit in (("total_tokens", "tokens"), ("elapsed_ms", "ms"), ("steps", "steps")):
        rule = plan.metrics.get(name)
        if not rule or rule.unit != unit or rule.higher_is_better or rule.quality:
            raise _invalid("invalid workflow metric")
    if plan.skill is not None:
        rule = plan.metrics.get("skill_length")
        if not _text(plan.skill) or not rule or rule.higher_is_better or rule.quality:
            raise _invalid("invalid skill measurement")
    elif "skill_length" in plan.metrics:
        raise _invalid("missing skill")


def _evidence(run: Mapping, plan: Plan) -> None:
    _validate_plan(run.get("scope"))
    if run.get("scope") != plan or run.get("dataset") != {
        "dataset_id": plan.dataset_id,
        "revision": plan.revision,
    }:
        raise _invalid("incomparable scope")
    if not _text(run.get("version")) or not _text(run.get("configuration")):
        raise _invalid("missing version or configuration")
    for field in ("checks", "calls"):
        if not isinstance(run.get(field), Mapping) or run[field].keys() != set(plan.cases):
            raise _invalid("incomplete case evidence")
    for case in plan.cases:
        checks = run["checks"][case]
        if not isinstance(checks, Mapping) or checks.keys() != set(plan.checks):
            raise _invalid("missing required check")
        if any(value not in ("PASS", "FAIL") for value in checks.values()):
            raise _invalid("unchecked process")
        calls = run["calls"][case]
        if not isinstance(calls, list) or not calls:
            raise _invalid("missing calls")
        for call in calls:
            if not isinstance(call, Mapping) or not all(
                _text(call.get(k)) for k in ("step", "model", "effort")
            ):
                raise _invalid("missing actual call settings")
            if call["effort"].strip().lower() == "default":
                raise _invalid("unresolved effort")
            for key in ("tokens", "elapsed_ms"):
                if key in call and (not _finite(call[key]) or call[key] < 0):
                    raise _invalid("invalid local measurement")


def _compare_calls(plan: Plan, before: list, after: list) -> list[dict]:
    changes = []
    for old, new in zip(before, after, strict=True):
        if old["step"] != new["step"]:
            raise _invalid("unmatched calls")
        for key, order in (("model", plan.models), ("effort", plan.efforts)):
            if old[key] == new[key]:
                continue
            if old[key] not in order or new[key] not in order:
                raise _invalid("unordered settings")
            changes.append(
                {
                    "step": old["step"],
                    "metric": key,
                    "from": old[key],
                    "to": new[key],
                    "improved": order.index(new[key]) < order.index(old[key]),
                }
            )
    return changes


def decide(report: Mapping[str, Any]) -> str:
    if report.get("blocked", True):
        return "reject" if report["regressed"] else "keep"
    if report["regressed"]:
        return "review" if report.get("improved_count") or report.get("fixed") else "reject"
    return "accept" if report["improved_count"] or report["fixed"] else "keep"


def compare_runs(baseline: Mapping, candidate: Mapping, *, plan: Plan) -> dict[str, Any]:
    """Return an advisory report or raise INVALID_INPUT before deciding."""
    _validate_plan(plan)
    expected = {(case, metric) for case in plan.cases for metric in ("", *plan.metrics)}
    records = []
    for run in (baseline, candidate):
        if not isinstance(run, Mapping):
            raise _invalid("invalid run")
        envelope = validate_run({k: run.get(k) for k in RUN_FIELDS})
        _evidence(run, plan)
        indexed = {_record_key(r): r for r in envelope["records"]}
        if indexed.keys() != expected:
            raise _invalid("incomplete or unexpected records")
        for record in envelope["records"]:
            if record.get("status") in ("ERROR", "NOT_RUN"):
                raise _invalid("incomplete outcome")
            if record.get("metric") in ("total_tokens", "elapsed_ms", "steps", "skill_length"):
                if record["metric"] in ("total_tokens", "steps") and type(record["value"]) is not int:
                    raise _invalid("expected count")
                if record["value"] < 0:
                    raise _invalid("negative measurement")
        for case, calls in run["calls"].items():
            total = indexed[case, "total_tokens"]["value"]
            known = sum(Decimal(str(call["tokens"])) for call in calls if "tokens" in call)
            if known > total:
                raise _invalid("known call tokens exceed workflow total")
            elapsed = indexed[case, "elapsed_ms"]["value"]
            if any(call["elapsed_ms"] > elapsed for call in calls if "elapsed_ms" in call):
                raise _invalid("call duration exceeds workflow elapsed time")
        records.append(envelope)
    if all(baseline[key] == candidate[key] for key in ("version", "configuration")):
        raise _invalid("identical schemes")
    report = _differences(*records, metrics=plan.metrics)
    report.update(scope=plan, blocked=False, call_changes=[], failed_checks=[])
    for label, run in (("baseline", baseline), ("candidate", candidate)):
        report[label] = {
            "version": run["version"],
            "configuration": run["configuration"],
            "checks": {case: dict(run["checks"][case]) for case in plan.cases},
            "calls": {
                case: [
                    {k: call[k] for k in ("step", "model", "effort", "tokens", "elapsed_ms") if k in call}
                    for call in run["calls"][case]
                ]
                for case in plan.cases
            },
        }
    for case in plan.cases:
        old, new = baseline["calls"][case], candidate["calls"][case]
        if len(old) != len(new):
            raise _invalid("unmatched calls")
        for change in _compare_calls(plan, old, new):
            entry = {"case_id": case, **change}
            report["call_changes"].append(entry)
            if change["improved"]:
                report["improved_count"] += 1
            else:
                report["regressions"].append(entry)
        for check in plan.checks:
            if candidate["checks"][case][check] != "PASS":
                report["failed_checks"].append({"case_id": case, "check": check})
    report["blocked"] = bool(report["failed_checks"]) or any(
        r.get("status") == "FAIL" for r in records[1]["records"]
    )
    report["regressed"] = bool(report["regressions"])
    report["decision"] = decide(report)
    dimensions = {change["metric"] for change in report["call_changes"]}
    dimensions.update(
        change["metric"]
        for change in report["changes"]
        if change["metric"] in ("skill_length", "steps") and change["delta"]
    )
    report["comparison"] = "combined" if len(dimensions) > 1 else "paired"
    return report
