"""Context assembly and session memory protected baseline candidate (Work Package E).

Every oracle is literal and independently fixed from the fixture file and the test
design. The seams raise ``NotImplementedError`` carrying a named marker, so before
implementation every case is a behavior Red, never an import or fixture error.
"""

import json
import re
from pathlib import Path

import pytest

from ai_compose_kit import context, memory
from ai_compose_kit.errors import DefinitionError

FIXTURE = json.loads(
    (
        Path(__file__).resolve().parents[1] / "specs" / "context-memory" / "fixtures" / "context-memory.json"
    ).read_text(encoding="utf-8")
)
ITEMS = FIXTURE["items"]
A, B, C = ITEMS
ALLOWED = [tuple(FIXTURE["sources"][key]) for key in ("A", "B", "C")]


def assemble(items=None, *, authorized=ALLOWED, budget=7, unit="utf8_bytes"):
    return context.assemble_context(
        list(ITEMS if items is None else items), authorized_sources=authorized, budget=budget, unit=unit
    )


def code_of(callable_, code):
    with pytest.raises(DefinitionError) as raised:
        callable_()
    assert raised.value.code == code
    assert "PRIVATE" not in str(raised.value)  # stable code only; no item text in a message


# --- oracle guards (Green) -------------------------------------------------


def test_oracle_fixture_sizes_are_exact_utf8_bytes():
    assert {key: len(item["text"].encode("utf-8")) for key, item in zip("ABC", ITEMS)} == FIXTURE[
        "sizes_utf8_bytes"
    ]
    assert B["text"].encode("utf-8") == "四x".encode() and len(B["text"]) == 2  # bytes differ from codepoints


def test_oracle_seams_are_named_rejecting_seams():
    with pytest.raises(NotImplementedError, match=re.escape(context.NOT_IMPLEMENTED)):
        context.assemble_context([], authorized_sources=[], budget=0)
    with pytest.raises(NotImplementedError, match=re.escape(memory.NOT_IMPLEMENTED)):
        memory.SessionMemory(1, 1, 1, lambda: 0.0)


# --- C-03 selection: literal prefix oracles -------------------------------


@pytest.mark.parametrize("label", ["budget_7", "budget_9", "budget_5", "budget_2", "budget_0"])
def test_c03_prefix_selection_matches_literal_fixture(label):
    budget = int(label.split("_")[1])
    expected = FIXTURE["expected"][label]
    out = assemble(budget=budget)
    assert [item["id"] for item in out["selected"]] == expected["selected"]
    assert out["dropped"] == expected["dropped"]
    assert out["used"] == expected["used"]
    assert out["budget"] == budget and out["unit"] == "utf8_bytes"


def test_c03_budget_7_selects_a_and_b_drops_c():
    out = assemble(budget=7)
    assert [item["id"] for item in out["selected"]] == ["A", "B"]
    assert out["used"] == 7 and out["dropped"] == [{"id": "C", "reason": "BUDGET"}]


def test_c03_first_eligible_item_oversize_stops_prefix_and_drops_all():
    out = assemble(budget=2)
    assert out["selected"] == [] and out["used"] == 0
    assert out["dropped"] == [{"id": key, "reason": "BUDGET"} for key in "ABC"]


def test_c03_bytes_are_counted_not_codepoints():
    """B is 4 UTF-8 bytes but 2 codepoints: budget 5 takes only A (3), not A+B."""
    out = assemble(budget=5)
    assert [item["id"] for item in out["selected"]] == ["A"] and out["used"] == 3
    assert out["dropped"] == [{"id": "B", "reason": "BUDGET"}, {"id": "C", "reason": "BUDGET"}]


def test_c03_exact_boundary_is_selected_and_nothing_dropped():
    out = assemble(budget=9)
    assert [item["id"] for item in out["selected"]] == ["A", "B", "C"]
    assert out["used"] == 9 and out["dropped"] == []


def test_c03_unauthorized_item_is_skipped_and_its_text_never_exposed():
    unauthorized = FIXTURE["unauthorized_item"]
    out = assemble([unauthorized, A, unauthorized, B], budget=7)
    assert [item["id"] for item in out["selected"]] == ["A", "B"]
    assert out["dropped"] == [{"id": "U", "reason": "UNAUTHORIZED"}, {"id": "U", "reason": "UNAUTHORIZED"}]
    assert "PRIVATE-UNAUTHORIZED-TEXT" not in json.dumps(out)
    assert unauthorized["source_ref"]["source_id"] not in json.dumps(out["selected"])


