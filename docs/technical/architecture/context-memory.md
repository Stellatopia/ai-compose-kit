# Context and session memory architecture

Status: proposed architecture for AI-F31/F32 first slice (Work Package E preparation). Sources: [#25 7695597057](https://github.com/Stellatopia/ai-compose-kit/issues/25#issuecomment-7695597057), [#2 7709560668](https://github.com/Stellatopia/ai-compose-kit/issues/2#issuecomment-7709560668), [#2 7709912876](https://github.com/Stellatopia/ai-compose-kit/issues/2#issuecomment-7709912876). Implementation follows applicable Design Ready; the seams in this package raise and carry no behaviour.

## Boundary and ownership

Context assembly is a pure function owned by the Context module. It owns selection under an explicit budget; it does not own sources, authorization, fetching, tokenization or a knowledge system. The caller owns the items, the trusted source allowlist and the judgement of adequacy. Session memory is an in-process object owned by the application that creates it; it owns bounded, ephemeral per-session history and nothing durable.

Security rests on the two trusted inputs: the caller's `authorized_sources` allowlist and the caller's `(application, owner, session)` tuple. Item content, `scope` strings and stored turns are never authority.

## Composition

Caller -> `context.assemble_context(items, authorized_sources=..., budget=..., unit="utf8_bytes")` -> ordered selection result. Caller -> `memory.SessionMemory(max_turns, max_bytes, ttl_s, clock)` -> `open`/`append`/`list`/`delete`/`close` on one scope tuple.

- Selection is deterministic and total: one left-to-right pass, whole items only, stop at the first overrun, no truncation, no reordering, no score.
- Measurement in this slice is the exact UTF-8 byte count. A token unit is refused as unsupported policy; an estimate is never a hard cap.
- Session memory is scoped, explicitly opened, fixed-expiry and bounded. Expiry compares the injected clock to the instant fixed at open; no operation moves it.

## Contract

`assemble_context(items, *, authorized_sources, budget, unit="utf8_bytes") -> {selected, dropped, used, budget, unit}`.

`SessionMemory(max_turns, max_bytes, ttl_s, clock)` with `open(scope)`, `append(scope, turn)`, `list(scope)`, `delete(scope, turn_id)`, `close(scope)`; `scope = (application, owner, session)`.

Failures use the stable public codes: `INVALID_INPUT` for malformed input, duplicates and bound violations; `UNAUTHORIZED` for foreign, unopened, closed or expired scopes; `UNSUPPORTED_POLICY` for a unit other than `utf8_bytes`. `UNAUTHORIZED` and `UNSUPPORTED_POLICY` are not yet in the CLI exit table; this package adds no CLI.
