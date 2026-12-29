"""Session memory contract and #114 fixed-clock cases."""

import subprocess
import sys

import pytest

from ai_compose_kit import memory
from ai_compose_kit.errors import DefinitionError


def code_of(callable_, code):
    with pytest.raises(DefinitionError) as raised:
        callable_()
    assert raised.value.code == code
    assert "PRIVATE" not in str(raised.value)  # stable code only; no item text in a message


class Clock:
    def __init__(self):
        self.now = 100.0

    def __call__(self):
        return self.now


X_A = ("app", "owner-x", "session-a")
X_B = ("app", "owner-x", "session-b")
Y_A = ("app", "owner-y", "session-a")
OTHER_APP = ("other-app", "owner-x", "session-a")


def turn(turn_id, text="hello", role="user"):
    return {"turn_id": turn_id, "role": role, "text": text}


def opened(max_turns=10, max_bytes=1024, ttl_s=60):
    clock = Clock()
    store = memory.SessionMemory(max_turns, max_bytes, ttl_s, clock)
    store.open(X_A)
    return store, clock


def test_m01_append_and_list_in_order():
    store, _ = opened()
    store.append(X_A, turn("t1"))
    store.append(X_A, turn("t2", "second"))
    assert [item["turn_id"] for item in store.list(X_A)] == ["t1", "t2"]
    assert store.list(X_A)[1]["text"] == "second"


@pytest.mark.parametrize("label, scope", [("owner_y", Y_A), ("session_b", X_B), ("other_app", OTHER_APP)])
def test_m03_foreign_scope_cannot_list_append_or_delete(label, scope):
    store, _ = opened()
    store.append(X_A, turn("t1"))
    code_of(lambda: store.list(scope), "UNAUTHORIZED")
    code_of(lambda: store.append(scope, turn("t2")), "UNAUTHORIZED")
    code_of(lambda: store.delete(scope, "t1"), "UNAUTHORIZED")
    assert [item["turn_id"] for item in store.list(X_A)] == ["t1"]  # nothing was added or removed


def test_m03_close_denies_retrieval_and_further_append():
    store, _ = opened()
    store.append(X_A, turn("t1"))
    store.close(X_A)
    code_of(lambda: store.list(X_A), "UNAUTHORIZED")
    code_of(lambda: store.append(X_A, turn("t2")), "UNAUTHORIZED")
    code_of(lambda: store.delete(X_A, "t1"), "UNAUTHORIZED")


def test_m03_closed_session_is_indistinguishable_from_foreign_one():
    """The refusal carries one code for closed and for foreign scopes alike."""
    store, _ = opened()
    store.close(X_A)
    for scope in (X_A, Y_A, ("app", "owner-x", "never-opened")):
        with pytest.raises(DefinitionError) as raised:
            store.list(scope)
        assert raised.value.code == "UNAUTHORIZED" and str(raised.value) == "UNAUTHORIZED"


def test_m01_expiry_is_fixed_at_ttl_and_denies_retrieval():
    store, clock = opened(ttl_s=60)
    store.append(X_A, turn("t1"))
    clock.now = 159.999
    assert [item["turn_id"] for item in store.list(X_A)] == ["t1"]
    clock.now = 160.0  # >= ttl_s after open: expired
    code_of(lambda: store.list(X_A), "UNAUTHORIZED")
    code_of(lambda: store.append(X_A, turn("t2")), "UNAUTHORIZED")


def test_m01_append_does_not_refresh_expiry():
    store, clock = opened(ttl_s=60)
    store.append(X_A, turn("t1"))
    clock.now = 150.0
    store.append(X_A, turn("t2"))  # activity at t+50 does not move the fixed expiry
    assert len(store.list(X_A)) == 2
    clock.now = 160.0
    code_of(lambda: store.list(X_A), "UNAUTHORIZED")


def test_m01_memory_requires_explicit_open():
    clock = Clock()
    store = memory.SessionMemory(10, 1024, 60, clock)
    code_of(lambda: store.list(X_A), "UNAUTHORIZED")
    code_of(lambda: store.append(X_A, turn("t1")), "UNAUTHORIZED")
    code_of(lambda: store.delete(X_A, "t1"), "UNAUTHORIZED")


def test_m02_duplicate_open_is_invalid_input():
    store, _ = opened()
    code_of(lambda: store.open(X_A), "INVALID_INPUT")


def test_m02_expired_session_can_be_opened_again_as_new():
    store, clock = opened(ttl_s=60)
    store.append(X_A, turn("t1"))
    clock.now = 160.0
    store.open(X_A)  # the old one expired: this is a new, empty session
    assert store.list(X_A) == []


def test_m02_duplicate_turn_id_is_invalid_input():
    store, _ = opened()
    store.append(X_A, turn("t1"))
    code_of(lambda: store.append(X_A, turn("t1", "other")), "INVALID_INPUT")
    assert len(store.list(X_A)) == 1 and store.list(X_A)[0]["text"] == "hello"


@pytest.mark.parametrize(
    "label, bad",
    [
        ("unknown_field", {"turn_id": "t", "role": "user", "text": "x", "weight": 1}),
        ("missing_text", {"turn_id": "t", "role": "user"}),
        ("blank_id", {"turn_id": "", "role": "user", "text": "x"}),
        ("id_not_string", {"turn_id": 1, "role": "user", "text": "x"}),
    ],
)
def test_m02_malformed_turn_is_invalid_input(label, bad):
    store, _ = opened()
    code_of(lambda: store.append(X_A, bad), "INVALID_INPUT")
    assert store.list(X_A) == []


