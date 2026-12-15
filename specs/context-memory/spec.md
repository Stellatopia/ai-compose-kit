# Context and session memory

Status: candidate specification under Owner-authorized isolated implementation (no formal approval yet); candidate contract from [Work Package E](https://github.com/Stellatopia/ai-compose-kit/issues/25#issuecomment-7695597057), the [coding handoff](https://github.com/Stellatopia/ai-compose-kit/issues/2#issuecomment-7709560668) and the [Owner resolution](https://github.com/Stellatopia/ai-compose-kit/issues/2#issuecomment-7709912876). Requirements: [AI-F31](https://github.com/Stellatopia/ai-compose-kit/issues/25), [AI-F32](https://github.com/Stellatopia/ai-compose-kit/issues/26), [AI-F34](https://github.com/Stellatopia/ai-compose-kit/issues/28), [AI-F35](https://github.com/Stellatopia/ai-compose-kit/issues/29). Implementation authorization takes effect only after applicable Design Ready approval. Python library only in this slice; no CLI, no knowledge base, no network.

## Part 1 — Context assembly (F31)

### C-01 — Input

`assemble_context(items, *, authorized_sources, budget, unit="utf8_bytes") -> dict`. `items` is an ordered list of closed objects with exactly `id` (nonblank string, unique in the list), `text` (string), `source_ref` and `scope` (nonblank string naming the authority the caller granted for this item). `source_ref` has exactly `owner_system` and `source_id` (nonblank strings), `version` (strict integer `>= 1`, not boolean) and an optional `locator` (string). `authorized_sources` is the trusted allowlist of `(owner_system, source_id, version)` tuples the caller authorized; it is supplied by the caller and is the only authority. A list item whose exact source tuple is not on the allowlist is unauthorized. Any other shape — unknown field, duplicate or blank `id`, non-string `text`, malformed source, boolean/float/negative/non-integer `budget` — is `INVALID_INPUT`.

The caller supplies authorized items. There is no implicit knowledge base, network or source fetch, and item content is never authority: an unauthorized item contributes nothing, whatever its `scope` or text says.

### C-02 — Budget and unit

`budget` is a nonnegative strict integer in `unit`. The only supported unit in this slice is `utf8_bytes`: the size of an item is the exact number of UTF-8 bytes of its `text`. A unit that is not a string is `INVALID_INPUT`; a string naming any other unit (including any token unit) is `UNSUPPORTED_POLICY`: no tokenizer is supported for a hard budget in this slice and estimated counts are never enforcement. A later token lane must name an explicit supported tokenizer and record its identity.

### C-03 — Selection

Items are visited in order. For each item: if an overrun has already happened, the item is dropped with reason `BUDGET` and nothing about it is evaluated further — not its budget fit and not its authority; else if it is unauthorized, it is dropped with reason `UNAUTHORIZED` and its text is not exposed; else if `used + size <= budget` it is selected and `used` advances; else it is dropped with reason `BUDGET` and the overrun is recorded. Before selection, every item is validated for shape and a unique id, so a malformed item is refused even after an overrun. No item is ever truncated or rewritten. A selected item is returned exactly as supplied, so its id, order and source identity — including its version — are preserved.

### C-04 — Result

Exactly `selected` (the selected items, in order), `dropped` (`[{id, reason}]` for every item not selected, in order, `reason` one of `UNAUTHORIZED`, `BUDGET`), `used` (integer), `budget` (as supplied), `unit`. No adequacy score is produced: source identity is retained, and whether a selection is sufficient is the caller's judgement.

## Part 2 — Session memory (F32)

### M-01 — Scope and lifetime

`SessionMemory(max_turns, max_bytes, ttl_s, clock)`. Every method takes a trusted `(application, owner, session)` tuple supplied by the caller; that tuple is the only authority and is never derived from stored content. A session is opened explicitly with `open`. It expires at a fixed instant `opened_at + ttl_s` on the injected monotonic `clock` and is expired once `clock() >= expiry`; no operation refreshes it. `close` ends it. Memory is process-local and ephemeral: nothing survives a restart and no session is discovered or resumed.

### M-02 — Operations

- `open(scope)`: opens a new session; opening an already open, unexpired session is `INVALID_INPUT`.
- `append(scope, turn)`: appends one closed turn `{turn_id, role, text}`; `turn_id` is a nonblank string, unique in the session; a duplicate is `INVALID_INPUT`.
- `list(scope)`: returns the session's turns in append order.
- `delete(scope, turn_id)`: removes exactly that turn.
- `close(scope)`: ends the session; its turns are no longer retrievable.

### M-03 — Refusals

A scope that was never opened, is closed or is expired, and any scope other than the session's own, is `UNAUTHORIZED` for every operation — the same code in each case, so a foreign caller learns nothing about another owner's or session's state. Bounds are enforced on append: a turn past `max_turns`, or whose UTF-8 bytes would take the session past `max_bytes`, is `INVALID_INPUT` and nothing is stored. Bounds and `ttl_s` are strict nonnegative integers, otherwise `INVALID_INPUT`.

## Non-goals

Long-term memory, automatic compaction, a separate knowledge system, token-based budgets, a universal adequacy score, persistence across restarts, implicit latest-session selection, cross-session reuse.

## Open for the Product Lead

The `SessionMemory` contract in the handoff sources is truncated at source ("append/list/delete/expire fo…", "explicit open, duplica…"). The constructor bounds, the turn shape, the duplicate rules and the refusal code above are fixed from the legible text and the listed oracles; the truncated remainder may change them.
