# AIComposeKit

**Composable AI and agent engineering foundation**

An AI Engineering Lab for composing, running, observing, evaluating and improving AI capabilities.

[Product overview](docs/product/overview.md) · [Typical user stories](docs/product/user-stories.md)

AIComposeKit stores versioned agent definitions and runs one prompt against an exact revision.

## Run a stored agent

Use Python 3.12 and `uv sync --frozen --python 3.12`. With a migrated revision store and [model settings](specs/agent-call/spec.md), select an enabled primary or all-mode definition with a model.

```sh
uv run python -m ai_compose_kit run --id ack-sample --revision 1 --timeout-s 600 < prompt.txt
```

Save the JSON line on stdout to retain the run record. A rejected input produces an error code on stderr. See the [call architecture](docs/technical/architecture/agent-call.md) for exit codes and verification.

[Documentation](docs/README.md) · [Contributing](CONTRIBUTING.md) · [Security](SECURITY.md)

## License direction

Apache-2.0 software licensing is intended; the candidate [LICENSE](LICENSE) is subject to owner rights confirmation and approved publication. Dependencies, models, data and knowledge assets have separate rights and disclosure requirements.
