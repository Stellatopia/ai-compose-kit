# Single-turn agent call

[Behavior](../../../specs/agent-call/spec.md) · [Test design](../../../specs/agent-call/test-design.md)

The CLI validates arguments and reads model settings once. It bounds the stdin read before constructing the revision store. The library takes a byte prompt, explicit settings and a source with `get_bundle(id, revision)`. The source owns storage failures. The run validates the bundle, checks the selected model and decodes the prompt before calling `Model.complete` once.

The adapter owns credential reads, HTTP connections, deadlines and retries. It sends the system and user messages with no tools or history. A definition's permission rules stay in the stored bundle. The run emits a record with the canonical bundle digest, prompt digest, actual model selection and attempt metadata. The caller owns the record.

| Condition | Stream | Exit |
| --- | --- | --- |
| Invalid arguments or input, unauthorized model or unsupported variant | stderr | 2 |
| Missing revision | stderr | 3 |
| Invalid configuration or storage failure | stderr | 4 |
| Successful completion | stdout | 0 |
| Model failure, including credential read failure | stdout | 4 |
| Model deadline or socket timeout | stdout | 6 |

For stderr errors, check the code before retrying. For stdout failures, inspect the attempt log and finish reason. A timeout can follow a transient failure when the remaining budget cannot cover backoff.

Run the synthetic checks with Python 3.12 and frozen dependencies. The loopback server and in-memory source cover the CLI without a database. Provider checks require separate authorization.

```sh
uv run ruff check ai_compose_kit tests
uv run ruff format --check .
uv run pytest -q -rs tests/test_definition_contract.py tests/test_model_call.py tests/test_run_command.py tests/test_model_attempt.py
```