def test_m03_turn_count_is_bounded_and_nothing_is_stored_over_the_bound():
    store, _ = opened(max_turns=2)
    store.append(X_A, turn("t1"))
    store.append(X_A, turn("t2"))
    code_of(lambda: store.append(X_A, turn("t3")), "INVALID_INPUT")
    assert [item["turn_id"] for item in store.list(X_A)] == ["t1", "t2"]


def test_m03_byte_bound_counts_utf8_bytes():
    """'四' is 3 bytes: 1023 + 4 exceeds 1024 while 1023 + 1 fits."""
    store, _ = opened(max_bytes=1024)
    store.append(X_A, turn("t1", "x" * 1023))
    code_of(lambda: store.append(X_A, turn("t2", "四x")), "INVALID_INPUT")
    assert [item["turn_id"] for item in store.list(X_A)] == ["t1"]


@pytest.mark.parametrize(
    "label, args",
    [
        ("turns_bool", (True, 1, 1)),
        ("turns_negative", (-1, 1, 1)),
        ("turns_float", (1.0, 1, 1)),
        ("bytes_negative", (1, -1, 1)),
        ("ttl_negative", (1, 1, -1)),
        ("ttl_float", (1, 1, 1.5)),
    ],
)
def test_m03_invalid_bounds_are_invalid_input(label, args):
    code_of(lambda: memory.SessionMemory(*args, Clock()), "INVALID_INPUT")


def test_m02_delete_removes_exactly_that_turn():
    store, _ = opened()
    store.append(X_A, turn("t1"))
    store.append(X_A, turn("t2"))
    store.delete(X_A, "t1")
    assert [item["turn_id"] for item in store.list(X_A)] == ["t2"]
    store.append(X_A, turn("t1", "again"))  # the id is free again
    assert [item["turn_id"] for item in store.list(X_A)] == ["t2", "t1"]


def test_m02_delete_of_unknown_turn_is_invalid_input():
    store, _ = opened()
    code_of(lambda: store.delete(X_A, "nope"), "INVALID_INPUT")


def test_m01_no_cross_session_leak_between_sessions_of_one_owner():
    store, _ = opened()
    store.open(X_B)
    store.append(X_A, turn("t1", "for a"))
    store.append(X_B, turn("t1", "for b"))  # ids are scoped per session
    assert [item["text"] for item in store.list(X_A)] == ["for a"]
    assert [item["text"] for item in store.list(X_B)] == ["for b"]


DEMO = ("demo", "A", "s")
ALPHA = {"turn_id": "t1", "role": "user", "text": "alpha"}


@pytest.fixture
def short_session():
    clock = Clock()
    clock.now = 0
    return memory.SessionMemory(2, 16, 10, clock), clock


def test_114_lifecycle(short_session):
    store, clock = short_session
    store.open(DEMO)
    store.append(DEMO, turn("t1", "alpha"))
    clock.now = 9
    assert store.list(DEMO) == [ALPHA]
    store.delete(DEMO, "t1")
    assert store.list(DEMO) == []
    store.close(DEMO)
    code_of(lambda: store.list(DEMO), "UNAUTHORIZED")


@pytest.mark.parametrize("foreign", [("demo", "B", "s"), ("demo", "A", "other")])
def test_114_scope_and_fixed_expiry(short_session, foreign):
    store, clock = short_session
    store.open(DEMO)
    store.append(DEMO, turn("t1", "alpha"))
    clock.now = 9
    code_of(lambda: store.list(foreign), "UNAUTHORIZED")
    assert store.list(DEMO) == [ALPHA]
    clock.now = 10
    code_of(lambda: store.list(DEMO), "UNAUTHORIZED")
    code_of(lambda: store.list(foreign), "UNAUTHORIZED")
    code_of(lambda: store.append(foreign, turn("t2")), "UNAUTHORIZED")
    store.open(foreign)
    assert store.list(foreign) == []


def test_114_byte_limit_preserves_original(short_session):
    store, _ = short_session
    store.open(DEMO)
    store.append(DEMO, turn("t1", "alpha"))
    code_of(lambda: store.append(DEMO, turn("t2", "123456789012")), "INVALID_INPUT")
    assert store.list(DEMO) == [ALPHA]
    store.append(DEMO, turn("t2", "12345678901"))
    assert store.list(DEMO) == [ALPHA, turn("t2", "12345678901")]


def test_114_applications_expire_independently(short_session):
    store, clock = short_session
    app_a = ("appA", "u", "s")
    app_b = ("appB", "u", "s")
    store.open(app_a)
    store.append(app_a, turn("t1", "alpha"))
    clock.now = 9
    assert store.list(app_a) == [ALPHA]
    code_of(lambda: store.list(app_b), "UNAUTHORIZED")
    assert store.list(app_a) == [ALPHA]
    store.open(app_b)
    store.append(app_b, turn("t1", "beta"))
    clock.now = 10
    code_of(lambda: store.list(app_a), "UNAUTHORIZED")
    assert store.list(app_b) == [{"turn_id": "t1", "role": "user", "text": "beta"}]
    store.open(app_a)
    assert store.list(app_a) == []


def test_114_fresh_process_cannot_recover_turn(short_session):
    store, _ = short_session
    store.open(DEMO)
    store.append(DEMO, turn("t1", "alpha"))
    child = subprocess.run(
        [
            sys.executable,
            "-c",
            """
from ai_compose_kit.errors import DefinitionError
from ai_compose_kit.memory import SessionMemory

store = SessionMemory(2, 16, 10, lambda: 0)
scope = ("demo", "A", "s")
try:
    store.list(scope)
except DefinitionError as error:
    assert error.code == "UNAUTHORIZED"
else:
    raise AssertionError("unexpected session")
store.open(scope)
assert store.list(scope) == []
""",
        ],
        capture_output=True,
        timeout=10,
        check=True,
    )
    assert child.stdout == child.stderr == b""
    assert store.list(DEMO) == [ALPHA]
