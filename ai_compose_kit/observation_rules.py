def allowed_step(previous, current):
    return (previous, current) in (
        ("requested", "validated"),
        ("requested", "rejected"),
        ("validated", "authorized"),
        ("validated", "denied"),
        ("authorized", "executing"),
        ("executing", "ok"),
        ("executing", "busy"),
        ("executing", "failed"),
        ("executing", "unknown"),
        ("busy", "retry_wait"),
        ("retry_wait", "validated"),
    )


def valid_outcome(status, executed, retryable):
    if status == "rejected" or status == "denied":
        return executed is False and retryable is False
    if status == "ok" or status == "failed" or status == "unknown":
        return executed is True and retryable is False
    if status == "busy":
        return executed is True and retryable is True
    return False
