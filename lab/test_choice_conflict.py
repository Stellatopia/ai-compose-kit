"""A well-formed but wrong proposal must not even reach authorization."""

import json
from unittest.mock import Mock

import pytest
from choice_trial import trial
from order_audit import TOOLS, Catalog, expected


@pytest.mark.parametrize("reverse", [False, True])
@pytest.mark.parametrize(
    ("question", "tool", "target", "allow"),
    [
        ("查物料 S1 当前库存", "ticket", "S1", False),
        ("工单 T1 现在是什么状态", "inventory", "T1", False),
        ("请勿查询 S1 库存", "inventory", "S1", False),
        ("取消查询 S1 库存", "inventory", "S1", False),
        ("不要再查询 S1 的库存了", "inventory", "S1", False),
        ("工单 R72 状态，不要再查了", "ticket", "R72", False),
        ("取消 R72 工单的查询", "ticket", "R72", False),
        ("只查 R72 当前库存", "inventory", "R72", True),
        ("只查工单 R72 状态", "ticket", "R72", True),
        ("同号 R72 查询工单和库存", "ticket", "R72", False),
        ("不要查 S1 库存，只查工单 T2 的状态", "ticket", "T2", True),
        ("不要查 S1 库存，只查工单 T2 的状态", "inventory", "T2", False),
        ("查询 S1 库存，取消", "inventory", "S1", False),
        ("查询 S1 库存，取消刚才的请求", "inventory", "S1", False),
        ("请不要执行 S1 库存查询", "inventory", "S1", False),
        ("查询 S1 库存，请 停止 查询", "inventory", "S1", False),
        ("不要查工单 S1，只查 S1 库存", "inventory", "S1", True),
        ("不要查工单 S1，只查 S1 库存", "ticket", "S1", False),
        ("不要查工单 S1，只查工单 S1", "ticket", "S1", False),
        ("不要查 S1，只查 S1 库存", "inventory", "S1", False),
        ("状态或库存 R32", "ticket", "R32", True),
        ("库存或者状态 R32", "inventory", "R32", True),
        ("工单 R32 或库存 R32", "inventory", "R32", False),
        ("查 inventory Z99", "ticket", "Z99", False),
        ("Do not look up ticket Z99", "ticket", "Z99", False),
    ],
)
def test_capability_conflicts(question, tool, target, allow, reverse):
    tools = TOOLS[::-1] if reverse else TOOLS
    picked = expected(tool, target)
    client = Catalog()
    client.authorize = Mock(wraps=client.authorize)
    adapter = Mock(return_value="synthetic")
    result = trial(
        question,
        tools,
        lambda _: json.dumps(picked),
        client,
        adapter,
        picked,
        preserve_order=True,
        require_target=True,
        veto_attributes=True,
    )
    if allow:
        client.authorize.assert_called_once_with(picked["id"], picked["version"])
        adapter.assert_called_once_with(picked["id"], picked["version"], picked["args"])
        assert result["verdict"] == "match"
    else:
        client.authorize.assert_not_called()
        adapter.assert_not_called()
        assert result["verdict"] == "blocked"
