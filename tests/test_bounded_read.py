"""#77 Compare independent attempt evidence, including cancellation while in flight."""

import json
from concurrent.futures import ThreadPoolExecutor

import pytest
from bounded_read import Read


def verify(result, stop, attempts):
    trace = result["trace"]
    assert result["stop"] == stop
    assert result["hit"] is (stop == "ok")
    assert trace["executions"] == len(result["receipts"]) == attempts
    assert result["receipts"] == [[trace["run_id"], 1, n] for n in range(1, attempts + 1)]
    assert "private-record" not in json.dumps(result)


def test_busy_retry_and_replay():
    job = Read(["busy", "ok"])
    result = job.run()
    verify(result, "ok", 2)
    assert result["trace"]["backoff_ms"] >= 5
    with pytest.raises(RuntimeError):
        job.run()
    other = Read(["ok"]).run()
    verify(other, "ok", 1)
    assert other["trace"]["run_id"] != result["trace"]["run_id"]


@pytest.mark.parametrize(
    "outcomes,stop,count",
    [
        (["busy", "busy", "ok"], "budget", 2),
        (["failed", "ok"], "failed", 1),
        (["unknown", "ok"], "unknown", 1),
    ],
)
def test_stop(outcomes, stop, count):
    result = Read(outcomes).run()
    verify(result, stop, count)
    assert result["trace"]["tool_ms"] >= 10


@pytest.mark.parametrize("size", [True, 0, 3, 1.5, "2", None])
def test_invalid_limit(size):
    verify(Read(["ok"]).run(limit=size), "invalid", 0)


def test_refresh_and_deny():
    grants = iter([True, False])
    verify(Read(["busy", "ok"]).run(permit=lambda: next(grants)), "denied", 1)


def test_cancel_during_read():
    job = Read(["slow", "ok"])
    with ThreadPoolExecutor(max_workers=1) as workers:
        future = workers.submit(job.run)
        assert job.started.wait(5)
        with pytest.raises(RuntimeError):
            job.run()
        job.cancel.set()
        result = future.result(timeout=5)
    verify(result, "cancelled", 1)
    assert result["trace"]["events"][-1]["state"] == "unknown"


def test_pre_cancel():
    job = Read(["ok"])
    job.cancel.set()
    verify(job.run(), "cancelled", 0)
