"""Explicit, advisory evaluation of a proposed change to an application's defaults."""

import hashlib
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field

from ai_compose_kit.definition import parse_and_validate_bundle, validate_definition_id, validate_revision
from ai_compose_kit.errors import DefinitionError
from ai_compose_kit.regression import Plan, _validate_plan, compare_runs
from ai_compose_kit.run import BundleSource, validate_model_option


@dataclass(frozen=True)
class Target:
    revision: int
    configuration: str  # provider/model#effort


@dataclass(frozen=True)
class Side:
    target: Target
    digest: str
    bundle: bytes = field(repr=False)


@dataclass(frozen=True)
class Pair:
    plan: Plan
    current: Side
    candidate: Side


def _read(source: BundleSource, agent: str, target: Target) -> Side:
    revision = target.revision
    document, canonical = parse_and_validate_bundle(source.get_bundle(agent, revision))
    if (document["definition_id"], document["revision"]) != (agent, revision):
        raise DefinitionError("INVALID_INPUT", "wrong definition")
    return Side(target, hashlib.sha256(canonical).hexdigest(), canonical)


def _matches(plan: Plan, side: Side, run: Mapping) -> bool:
    if not isinstance(run, Mapping) or run.get("scope") != plan:
        return False
    target = side.target
    if (run.get("version"), run.get("configuration"), run.get("digest")) != (
        str(target.revision),
        target.configuration,
        side.digest,
    ):
        return False
    calls_by_case = run.get("calls")
    if not isinstance(calls_by_case, Mapping):
        return False
    model, _, effort = target.configuration.partition("#")
    return all(
        (call["model"], call["effort"]) == (model, effort)
        for calls in calls_by_case.values()
        for call in calls
    )


def submit(
    source: BundleSource,
    plan: Plan,
    current: Target,
    candidate: Target,
    evaluator: Callable[[Pair], tuple[Mapping, Mapping]] | None = None,
) -> dict:
    """Ask the independent evaluator once. Only a bound #115 report can recommend adoption."""
    _validate_plan(plan)
    agent = validate_definition_id(plan.expert)
    for target in (current, candidate):
        if type(target) is not Target:
            raise DefinitionError("INVALID_INPUT", "expected target")
        validate_revision(target.revision)
        if type(target.configuration) is not str:
            raise DefinitionError("INVALID_INPUT", "expected configuration")
        validate_model_option(target.configuration)
        if target.configuration.partition("#")[2] not in ("low", "high", "max"):
            raise DefinitionError("UNSUPPORTED_POLICY")
    before = _read(source, agent, current)
    if current.revision == candidate.revision:
        after = Side(candidate, before.digest, before.bundle)
    else:
        after = _read(source, agent, candidate)
    pair = Pair(plan, before, after)
    if current == candidate:
        return {"pair": pair, "decision": "keep"}
    unavailable = {"pair": pair, "decision": "unverified"}
    if evaluator is None:
        return unavailable
    try:
        receipt = evaluator(pair)
    except Exception:  # noqa: BLE001 - An external evaluator may fail with any provider exception.
        return unavailable
    try:
        old, new = receipt
        if not _matches(plan, before, old) or not _matches(plan, after, new):
            return unavailable
        report = compare_runs(old, new, plan=plan)
    except (DefinitionError, TypeError, ValueError, KeyError, OverflowError):
        return unavailable
    return {"pair": pair, **report}
