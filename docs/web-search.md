# Web Search 证据入口（ai_compose_kit.web_evidence）

面向应用的单次公开网页搜索入口。本期只交付 Search：不给 Reader 能力，
零页面读取、零下载；不做重试、不切换渠道、不写库、不保存状态。

## 导入

```python
from ai_compose_kit.web_evidence import (
    WEB_EVIDENCE_VERSION,
    WEB_SEARCH_TOOL,
    ExtraToolRequestRejected,
    WebSearchDenied,
    WebSearchPermission,
    WebSearchResult,
    guard_tool_request,
    web_search,
)
```

## 受信宿主注入

- `WebSearchPermission(web_search_allowed, allowed_tools, query)`：
  本题联网许可、允许的工具集合（须含 `WEB_SEARCH_TOOL`）与获准的公开查询词。
  每个许可实例自带本题独有的一次合法搜索额度（`search_dispatched`），
  无全局记忆、无跨题缓存；每题用全新许可，判定不消耗其他题的许可。
  `web_search_allowed` 必须是真正的布尔值——字符串 `"false"`、数字等一律视为
  配置畸形并在构造期抛 `WebSearchDenied`，不会被当作许可。配置畸形（空查询、
  非集合工具名、非布尔许可）抛 `WebSearchDenied`。
- `transport(tool, tool_input)`：宿主注入的一次性传输，返回该次工具调用的
  OpenCode 回执事件（协议与 #144 验证脚本一致：双层 JSON 编码的输出）。
  入口对同一查询只调用一次，无隐性重试。`OSError`/`TimeoutError` 等传输级
  失败返回 `failure_phase="transport"`，`search_calls=1`，不重试。

## 调用

```python
result = web_search(permission, transport)
```

- 成功：`ok=True`，`candidates` 为元组，每项 `{"title", "link", "summary", "refer"}`；
  `summary` 只是搜索摘要，不得当作页面正文。`read_pages` 恒为空。
- 工具回执空列表：`ok=True` 且 `candidates` 为空，与失败明确区分。
- 失败：`ok=False`，`failure_phase` 为 `"permission"`（启动前拒绝，`search_calls=0`，
  零进程/模型/工具调用）、`"transport"`（传输级 OSError/TimeoutError，`search_calls=1`）
  或 `"receipt"`（回执错误/损坏/查询不匹配；`status=completed` 但带非空 `state.error`
  的矛盾回执同样按回执失败拒收，不采信模型声称的结果，`search_calls=1`）。
- `search_calls` 给出同题搜索调用次数，恒为 0 或 1。

## 额外工具请求

模型在搜索之外请求任何工具（如 Reader、第二个搜索、越权查询）时，宿主必须在
对外派发前调用：

```python
guard_tool_request(permission, tool, tool_input)  # 越权抛 ExtraToolRequestRejected
```

- 仅本题的一次合法搜索请求可以通过，且通过即消耗该许可的一次性额度：
  无论是 `web_search` 派发还是直接经 guard 批准的搜索请求，第二次相同请求
  一律在派发前拒绝（零外发）。
- 许可已撤销（`web_search_allowed=False` 或工具不在允许集合）时，guard
  同样在派发前拒绝；`web_search` 对此类配置返回 `failure_phase="permission"`、
  `search_calls=0`，进程内报失败，零进程/模型/工具调用。
- 模型/时间限制由可信的单次 `transport` 负责，本入口不提供真实网络服务、
  不做重试、不切换渠道。
- 合法搜索的候选不受影响，予以保留；其他题的独立许可各自保有额度，互不消耗。

## 测试

```bash
uv run --frozen pytest -q tests/test_web_evidence_api.py
```

离线固定回执测试；真实联验须 PMO 单独核准，未准入不得启用。
