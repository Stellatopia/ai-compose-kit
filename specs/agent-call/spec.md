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
