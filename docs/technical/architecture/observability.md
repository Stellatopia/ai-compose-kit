# Observability architecture

Status: proposed architecture for AI-F48–F51 first slice (Work Package T preparation). Sources: [#42 7695612725](https://github.com/Stellatopia/ai-compose-kit/issues/42#issuecomment-7695612725), [#2 7709560668](https://github.com/Stellatopia/ai-compose-kit/issues/2#issuecomment-7709560668). Implementation follows applicable Design Ready; the seam in this package raises and carries no behaviour.

## Boundary and ownership

The trace store owns validation, correlation, idempotent ingest, scoped query and summary, and canonical export of closed events. It does not own capture: events are supplied by the caller (the Runtime and Tool packages, or an external producer) and nothing is guessed from step counts. It is an in-memory object owned by the application that creates it; no collector, service or database is required or implied.

Authority is the trusted `(application, owner)` tuple the caller binds at construction and repeats on every call. Owner fields inside events are data.

## Composition

Producer -> `TraceStore.ingest(event, scope=...)` -> `inserted` | `unchanged`. Consumer -> `query(run_id, scope=...)`, `summarize(run_id, scope=...)`, `export()`.

- One root per run; model/tool children name the root and share its run id and definition digest.
- Usage and cost are explicit known-or-unknown: a known zero is `0`, an unknown is `null`; summaries never turn unknown into zero.
- Errors are stable codes only; a diagnostic payload is rejected at ingest by shape.

## Contract

`TraceStore(scope)`; `ingest(event, *, scope) -> "inserted" | "unchanged"`; `query(run_id, *, scope) -> list`; `summarize(run_id, *, scope) -> {run_id, model_calls, tool_calls, elapsed_ms, input_tokens, output_tokens, cost}`; `export() -> str`.

Failures use the stable public codes `INVALID_INPUT` and `UNAUTHORIZED`; this package adds no CLI, so neither code is added to the CLI exit table here.
