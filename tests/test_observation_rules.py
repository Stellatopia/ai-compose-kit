from ai_compose_kit.observation_rules import allowed_step, valid_outcome


def test_lifecycle():
    assert allowed_step("requested", "validated")
    assert allowed_step("validated", "authorized")
    assert allowed_step("authorized", "executing")
    assert allowed_step("retry_wait", "validated")
    assert not allowed_step("requested", "executing")
    assert not allowed_step("retry_wait", "executing")
    assert not allowed_step("denied", "authorized")


def test_result():
    assert valid_outcome("rejected", False, False)
    assert valid_outcome("busy", True, True)
    assert valid_outcome("unknown", True, False)
    assert not valid_outcome("unknown", True, True)
    assert not valid_outcome("ok", False, False)
    assert not valid_outcome("denied", False, True)
