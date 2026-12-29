from dataclasses import asdict, dataclass, replace

import pytest

from ai_compose_kit.agent_selection import Candidate, Instance, Selection, select_agent
from ai_compose_kit.errors import DefinitionError

I1 = Instance("I1", "分析师", "ack-finance", 3)
I2 = replace(I1, instance_id="I2")
C1 = Candidate("I1", "分析师")
C2 = Candidate("I2", "分析师")


def test_choose_and_recheck_after_rename():
    options = select_agent((I1, I2))
    assert asdict(options) == {
        "status": "choose",
        "candidates": (
            {"instance_id": "I1", "display_name": "分析师"},
            {"instance_id": "I2", "display_name": "分析师"},
        ),
        "selected": None,
    }
    chosen = select_agent((I1, I2), selected_id=options.candidates[1].instance_id)
    assert chosen == Selection("selected", (C1, C2), I2)
    renamed = replace(I2, display_name="新名称")
    assert select_agent((I1, renamed), selected_id="I2") == Selection(
        "selected", (C1, Candidate("I2", "新名称")), renamed
    )


def test_revocation_stops_before_handoff():
    assert select_agent((I1,), selected_id="I2") == Selection("unavailable", (C1,))
    assert select_agent((I1,)) == Selection("selected", (C1,), I1)
    assert select_agent((), selected_id="I2") == Selection("unavailable")


@pytest.mark.parametrize("selected_id", [None, "I2"])
def test_directory_failure_is_distinct_from_empty(selected_id):
    assert select_agent(None, selected_id=selected_id) == Selection("query_failed")
    assert select_agent(()) == Selection("no_match")


def test_only_selected_binding_is_returned():
    other = replace(I1, definition_id="ack-other", revision=2)
    assert select_agent((other, I2), selected_id="I2") == Selection("selected", (C1, C2), I2)


@pytest.mark.parametrize("bad", [replace(I2, revision=True), replace(I2, definition_id="invalid")])
def test_invalid_binding_cannot_be_selected(bad):
    with pytest.raises(DefinitionError, match="Invalid"):
        select_agent((I1, bad), selected_id="I2")


def test_duplicate_identity_cannot_resolve_by_order():
    with pytest.raises(DefinitionError):
        select_agent((I2, replace(I2, revision=4)), selected_id="I2")


def test_instance_metadata_stays_out_of_selection():
    @dataclass(frozen=True)
    class Record(Instance):
        memory_ref: str

    record = Record("I2", "分析师", "ack-finance", 3, "synthetic")
    result = select_agent((I1, record), selected_id="I2")
    assert result == Selection("selected", (C1, C2), I2)
    assert "memory_ref" not in asdict(result)["selected"]
