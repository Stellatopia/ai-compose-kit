# Session memory

Candidate library contract for #114. The application supplies the trusted owner for each caller.
Sharing an expert does not share a session or grant access to another caller's turns.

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
