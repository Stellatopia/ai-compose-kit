"""Independent checks for the sanitized run summary (AI #77).

run(solve) feeds synthetic host inputs to ``solve`` and asserts exact
outputs, rejections and input immutability. Pure: no I/O, nothing runs at
import and diagnostics never echo inputs.
"""

_DONE = [[1, 1, 1, True]]


def _event(call_id, action, feedback, changed, model_ms=5, first_ms=2, elapsed_ms=3, run_id="synth"):
    return {
        "run_id": run_id,
        "call_id": call_id,
        "model_step": call_id,
        "model_ms": model_ms,
        "first_ms": first_ms,
        "changed": changed,
        "action": action,
        "feedback": feedback,
        "elapsed_ms": elapsed_ms,
    }


def _run(calls, registry, reason, run="synth"):
    return {"run": run, "calls": calls, "registry": registry, "reason": reason}


def _alternate():
    return _run(
        [
            _event(1, "START", "empty", [], model_ms=4, first_ms=1, elapsed_ms=5),
            _event(2, "ALTERNATE", "done", ["sku"], first_ms=None),
        ],
        [[1, 1, 1, True], [2, 1, 1, True]],
        "done",
    )


def run(solve):
    """Assert the named success and failure cases; return the assertion count."""
    checks = []

    def expect(label, actual, wanted):
        if actual != wanted:
            raise AssertionError(label)
        checks.append(label)

    expect(
        "revoked before first call",
        solve(_run([], [[1, 1, 1, False]], "revoked")),
        {"stop": "revoked", "executions": 0, "model_ms": 0, "tool_ms": 0, "steps": []},
    )
    expect(
        "stale version before first call",
        solve(_run([], [[1, 1, 2, False]], "stale")),
        {"stop": "stale", "executions": 0, "model_ms": 0, "tool_ms": 0, "steps": []},
    )
    expect(
        "auth unavailable before first call",
        solve(_run([], [], "auth_unavailable")),
        {"stop": "auth_unavailable", "executions": 0, "model_ms": 0, "tool_ms": 0, "steps": []},
    )
    expect(
        "alternate search",
        solve(_alternate()),
        {
            "stop": "done",
            "executions": 2,
            "model_ms": 9,
            "tool_ms": 8,
            "steps": [[1, None, 1, [], "empty"], [2, 1, None, ["sku"], "done"]],
        },
    )
    expect(
        "shrink",
        solve(
            _run(
                [_event(1, "START", "too_large", []), _event(2, "SHRINK", "done", ["limit"])],
                [[1, 1, 1, True], [2, 1, 1, True]],
                "done",
            )
        ),
        {
            "stop": "done",
            "executions": 2,
            "model_ms": 10,
            "tool_ms": 6,
            "steps": [[1, None, 2, [], "too_large"], [2, 1, 2, ["limit"], "done"]],
        },
    )
    expect(
        "second page",
        solve(
            _run(
                [_event(1, "START", "more", []), _event(2, "NEXT", "done", ["limit", "cursor"])],
                [[1, 1, 1, True], [2, 1, 1, True]],
                "done",
            )
        ),
        {
            "stop": "done",
            "executions": 2,
            "model_ms": 10,
            "tool_ms": 6,
            "steps": [[1, None, 2, [], "more"], [2, 1, 2, ["limit", "cursor"], "done"]],
        },
    )
    expect(
        "revoked after first call",
        solve(_run([_event(1, "START", "too_large", [])], [[1, 1, 1, True], [2, 1, 1, False]], "revoked")),
        {
            "stop": "revoked",
            "executions": 1,
            "model_ms": 5,
            "tool_ms": 3,
            "steps": [[1, None, 2, [], "too_large"]],
        },
    )
    expect(
        "three calls",
        solve(
            _run(
                [
                    _event(1, "START", "too_large", []),
                    _event(2, "SHRINK", "empty", ["limit"]),
                    _event(3, "ALTERNATE", "done", ["sku", "limit"]),
                ],
                [[1, 1, 1, True], [2, 1, 1, True], [3, 1, 1, True]],
                "done",
            )
        ),
        {
            "stop": "done",
            "executions": 3,
            "model_ms": 15,
            "tool_ms": 9,
            "steps": [
                [1, None, 2, [], "too_large"],
                [2, 1, 2, ["limit"], "empty"],
                [3, 2, 2, ["sku", "limit"], "done"],
            ],
        },
    )
    missing = _event(1, "START", "done", [])
    del missing["model_step"]
    for label, event in (
        ("malformed event: missing key", missing),
        ("malformed event: wrong changed list", _event(1, "START", "done", ["limit"])),
        ("cross-run replay", _event(1, "START", "done", [], run_id="other")),
    ):
        expect(label, solve(_run([event], _DONE, "done")), None)
    expect(
        "implausible repeated action",
        solve(
            _run(
                [_event(1, "START", "too_large", []), _event(2, "START", "done", [])],
                [[1, 1, 1, True], [2, 1, 1, True]],
                "done",
            )
        ),
        None,
    )
    expect("unobserved execution", solve(_run([], _DONE, "done")), None)
    expect(
        "done without final done feedback", solve(_run([_event(1, "START", "more", [])], _DONE, "done")), None
    )
    original = _alternate()
    expect("input immutability", solve(original) is not None and original == _alternate(), True)
    return len(checks)
