"""#77 Isolated synthetic read. Independent child records entry before awaiting cancellation."""

import json
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path


def can_retry(outcome, remaining, cancelled):
    return outcome == "busy" and remaining is True and cancelled is False


def valid_request(region, sku, limit):
    return region == "EU" and sku in ("R77", "R88") and limit in (1, 2, 4)


def _worker(folder, run_id, attempt, outcome):
    token = [run_id, 1, int(attempt)]
    with (folder / f"{attempt}.json").open("x") as output:
        json.dump(token, output)
    if outcome == "slow":
        until = time.monotonic() + 3
        while not (folder / "cancel").exists() and time.monotonic() < until:
            time.sleep(0.005)
        return
    time.sleep(0.015)
    if outcome != "unknown":
        print(json.dumps([outcome, "private-record"]))


class Read:
    """Single synthetic call with at most two attempts. A fresh job has its own directory."""

    def __init__(self, outcomes):
        self._outcomes = iter(outcomes)
        self._once = threading.Lock()
        self.started = threading.Event()
        self.cancel = threading.Event()

    def _invoke(self, folder, run_id, attempt):
        outcome = next(self._outcomes)
        if outcome not in ("ok", "failed", "busy", "slow", "unknown"):
            raise ValueError("invalid fixture")
        with subprocess.Popen(
            [sys.executable, "-I", "-B", __file__, str(folder), run_id, str(attempt), outcome],
            stdout=subprocess.PIPE,
            text=True,
        ) as process:
            while process.poll() is None:
                if (folder / f"{attempt}.json").exists():
                    self.started.set()
                if self.cancel.is_set():
                    (folder / "cancel").touch()
                    break
                time.sleep(0.002)
            raw, _ = process.communicate(timeout=5)
        if process.returncode or not raw:
            return "unknown"
        return json.loads(raw)[0]

    def run(self, *, region="EU", sku="R77", limit=2, permit=lambda: True):
        from ai_compose_kit.request_timeline import Timeline

        if not self._once.acquire(blocking=False):
            raise RuntimeError("request already used")
        folder = Path(tempfile.mkdtemp(prefix="bounded-read-"))
        trace = Timeline(max_attempts=2)
        start = time.monotonic_ns()

        def step(state):
            trace.step(1, state, (time.monotonic_ns() - start) // 1_000_000)

        def finish(stop):
            return {
                "stop": stop,
                "hit": stop == "ok",
                "trace": trace.export(),
                "receipts": [json.loads(p.read_text()) for p in sorted(folder.glob("*.json"))],
            }

        trace.model(0, 0)
        step("requested")
        if (
            type(region) is not str
            or type(sku) is not str
            or type(limit) is not int
            or not valid_request(region, sku, limit)
        ):
            step("rejected")
            return finish("invalid")
        for attempt in (1, 2):
            step("validated")
            if self.cancel.is_set() or permit() is not True or self.cancel.is_set():
                step("denied")
                return finish("cancelled" if self.cancel.is_set() else "denied")
            step("authorized")
            step("executing")
            outcome = self._invoke(folder, trace.run_id, attempt)
            step(outcome)
            if not can_retry(outcome, attempt == 1, self.cancel.is_set()):
                if self.cancel.is_set():
                    return finish("cancelled")
                return finish("budget" if outcome == "busy" else outcome)
            step("retry_wait")
            self.cancel.wait(0.008)
        raise AssertionError("budget exceeded")


if __name__ == "__main__":
    _worker(Path(sys.argv[1]), *sys.argv[2:])
