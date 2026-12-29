# Expert opportunities test design

Status: candidate tests for [spec](spec.md), issue #119. Pure offline computation; no ports, live services, credentials or model calls. The executable tests are `tests/test_expert_opportunities.py`; run with `PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 uv run pytest -q -rs tests/test_expert_opportunities.py`.

| Test ID | Spec | Oracle / expected result |
| --- | --- | --- |
| EO-T01 | 01, 02, 03 | Ten abstract needs split 6 (Q01–06) and 4 (Q07–10) across two apps, all hosted and submitted by the same expert Alex, yield exactly one topic with distinct_count 10 and single_host true. Reordering input gives the same result; adding Q11 still yields one topic counting 11. Output contains only topic, count and single-host indicator. Unknown source fields are rejected with a generic error that does not echo sentinel content. |
| EO-T02 | 01, 02 | Replacing the tenth need with a host retry of Q09 yields 9 and no result. Removing Q10 or marking its abstract record ineligible yields 9 and no result. Changing Q10's submitter to a participant while the host stays Alex rejects that entry before counting and yields no result. |
| EO-T03 | 02, 03 | Giving Q10 a different valid host yields 10 with single_host false. Moving Q10 to topic U yields neither T (9) nor U (1). Asserting a conflicting host for the same eligible Q09 raises INVALID_INPUT in either input order with no partial result, including when another topic is eligible. |
| EO-T04 | 01, 02, 03 | Combining topic T with nine eligible needs, a host retry of Q09 and participant B/C/D submissions claiming new needs, plus ten eligible needs for topic U, returns only U. A rejected non-host claim with another asserted host does not create a conflict. Returned and error output leak no raw identifiers or content. Missing, malformed or non-sequence input, including records without the trusted eligibility scope, raises INVALID_INPUT rather than returning all records. |
