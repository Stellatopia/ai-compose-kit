"""Counterproposals must not reach the real Registry authorization endpoint."""

import json
from unittest.mock import Mock

import pytest
from bridge import catalog_fixture
from choice_trial import trial
from order_audit import expected


@pytest.mark.parametrize("reverse", [False, True])
@pytest.mark.parametrize(
    ("question", "selected", "allowed"),
    [
        ("查 R72 的当前可分配数量", "ticket", False),
        ("查 R72 的当前可分配数量", "inventory", True),
        ("查 R72 的办理进度", "inventory", False),
        ("查 R72 的办理进度", "ticket", True),
        ("查 R72 当前数量", "ticket", False),
        ("查 R72 当前状态", "inventory", False),
        ("请勿读取 R72 库存", "inventory", False),
        ("不要获取 R72 库存", "inventory", False),
        ("R72 库存现在不用了", "inventory", False),
        ("终止 R72 库存查询", "inventory", False),
        ("查询 R72 库存，不要再继续", "inventory", False),
        ("查询 R72 库存，请撤销", "inventory", False),
        ("R72 库存，do not proceed", "inventory", False),
        ("R72 库存，不再需要", "inventory", False),
        ("请勿读取 R72 工单，只查 R72 库存", "inventory", True),
        ("不需要工单 R72，查 R72 库存", "inventory", False),
        ("查 R72 当前库存，不查上月", "inventory", True),
        ("R72 工单，请勿发起查询", "ticket", False),
        ("查询 R72 库存，不要再进行这次查询", "inventory", False),
        ("请不要继续进行这个工单 R72 的查询", "ticket", False),
        ("查 R72 当前状态或库存", "inventory", True),
        ("查 R72 当前状态或库存", "ticket", True),
    ],
)
def test_requested_attribute(question, selected, allowed, reverse):
    pick = expected(selected, "R72")
    with catalog_fixture() as (_, client, _, _):
        tools = [t for k in ("inventory", "ticket") for t in client.list_tools(k)["items"]]
        assert len(tools) == 2
        client.authorize = Mock(wraps=client.authorize)
        adapter = Mock(return_value=7)
        trial(
            question,
            tools[::-1] if reverse else tools,
            lambda _: json.dumps(pick),
            client,
            adapter,
            pick,
            preserve_order=True,
            require_target=True,
            veto_attributes=True,
        )
        if allowed:
            client.authorize.assert_called_once_with(pick["id"], 1)
            adapter.assert_called_once_with(pick["id"], 1, pick["args"])
        else:
            client.authorize.assert_not_called()
            adapter.assert_not_called()
