# Agent call test design

Requirement [K3a #104](https://github.com/Stellatopia/ai-compose-kit/issues/104). See the [specification](spec.md). Use synthetic inputs, a loopback server on an ephemeral port and a disposable credential command. Assert wire data and request counts independently of the adapter.

| Test ID | Spec | Layer | Expected result |
| --- | --- | --- | --- |
| K3a-T01 | 01 | Component | Validate configuration, defaults and limits. Invalid settings name the variable. Invalid requests send zero calls. The inclusive character limit succeeds. |
| K3a-T02 | 02 | Loopback | Check exact JSON, headers, variant omission and three explicit variants, path with and without trailing slash, and direct routing with proxy variables set. A redirect produces one request. |
| K3a-T03 | 02, 04 | Subprocess | Verify the exact environment passed to the child. Empty output, failure and timeout produce no request and no credential in traceback. Three attempts read three fresh values. |
| K3a-T04 | 03 | Loopback | Exercise both reasoning fields, blank fallback, leading and later blocks, missing terminator, empty text, missing and partial usage, non-stop finishes and both remote input limits. |
| K3a-T05 | 03, 04 | Loopback | Check status and provider code, redacted diagnostic excerpt, invalid status line, malformed JSON, invalid UTF-8 and oversized body. Disconnects, incomplete reads, 429 and 5xx retry with bounded waits. |
| K3a-T06 | 04 | Loopback and socket fixtures | Slow status, headers and body time out within two seconds on a one-second budget. A three-second budget rejects backoff after one or 2.5 seconds of service time. Immediate and 0.8-second failures leave room for a second attempt with simulated waiting. Verify the original deadline and ordered logs. |
| K3a-T07 | 02–04 | Opt-in | Run llm_basic once with local Qwen3 1.7B, then llm_integration with GLM-5.4 low, high and max. Require stop and one successful attempt. Record provider usage, reasoning fields and duration. |

CI runs the definition and model tests explicitly. The two provider tiers require `AICOMPOSEKIT_TEST_LLM=1` and separate operator authorization. Missing settings fail once enabled.

## K3b — Single run

Use `tests/test_run_command.py` with the K3a service and an in-memory source. Exercise `main` with byte input and capture both streams.

| Test ID | Spec | Expected result |
| --- | --- | --- |
| K3b-T01 | 01–02 | Check every success field, canonical digest, sorted line, UUID fallback, explicit request ID and exact wire body. Cover both model forms, nested paths and omitted variants. |
| K3b-T02 | 01 | Check each preflight rejection, precedence, bounded reads, UTF-8 and character boundaries. Require empty stdout, one error line, correct exit and zero requests. |
| K3b-T03 | 02 | Cover all six module errors, both provider input limits, credential failure with zero attempts, slow body and insufficient retry budget. Check failure metadata, attempt counts, streams and sensitive text exclusion. |

Before a Draft PR, verify the migrated isolated store and authorized GLM Coding Plan settings. Import two primary revisions with `zhipuai-coding-plan/glm-5.4#low` and `zhipuai-coding-plan/glm-5.4`. Run each with the same short stdin prompt and `--timeout-s 600`, low first. Require exit 0, succeeded, stop, one ok attempt and five usage keys. Record commands, answers, elapsed times and usage.
