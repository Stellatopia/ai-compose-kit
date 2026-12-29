# Agent call

Scope [K3a #104](https://github.com/Stellatopia/ai-compose-kit/issues/104). See the [test design](test-design.md). The library exposes a synchronous single-turn `Model.complete` contract. The caller supplies the model and validated settings. Provider selection belongs to the caller.

## K3a-01 — Configuration and input

`ModelSettings.from_env` reads a supplied mapping or the process environment. Require an HTTP(S) base URL without userinfo, query or fragment, a nonblank provider ID and a token command split with shell quoting. `AICOMPOSEKIT_MODEL_OUTPUT_LIMIT` defaults to 16000 (1–32000) and `AICOMPOSEKIT_MODEL_TIMEOUT_S` to 900 seconds (1–3600). Invalid configuration raises `runtime-unavailable` naming the setting.

Reject nonpositive or noninteger output counts and variants outside empty, low, high and max with `ValueError`. Reject combined system and prompt lengths above 200000 characters with `model-input-too-large`. These checks precede credential access.

## K3a-02 — Transport

Read the credential anew per attempt with a 60-second subprocess timeout and the environment allowlist in `credential.py`. Empty output or command failure raises `runtime-unavailable` without exposing subprocess output. Post JSON directly to the base path plus `/chat/completions` with bearer authorization, system and user messages in order, the exact model, temperature 0.1 and the lesser output limit. Send `reasoning_effort` only for an explicit variant. Use no proxy, redirect, tools or user agent.

## K3a-03 — Results

Only `stop` with nonblank text succeeds. Strip leading whitespace and the first leading think block. Count reasoning characters from the first nonblank reasoning_content, then reasoning, then the stripped block including tags. An unclosed block counts as reasoning and fails. Preserve later blocks. Map reported usage to input, output, reasoning and cached tokens with provider as source. Missing numbers and absent usage remain null.

Preserve available model, usage, finish reason and reasoning count on failure. Include HTTP status, provider code and up to 300 response characters in diagnostics when available, redacting the credential. A context-window finish or HTTP 400 with code 1261 means `model-input-too-large`. Other 3xx and 4xx except 429 mean `runtime-rejected`. Malformed completions and other stops mean `runtime-failed`. Responses over 8 MiB mean `runtime-output-limit`.

## K3a-04 — Attempts

Retry connection failures, interrupted responses, 429 and 5xx at most twice after 2 and 4 seconds. Use one monotonic deadline from the first credential read through the last response read. Check remaining time before waiting and sending. A socket timeout or expired deadline means `runtime-timeout` with no retry. The timer shuts down the active socket to interrupt slow transfers. DNS and credential subprocess execution have no forced interruption by this timer.

Return ordered attempt logs on success and error. Each entry records the attempt number, result, HTTP status, provider code and elapsed milliseconds excluding backoff. Total time includes credential reads and backoff. A failed credential read adds no HTTP attempt.

## K3b-01 — Run command

[Issue #105](https://github.com/Stellatopia/ai-compose-kit/issues/105)

```sh
python -m ai_compose_kit run --id ack-sample --revision 1 < prompt.txt
```

Require an exact ID and revision. Optional `--request-id` accepts up to 128 UTF-8 bytes and defaults to the run UUID. Optional `--model` accepts `provider/model[#variant]` and must match the stored provider, path and variant exactly. Optional `--timeout-s` overrides the configured duration within 1–3600 seconds.

Check arguments first, then K3a-01 settings. Require `AICOMPOSEKIT_LLM_BASE_URL`, `AICOMPOSEKIT_LLM_PROVIDER_ID` and `AICOMPOSEKIT_TOKEN_COMMAND`. Read at most 800001 stdin bytes, then use `AICOMPOSEKIT_DATABASE_URL` to fetch the revision. Reject disabled or subagent definitions, missing models, provider mismatches and model overrides that differ. Normalize object references using `providerID`, `model` and optional `variant`. Preserve slashes in the model path. Reject unsupported variants before decoding stdin. Require nonempty UTF-8 and enforce the combined character limit.

## K3b-02 — Record

Preflight failures write only a JSON error code to stderr. Use exit 2 for usage, invalid input, authorization and policy, 3 for missing revision and 4 for configuration or storage. Once completion starts, write a single sorted JSON line to stdout. Include schema version 1, run and request IDs, UTC creation time, exact definition identity and canonical SHA-256 digest, harness ID and project version, short model reference and deny-all policy. Record the model path, variant, token limit, temperature, prompt SHA-256 and character count. Preserve response model, usage, reasoning count, finish reason, total duration and attempt log with count. Exclude raw inputs, credentials and diagnostics.

Success includes output and a null error. Failures omit output. Map runtime-timeout to TIMEOUT (timed_out, exit 6). Map runtime-unavailable to MODEL_UNAVAILABLE, runtime-rejected and model-input-too-large to MODEL_REJECTED, runtime-failed to MODEL_FAILED and runtime-output-limit to OUTPUT_LIMIT (failed, exit 4).
