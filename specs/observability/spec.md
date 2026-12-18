# Observability

Status: candidate specification under Owner-authorized isolated implementation (no formal approval yet); candidate contract from [Work Package T](https://github.com/Stellatopia/ai-compose-kit/issues/42#issuecomment-7695612725), the [coding handoff](https://github.com/Stellatopia/ai-compose-kit/issues/2#issuecomment-7709560668) and the [Owner resolution](https://github.com/Stellatopia/ai-compose-kit/issues/2#issuecomment-7709912876). Requirements: [AI-F48](https://github.com/Stellatopia/ai-compose-kit/issues/42), [AI-F49](https://github.com/Stellatopia/ai-compose-kit/issues/43), [AI-F50](https://github.com/Stellatopia/ai-compose-kit/issues/44), [AI-F51](https://github.com/Stellatopia/ai-compose-kit/issues/45). Implementation follows applicable Design Ready. In-memory first: no collector, service or backend dependency.

## O-01 — Scope and authority

`TraceStore(scope)` binds one trusted `(application, owner)` tuple supplied by the caller; every method takes the same `scope` keyword and refuses any other. The tuple is the only authority: an owner named inside an event is data, never authentication. A store holds only its own scope's events.

## O-02 — Event

A closed object with exactly `schema_version` (strict integer `1`), `event_id`, `run_id`, `kind` (`run`, `model`, `tool`), `parent_id`, `definition_digest`, `elapsed_ms` (nonnegative strict integer), `status` (`ok`, `failed`, `cancelled`, `timed_out`), `error`, `usage`, `cost`. `event_id` and `run_id` are nonblank strings, unique per event id within the scope; `definition_digest` is a 64-character lowercase hex string.

- `error` is `null` or a stable code matching `^[A-Z][A-Z0-9_]{0,63}$`. Nothing else is accepted: a prompt, raw native stderr, a path or a credential canary never passes this shape, so a diagnostic payload is rejected rather than stored.
- `usage` is `null` (unknown) or exactly `{input_tokens, output_tokens, source}` where each count is a nonnegative strict integer (known, including `0`) or `null` (unknown) and `source` is a nonblank string naming where the count came from. Zero and null are different facts; an estimate is never a count.
- `cost` is `null` or exactly `{amount, currency, source}` where `amount` is a nonnegative decimal string, `currency` a three-letter uppercase code and `source` a nonblank string.

Any other shape, unknown field, negative or non-integer count, or malformed code is `INVALID_INPUT` and nothing is stored.

## O-03 — Correlation

A run has exactly one `run` event with `parent_id` `null`. A `model` or `tool` event is a child: its `parent_id` names the run's root event, and its `run_id` and `definition_digest` equal the root's. A second root for a run, a child whose parent is unknown, absent or not a root, or a child naming another run or digest, is `INVALID_INPUT` and nothing is stored.

## O-04 — Ingest

`ingest(event, *, scope)` returns `inserted` for a new event and `unchanged` for an event whose id and full content equal a stored one (idempotent replay; still one record). The same id with different content is `INVALID_INPUT`. A malformed event is refused without mutation. A foreign scope is `UNAUTHORIZED`.

## O-05 — Query and summary

`query(run_id, *, scope)` returns the run's events in ingest order; `summarize(run_id, *, scope)` returns exactly `run_id`, `model_calls`, `tool_calls`, `elapsed_ms` (the root's), `input_tokens`, `output_tokens`, `cost`. Counts cover `model` events only. A token total is the sum when every model event reports a known integer and `null` when there is no model event or any is unknown — never a coerced zero. `cost` is `null` unless exactly one cost is reported. A run the scope does not own, or that is unknown, is `UNAUTHORIZED` for both; the two cases are indistinguishable and nothing is returned.

## O-06 — Export

`export()` returns the store's events as canonical JSON: UTF-8, keys sorted, compact separators, one document per line, each followed by `\n`, in ingest order. It is deterministic for the same ingest sequence and contains only the store's scope.

## Non-goals

A collector or backend, sampling, distributed tracing, native capture, UI, persistence across restarts, guessed tokens or cost.

## Open for the Product Lead

The summary's `cost` rule (single reported cost, otherwise `null`) and the stable-error pattern are fixed here because the handoff text is truncated at source ("any unknown category or no model -> nu…"); confirm or amend.
