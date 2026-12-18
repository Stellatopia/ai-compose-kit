"""Count started attempts separately from successful logical calls."""

from retry_record import valid


def reconcile(plan, attempts, deadline, cap):
    completed = started = retries = elapsed = last = 0
    attempt = 1
    stop = None
    total = len(plan["calls"])
    for row in attempts:
        if stop or completed >= total or not valid(row, completed + 1, attempt, last, deadline):
            return None
        _, _, allowed, start, last, outcome = row
        if not allowed:
            stop = "denied"
            continue
        started += 1
        elapsed += min(last, deadline) - start
        if attempt > 1:
            retries += 1
        if last >= deadline:
            stop = "timeout"
        elif outcome == "ok":
            completed += 1
            attempt = 1
        elif outcome == "transient":
            if attempt == cap:
                stop = "exhausted"
            else:
                attempt += 1
        else:
            stop = outcome
    if not stop and completed != total:
        return None
    return {
        "stop": stop or plan["stop"],
        "started": started,
        "completed": completed,
        "retries": retries,
        "elapsed": elapsed,
    }
