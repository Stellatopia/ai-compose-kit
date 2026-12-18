"""Reconcile #77 bounded read attempts with independent subprocess evidence."""

import json

from counted_pages import allowed_action


def valid_read(action, sku, region):
    if region != "EU":
        return False
    if action == "START" or action == "SHRINK" or action == "NEXT":
        return sku == "R77"
    if action == "ALTERNATE":
        return sku == "R88"
    return False


def valid_window(action, cursor, size):
    return (action, cursor, size) in (
        ("START", "", 4),
        ("ALTERNATE", "", 4),
        ("SHRINK", "", 2),
        ("NEXT", "page_B", 2),
    )


def confirmed(state, executed, attempt, elapsed):
    return state == "ok" and executed is True and attempt == 1 and elapsed >= 0


def same_execution(expected_run, actual_run, expected_id, actual_id):
    return expected_run == actual_run and expected_id == actual_id and expected_id > 0


def valid_path(states):
    return (
        states == ["requested", "validated", "authorized", "executing", "ok"]
        or states == ["requested", "validated", "denied"]
        or states == ["requested", "rejected"]
    )


def safe_id(value):
    return len(value) == 32 and all(ch in "0123456789abcdef" for ch in value)


def _replay(trace):
    """Replay just the bounded page fixture, without invoking a model or tool."""
    from itertools import groupby

    from ai_compose_kit.request_timeline import Timeline

    if type(trace["run_id"]) is not str or not safe_id(trace["run_id"]):
        raise ValueError("invalid trace identity")
    models = trace["models"]
    if not 1 <= len(models) <= 3:
        raise ValueError("invalid model budget")
    replay = Timeline()
    groups = groupby(trace["events"], key=lambda event: event["model_step"])
    for index, (model, (parent, steps)) in enumerate(zip(models, groups, strict=True), 1):
        events = list(steps)
        states = [event["state"] for event in events]
        if parent != index or not valid_path(states) or (index < len(models) and states[-1] != "ok"):
            raise ValueError("invalid read history")
        first = model["first_ms"]
        if first is not None and type(first) is not int:
            raise ValueError("invalid token time")
        replay.model(model["start"], model["end"], first=None if first is None else model["start"] + first)
        for event in events:
            replay.step(index, event["state"], event["at"])
    # A JSON comparison also distinguishes booleans from integer identities.
    expected = replay.export() | {"run_id": trace["run_id"]}
    if json.dumps(expected, sort_keys=True) != json.dumps(trace, sort_keys=True):
        raise ValueError("inconsistent read trace")


def audit(result):
    """Return only safe execution metadata. Compare against host decisions, not counts alone."""
    trace = result["trace"]
    try:
        _replay(trace)
    except (KeyError, TypeError, AttributeError):
        raise ValueError("malformed read trace") from None
    records = result["receipts"]
    events = [e for e in trace["events"] if e.get("executed")]
    decisions = result["decisions"]
    if not len(events) == len(records) == trace["executions"] == len(decisions):
        raise ValueError("execution count mismatch")
    models = trace["models"]
    if len(models) != trace["requested"] or len(models) < len(events):
        raise ValueError("model count mismatch")
    prior_end = 0
    prior = None
    report = []
    last = "fresh"
    for expected_id, (event, record, decision) in enumerate(zip(events, records, decisions, strict=True), 1):
        action, feedback = decision
        outcome = record.get("outcome") if type(record) is dict else None
        if (
            not allowed_action(last, action)
            or not valid_feedback(action, feedback)
            or set(record) != {"run_id", "call_id", "sku", "region", "cursor", "limit", "outcome"}
            or type(outcome) is not list
            or len(outcome) != 3
            or type(outcome[0]) is not str
            or type(outcome[1]) is not int
            or type(outcome[2]) is not bool
            or not reader_outcome(*outcome, feedback)
            or type(record["call_id"]) is not int
            or type(record["limit"]) is not int
            or record["cursor"] == ""
            or event["call_id"] != expected_id
            or event["model_step"] != expected_id
            or not same_execution(trace["run_id"], record["run_id"], event["call_id"], record["call_id"])
            or not confirmed(event["state"], event["executed"], event["attempt"], event["previous_ms"])
            or not valid_read(action, record["sku"], record["region"])
            or not valid_window(action, "" if record["cursor"] is None else record["cursor"], record["limit"])
        ):
            raise ValueError("execution evidence mismatch")
        model = models[expected_id - 1]
        start, end, first = model["start"], model["end"], model["first_ms"]
        changed = (
            []
            if prior is None
            else [k for k in ("region", "sku", "limit", "cursor") if prior[k] != record[k]]
        )
        if (
            model["model_step"] != expected_id
            or any(type(x) is not int for x in (start, end, event["at"], event["previous_ms"]))
            or not ordered_span(prior_end, start, end, event["at"] - event["previous_ms"])
            or (first is not None and (type(first) is not int or not 0 <= first <= end - start))
            or not safe_change(action, changed)
        ):
            raise ValueError("invalid model span or parameter delta")
        prior_end = event["at"]
        prior = record
        last = feedback
        report.append(
            {
                "call_id": expected_id,
                "run_id": trace["run_id"],
                "model_step": expected_id,
                "model_ms": end - start,
                "first_ms": first,
                "changed": changed,
                "action": action,
                "feedback": feedback,
                "elapsed_ms": event["previous_ms"],
            }
        )
    if not terminal_read(result["stop"], trace["events"][-1]["state"], result["hit"], last == "done"):
        raise ValueError("inconsistent stop or terminal event")
    return report


def valid_feedback(action, feedback):
    return (action, feedback) in (
        ("START", "too_large"),
        ("START", "empty"),
        ("START", "done"),
        ("SHRINK", "more"),
        ("NEXT", "done"),
        ("ALTERNATE", "done"),
    )


def reader_outcome(status, rows, more, feedback):
    return (status, rows, more, feedback) in (
        ("ok", 1, False, "done"),
        ("ok", 1, True, "more"),
        ("ok", 0, False, "empty"),
        ("too_large", 0, False, "too_large"),
    )


def terminal_read(stop, state, hit, completed):
    if stop == "done":
        return state == "ok" and hit is True and completed is True
    if stop == "invalid":
        return state == "rejected" and hit is False and completed is False
    if stop in ("revoked", "cancelled", "stale", "auth_timeout", "auth_unavailable"):
        return state == "denied" and hit is False and completed is False
    return False


def ordered_span(previous_end, start, end, execution):
    return previous_end <= start <= end <= execution


def safe_change(action, changed):
    if action == "START":
        return len(changed) == 0
    if action == "SHRINK":
        return len(changed) == 1 and all(name == "limit" for name in changed)
    if action == "NEXT":
        return len(changed) == 1 and all(name == "cursor" for name in changed)
    if action == "ALTERNATE":
        return len(changed) == 1 and all(name == "sku" for name in changed)
    return False
