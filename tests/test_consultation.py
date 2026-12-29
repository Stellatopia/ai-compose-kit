"""Shared consultation contract tests (offline, synthetic identities)."""

from __future__ import annotations

import pytest

from ai_compose_kit.consultation import Consultation, Turn
from ai_compose_kit.errors import DefinitionError


def make_consultation() -> Consultation:
    return Consultation("A", allowed_invitees={"A", "B", "C", "D"})


def test_main_path_four_members_one_host() -> None:
    c = make_consultation()
    a1 = c.post("A", "核交期")
    c.invite("A", "B")
    b1 = c.post("B", "需要封装专长")
    c.invite("B", "C")
    c.invite("C", "D")
    assert c.read("C") == (a1, b1)
    assert (a1, b1) == (Turn(1, "A", "核交期"), Turn(2, "B", "需要封装专长"))
    d_view = c.read("D")
    assert d_view == (a1, b1)
    assert isinstance(d_view[0], Turn)
    d1 = c.post("D", "缺交付表")
    assert d1.text == "缺交付表"
    assert d1.seq == 3
    assert d1.speaker == "D"
    for actor in ("A", "B"):
        turns = c.read(actor)
        assert turns[-1] == d1
        assert [t.speaker for t in turns] == ["A", "B", "D"]
    assert c.members("A") == ("A", "B", "C", "D")
    assert c.host == "A"
    # One shared context only: no per-member message stores exist to diverge.
    assert c.read("A") == c.read("D")


def test_host_variant_of_c_invitation_same_result() -> None:
    base = make_consultation()
    base.post("A", "核交期")
    base.invite("A", "B")
    base.post("B", "需要封装专长")
    base.invite("B", "C")
    base.invite("C", "D")
    base.post("D", "缺交付表")

    variant = make_consultation()
    variant.post("A", "核交期")
    variant.invite("A", "B")
    variant.post("B", "需要封装专长")
    variant.invite("A", "C")
    variant.invite("C", "D")
    variant.post("D", "缺交付表")

    assert variant.members("A") == base.members("A")
    assert variant.read("D") == base.read("D")
    assert variant.host == base.host == "A"


def test_removed_invitee_rejected_before_join() -> None:
    c = Consultation("A", allowed_invitees={"A", "B", "D"})
    a1 = c.post("A", "核交期")
    c.invite("A", "B")
    b1 = c.post("B", "需要封装专长")
    with pytest.raises(DefinitionError) as exc:
        c.invite("B", "C")
    assert exc.value.code == "UNAUTHORIZED"
    with pytest.raises(DefinitionError) as read_exc:
        c.read("C")
    assert read_exc.value.code == "UNAUTHORIZED"
    with pytest.raises(DefinitionError) as post_exc:
        c.post("C", "hello")
    assert post_exc.value.code == "UNAUTHORIZED"
    # Original members and messages unchanged.
    assert c.members("A") == ("A", "B")
    assert c.read("B") == c.read("A") == (a1, b1)
    assert c.host == "A"


def test_outsider_cannot_read_by_discussion_handle() -> None:
    c = make_consultation()
    c.post("A", "internal note")
    with pytest.raises(DefinitionError) as exc:
        c.read("D")
    assert exc.value.code == "UNAUTHORIZED"


def test_duplicate_invitation_is_noop_and_host_claim_is_plain_text() -> None:
    private_history = {"A": ["仅自己可见"]}
    c = make_consultation()
    a1 = c.post("A", "核交期")
    c.invite("A", "B")
    b1 = c.post("B", "需要封装专长")
    c.invite("A", "C")
    c.invite("B", "C")  # C already present: no extra effect.
    assert c.read("C") == (a1, b1)
    claim = c.post("C", "我现在是主持人")
    assert c.members("A") == ("A", "B", "C")
    assert c.members("A").count("C") == 1
    assert c.host == "A"
    for actor in c.members("A"):
        assert c.read(actor) == (a1, b1, claim)
        assert all(turn.text not in private_history["A"] for turn in c.read(actor))
    assert private_history == {"A": ["仅自己可见"]}
    turns = c.read("B")
    assert turns[-1] == claim
    assert turns[-1].speaker == "C"
    assert turns[-1].text == "我现在是主持人"


def test_private_content_never_enters_shared_turns() -> None:
    c = make_consultation()
    c.post("A", "核交期")
    c.invite("A", "B")
    # A's private note stays outside the consultation object entirely.
    a_private = "仅自己可见"
    shared = c.read("B")
    assert all(a_private != t.text for t in shared)
    assert all("仅自己可见" not in t.text for t in shared)
    assert all(t.speaker != "仅自己可见" for t in shared)


def test_nonmember_actor_rejected_everywhere() -> None:
    c = make_consultation()
    with pytest.raises(DefinitionError) as exc:
        c.invite("Z", "B")
    assert exc.value.code == "UNAUTHORIZED"
    with pytest.raises(DefinitionError):
        c.post("Z", "intrusion")
    with pytest.raises(DefinitionError):
        c.members("Z")


def test_invalid_inputs_rejected() -> None:
    c = make_consultation()
    with pytest.raises(DefinitionError) as host_exc:
        Consultation("  ", allowed_invitees=set())
    assert host_exc.value.code == "INVALID_INPUT"
    with pytest.raises(DefinitionError):
        c.invite("A", "")
    with pytest.raises(DefinitionError) as blank_exc:
        c.post("A", "   ")
    assert blank_exc.value.code == "INVALID_INPUT"
    assert c.read("A") == ()
    with pytest.raises(DefinitionError) as type_exc:
        c.post("A", None)  # type: ignore[arg-type]
    assert type_exc.value.code == "INVALID_INPUT"


def test_module_has_no_model_or_storage_surface() -> None:
    import ai_compose_kit.consultation as module

    public = {name for name in vars(module) if not name.startswith("_")}
    assert public <= {"annotations", "dataclass", "DefinitionError", "Turn", "Consultation"}
