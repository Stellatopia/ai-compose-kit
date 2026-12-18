"""Adversarial examples independent of the frozen retry vectors."""


def run(solve):
    plan = {
        "region": "EU",
        "primary": "X",
        "alternate": None,
        "limit": 1,
        "budget": 2,
        "turns": [["START", True, "found", None]],
    }
    job = {"scenario": plan, "deadline": 8, "cap": 3, "attempts": []}
    failure = [1, 1, True, 1, 3, "transient"]
    retried = [1, 2, True, 4, 6, "transient"]

    def check(*rows):
        return solve(job | {"attempts": list(rows)})

    assert check(failure, retried, [1, 3, False, 7, 7, "revoked"]) == {
        "stop": "denied",
        "started": 2,
        "completed": 0,
        "retries": 1,
        "elapsed": 4,
    }
    assert check(failure, retried, [1, 3, True, 7, 9, "ok"])["elapsed"] == 5
    assert check(failure, retried, [1, 3, True, 8, 8, "ok"]) is None
    assert check(failure, retried, [1, 3, True, 5, 6, "ok"]) is None
    assert check([1, 1, True, 0, 0, {}]) is None
    assert check([1, 1, True, 0, 0, "fatal"])["stop"] == "fatal"
    assert check(failure, failure) is None
    assert check([1, 1, True, 0, 1, "ok"], retried) is None
    return 8
