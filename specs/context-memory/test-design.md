# Session memory cases

Candidate baseline for [M-01–03](spec.md) in [test_session_memory.py](../../tests/test_session_memory.py).
Use an injected clock. The restart check runs a fresh Python interpreter with the same identifiers.

Scope tuples: `X_A = (app, owner-x, session-a)`, `X_B`, `Y_A = (app, owner-y, session-a)`, `OTHER_APP`.

| Case | Oracle |
| --- | --- |
| append `t1`, `t2`; list | `["t1", "t2"]` in append order, texts intact |
| owner Y, session B, other application: list, append, delete | `UNAUTHORIZED` each; X_A's turns unchanged |
| close, then list, append, delete | `UNAUTHORIZED` each |
| closed scope, foreign scope, never-opened scope | same `UNAUTHORIZED` code and message — indistinguishable |
| fake clock: open at t0; list at t0+59.999; list/append at t0+60 | works; then `UNAUTHORIZED` (expiry at `>= ttl_s`, fixed) |
| append at t0+50, list, then t0+60 | two turns listed; then `UNAUTHORIZED` (no refresh) |
| list, append, delete without open | `UNAUTHORIZED` |
| open twice | `INVALID_INPUT` |
| open again after expiry | allowed; the new session lists `[]` |
| duplicate `turn_id` | `INVALID_INPUT`; the first turn is unchanged |
| malformed turn (unknown field, missing text, blank or non-string id) | `INVALID_INPUT`; nothing stored |
| `max_turns` 2, third append | `INVALID_INPUT`; exactly `["t1", "t2"]` stored |
| `max_bytes` 1024: 1023 bytes, then a 4-byte turn | `INVALID_INPUT`; only `t1` stored (UTF-8 bytes) |
| bounds `True`, negative, float; `ttl_s` negative or float | `INVALID_INPUT` |
| delete `t1` of `["t1", "t2"]` | `["t2"]`; the id `t1` can be appended again |
| delete of an unknown turn id | `INVALID_INPUT` |
| sessions A and B of one owner, same `turn_id` | ids scoped per session; each list shows only its own text |

## #114 fixed clock

Use two turns, 16 UTF-8 bytes and a 10-second lifetime.

- Open (demo, A, s) at 0 and append t1/user/alpha. At 9 return the original turn. Delete it, list an empty session and close. Further reads fail with UNAUTHORIZED.
- At 9 change only the owner or session. Each read fails with UNAUTHORIZED and the original remains readable. At 10 the original and the unopened owner both fail without implicit creation.
- After alpha, reject a 12-byte t2 with INVALID_INPUT and keep only t1. An 11-byte t2 fits.
- At 9 change only appA to appB for (appA, u, s). Reject the read, then explicitly open appB and write t1/user/beta. At 10 deny appA and return only beta for appB.
- A fresh process cannot read the original turn by ID.
