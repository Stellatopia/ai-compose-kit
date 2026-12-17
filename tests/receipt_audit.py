"""Reconcile #77 bounded read attempts with independent subprocess evidence."""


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


def audit(result):
    """Return only safe execution metadata. Compare against host decisions, not counts alone."""
    trace = result["trace"]
    records = result["receipts"]
    events = [e for e in trace["events"] if e.get("executed")]
    decisions = result["decisions"]
    if not len(events) == len(records) == trace["executions"] == len(decisions):
        raise ValueError("execution count mismatch")
    report = []
    for expected_id, (event, record, decision) in enumerate(zip(events, records, decisions, strict=True), 1):
        action, feedback = decision
        if (
            set(record) != {"run_id", "call_id", "sku", "region", "cursor", "limit"}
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
        report.append(
            {
                "call_id": expected_id,
                "action": action,
                "feedback": feedback,
                "elapsed_ms": event["previous_ms"],
            }
        )
    return report
