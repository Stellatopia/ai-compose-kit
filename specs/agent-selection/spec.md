# Agent selection (#129)

The application supplies the current eligible matches for its scope, in display order.
Each instance has a stable, unique, nonblank string ID, display name and exact definition
ID and revision. Names and definition references may coincide. Selection uses the instance
ID alone. Duplicate IDs and invalid bindings raise INVALID_INPUT.

Call `select_agent(eligible, selected_id=...)` again with fresh eligibility immediately
before handoff. The application owns the saved choice and authorization. Only a selected
result supplies the exact current binding. Candidate rows expose only ID and name.

| Input | Status |
| --- | --- |
| Lookup failed (None) | query_failed |
| Explicit ID absent from a successful lookup | unavailable |
| Explicit ID present | selected |
| No explicit ID, zero matches | no_match |
| No explicit ID, one match | selected |
| No explicit ID, multiple matches | choose |

A revoked choice never falls back to another instance. The function performs no lookup,
creation, memory access, model call or write. Verify with `tests/test_agent_selection.py`.
