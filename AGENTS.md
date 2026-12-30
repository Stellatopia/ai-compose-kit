# AIComposeKit 开发约定

Agent 定义工具库，近期以支持 My Associate 的重构为目标。当前实现支持版本化的 Agent 定义和单次模型调用。

## 开始之前

读 [README](README.md)、[Agent 定义架构](docs/technical/architecture/agent-definition.md)、[单次调用架构](docs/technical/architecture/agent-call.md)和指派的 Issue。发现 Issue 未覆盖的设计问题时记录现象并交回。

## 开发、返工与独立审阅

动手前和独立审阅前，必须阅读 DomainBricks `6bd83ad` 的[最小实现](https://github.com/Stellatopia/domain-bricks/blob/6bd83ad0ee787530df12b01f76a6232d7918b39f/docs/standards/engineering/simplicity-standard.md)、[架构与模块边界](https://github.com/Stellatopia/domain-bricks/blob/6bd83ad0ee787530df12b01f76a6232d7918b39f/docs/standards/architecture/module-standard.md)和[自检与独立审阅（AIR-06）](https://github.com/Stellatopia/domain-bricks/blob/6bd83ad0ee787530df12b01f76a6232d7918b39f/docs/standards/engineering/ai-generated-code-review-profile.md)。其他条目按任务查阅[规范索引](https://github.com/Stellatopia/domain-bricks/blob/6bd83ad0ee787530df12b01f76a6232d7918b39f/docs/standards/README.md)。将任务交给子会话时传递相同要求。

- 先明确可验证的结果，检查已有实现、框架原生能力和现有 CI。只改任务所需范围。新增框架、配置或抽象前，说明现有能力缺少什么、哪项要求或必要保护依赖它。
- 保留安全检查和已有断言。可复现缺陷要验证同一用例能检出修复前的问题，并在修复后通过。
- 独立审阅者按 AIR-06 核对当前差异，列出可删除的代码与理由，未发现时明确写明。要求返工须指出具体影响和复验方法。仅有行数、复杂度告警或风格偏好时列为建议。
- 交付时简述相对目标分支的增删行数、复用的能力和仍保留的复杂逻辑及原因。行数只用于审阅。

## 写代码

一个 Issue 对应一个分支，每个分支只有一个写入人。
先跑通主路径，再验证边界。保留已有测试与断言。
使用 `uv sync --frozen --python 3.12`、`uv run ruff check ai_compose_kit tests` 和 `uv run pytest -q tests/test_definition_contract.py tests/test_model_call.py tests/test_run_command.py tests/test_model_attempt.py`。涉及持久化时按仓库工作流跑隔离的 PostgreSQL 验证。

## 验证

运行适用的格式检查、静态检查和测试，记录命令、结果、跳过项及原因。合并前确认 CI 的 `verify` 通过。缺少检查时在 PR 中说明。

## 不要做

不直写 `main`，不强推，不提交凭据，不改无关仓库。合并须由维护者明确授权，由实现者之外的人执行。
