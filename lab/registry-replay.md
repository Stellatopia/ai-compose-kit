# AI #77 bounded tool replay

Use three independent checkouts. This branch is stacked on AI #80. The sibling directory
`ai` holds AI #83 at e4114aa2b65674cb3b8f95fa5244c693459ea449 (strict v1 client).
The sibling directory `db` holds DomainBricks #61 at c292edf6fd4e97f184f659f7459ccb14d511f1b7.
Use Python 3.12 with the existing test environment. No model is needed for the first check.

```sh
export PYTHONPATH=.:lab:tests:../ai/lab:../db/lab
python -B -m unittest -v test_registry_replay
```

Optional local inference requires Node 24, existing node-llama-cpp 3.22.3 in Node's module search
path and an approved local Qwen3 1.7B GGUF. The tested file has SHA256
`061b54daade076b5d3362dac252678d17da8c68f07560be70818cace6590cb1a`. Run
`python -B lab/registry_replay.py "$LOCAL_GGUF"` with a process timeout of five minutes.
One JSON line per scenario records timing, sanitized parameter changes, approval and invocation
evidence. Keep the run IDs for independent review. Expected counts are 1 direct, 3 paged,
2 empty with authorized substitution, 1 empty without substitution and 1 before each second-step
revocation, version change and disconnect.

The local model selects an action from feedback. The host fixes the values and the allowed
bindings. A subprocess runs the real Registry HTTP handler over synthetic in-memory state.
A different process records each actual inventory read. The experiment covers one scoped
inventory tool. It does not establish two-tool routing, deployment readiness or other models'
behavior. Existing tests and baselines remain intact.
