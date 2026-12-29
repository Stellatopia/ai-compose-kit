# AIComposeKit 开发约定

Agent 定义工具库，近期以支持 My Associate 的重构为目标。当前实现支持版本化的 Agent 定义和单次模型调用。

## 开始之前

读 [README](README.md)、[Agent 定义架构](docs/technical/architecture/agent-definition.md)、[单次调用架构](docs/technical/architecture/agent-call.md)和指派的 Issue。发现 Issue 未覆盖的设计问题时记录现象并交回。

## 写代码

一个 Issue 对应一个分支，每个分支只有一个写入人。
先跑通主路径，再验证边界。保留已有测试与断言。
使用 `uv sync --frozen --python 3.12`、`uv run ruff check ai_compose_kit tests` 和 `uv run pytest -q tests/test_definition_contract.py tests/test_model_call.py tests/test_run_command.py tests/test_model_attempt.py`。涉及持久化时按仓库工作流跑隔离的 PostgreSQL 验证。

## 验证

运行适用的格式检查、静态检查和测试，记录命令、结果、跳过项及原因。合并前确认 CI 的 `verify` 通过。缺少检查时在 PR 中说明。

## 不要做

不直写 `main`，不强推，不提交凭据，不改无关仓库。合并须由维护者明确授权，由实现者之外的人执行。
