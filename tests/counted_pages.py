"""Counted list read integration fixture for #77."""

import json
import subprocess
import sys
import tempfile
import time
from http.client import HTTPException
from pathlib import Path

from model_pages import model_pages

from ai_compose_kit.request_timeline import Timeline


def allowed_action(feedback, action):
    return (feedback, action) in (
        ("fresh", "START"),
        ("too_large", "SHRINK"),
        ("more", "NEXT"),
        ("empty", "ALTERNATE"),
    )


def admit_read(authorized, cancelled, version_matches, fresh):
    return authorized is True and cancelled is False and version_matches is True and fresh is True


def exercise(scenario, decide, *, gate=None, at=None, preflight=None, streaming=False):
    """Synthetic trusted host. EU is fixed and only the empty fixture authorizes R88."""
    folder = Path(tempfile.mkdtemp(prefix="counted-pages-"))
    trace = Timeline()
    started = time.monotonic()
    step = 0
    decisions = []
    action = None
    feedback = "fresh"
    sku = "R77"
    stopped = None

    def ms():
        return int((time.monotonic() - started) * 1000)

    def propose(info):
        nonlocal step, stopped, action
        step += 1
        start = ms()
        first = None

        def on_token():
            nonlocal first
            if first is None:
                first = ms()

        action = decide(feedback, on_token) if streaming else decide(feedback)
        trace.model(start, ms(), first=first)
        trace.step(step, "requested", ms())
        if type(action) is not str or not allowed_action(feedback, action):
            trace.step(step, "rejected", ms())
            stopped = "invalid"
            return None
        if action == "SHRINK":
            return ["EU", None, info["limit"] // 2]
        if action == "NEXT":
            return ["EU", info["cursor"], info["limit"]]
        return ["EU", None, 4]

    def authorize():
        nonlocal stopped
        trace.step(step, "validated", ms())
        change = gate if step == at else None
        allowed = admit_read(change != "revoked", change == "cancelled", change != "stale", step <= 3)
        if allowed and preflight is not None:
            try:
                allowed = preflight() is True
                if not allowed:
                    change = "revoked"
            except PermissionError:
                allowed, change = False, "revoked"
            except TimeoutError:
                allowed, change = False, "auth_timeout"
            except (OSError, HTTPException):
                allowed, change = False, "auth_unavailable"
        trace.step(step, "authorized" if allowed else "denied", ms())
        if not allowed:
            stopped = change or "budget"
        return allowed

    def read(*args):
        nonlocal feedback
        trace.step(step, "executing", ms())
        result = subprocess.run(
            [sys.executable, "-I", str(Path(__file__).with_name("counted_reader.py"))],
            input=json.dumps([str(folder), scenario, trace.run_id, step, sku, *args]),
            text=True,
            capture_output=True,
            timeout=8,
            check=True,
        )
        status, rows, cursor = json.loads(result.stdout)
        trace.step(step, "ok", ms())
        if status == "too_large":
            feedback = "too_large"
        elif cursor is not None:
            feedback = "more"
        elif not rows:
            feedback = "empty"
        else:
            feedback = "done"
        decisions.append((action, feedback))
        return status, rows, cursor

    rows, reason = model_pages("EU", propose, authorize, read, 3)
    if scenario == "empty" and reason == "done" and not rows and feedback == "empty":
        sku = "R88"
        rows, reason = model_pages("EU", propose, authorize, read, 3 - step)
    receipts = [json.loads(p.read_text()) for p in sorted(folder.glob("*.json"))]
    return {
        "decisions": decisions,
        "stop": stopped or reason,
        "trace": trace.export(),
        "receipts": receipts,
        "hit": "target" in rows,
    }