def test_c03_unauthorized_after_overrun_is_budget():
    """Once the prefix stopped, every later item is BUDGET; nothing is re-evaluated for authority."""
    unauthorized = FIXTURE["unauthorized_item"]
    out = assemble([A, B, unauthorized], budget=7)
    assert out["dropped"] == [{"id": "U", "reason": "BUDGET"}]


def test_c03_selected_items_preserve_identity_order_and_source_version():
    out = assemble(budget=9)
    assert out["selected"] == [A, B, C]  # returned exactly as supplied: version 2 stays 2
    assert (
        out["selected"][1]["source_ref"]["version"] == 2
        and out["selected"][1]["source_ref"]["locator"] == "L2-L4"
    )


def test_c03_empty_items_with_zero_budget():
    out = assemble([], budget=0)
    assert out == {"selected": [], "dropped": [], "used": 0, "budget": 0, "unit": "utf8_bytes"}


def test_c03_input_items_are_not_mutated():
    before = json.dumps(ITEMS, sort_keys=True)
    assemble(budget=4)
    assert json.dumps(ITEMS, sort_keys=True) == before


# --- C-01/C-02 invalid input and unsupported unit -------------------------


@pytest.mark.parametrize(
    "label, budget", [("bool", True), ("negative", -1), ("float", 7.0), ("string", "7"), ("none", None)]
)
def test_c02_invalid_budget_is_invalid_input(label, budget):
    code_of(lambda: assemble(budget=budget), "INVALID_INPUT")


@pytest.mark.parametrize("label, unit", [("non_string", None), ("bool", True)])
def test_c02_unit_of_wrong_type_is_invalid_input(label, unit):
    code_of(lambda: assemble(unit=unit), "INVALID_INPUT")


@pytest.mark.parametrize(
    "label, unit",
    [("tokens", "tokens"), ("estimated_tokens", "estimated_tokens"), ("blank", ""), ("upper", "UTF8_BYTES")],
)
def test_c02_unsupported_unit_fails_closed_as_unsupported_policy(label, unit):
    """No tokenizer is supported for a hard budget; an estimate is never enforcement."""
    code_of(lambda: assemble(unit=unit), "UNSUPPORTED_POLICY")


def _with(item, **patch):
    return {**item, **patch}


@pytest.mark.parametrize(
    "label, items",
    [
        ("duplicate_id", [A, _with(B, id="A")]),
        ("blank_id", [_with(A, id="")]),
        ("missing_text", [{k: v for k, v in A.items() if k != "text"}]),
        ("text_not_string", [_with(A, text=3)]),
        ("unknown_field", [_with(A, weight=1)]),
        ("missing_scope", [{k: v for k, v in A.items() if k != "scope"}]),
        ("blank_scope", [_with(A, scope=" ")]),
        ("source_missing_version", [_with(A, source_ref={"owner_system": "o", "source_id": "s"})]),
        ("source_version_zero", [_with(A, source_ref={**A["source_ref"], "version": 0})]),
        ("source_version_bool", [_with(A, source_ref={**A["source_ref"], "version": True})]),
        ("source_blank_id", [_with(A, source_ref={**A["source_ref"], "source_id": ""})]),
        ("source_blank_owner", [_with(A, source_ref={**A["source_ref"], "owner_system": ""})]),
        ("source_unknown_field", [_with(A, source_ref={**A["source_ref"], "url": "x"})]),
        ("item_not_object", ["A"]),
        ("items_not_list", {"id": "A"}),
    ],
)
def test_c01_malformed_items_are_invalid_input(label, items):
    code_of(lambda: assemble(items), "INVALID_INPUT")


def test_c01_source_with_blank_owner_is_invalid_even_when_allowlisted():
    code_of(
        lambda: assemble(
            [_with(A, source_ref={**A["source_ref"], "owner_system": ""})], authorized=[("", "src-a", 1)]
        ),
        "INVALID_INPUT",
    )


def test_c01_source_version_mismatch_is_unauthorized_not_rewritten():
    """Version 1 of src-b is not version 2: the item is skipped, never downgraded to fit."""
    out = assemble([B], authorized=[("lore-library", "src-b", 1)], budget=9)
    assert out["selected"] == [] and out["dropped"] == [{"id": "B", "reason": "UNAUTHORIZED"}]


def test_c01_empty_allowlist_authorizes_nothing():
    out = assemble(budget=9, authorized=[])
    assert out["selected"] == [] and out["used"] == 0
    assert out["dropped"] == [{"id": key, "reason": "UNAUTHORIZED"} for key in "ABC"]


# --- M session memory ------------------------------------------------------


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
