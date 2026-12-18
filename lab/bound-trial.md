# Two tools, independent observations (#77)

Run this synthetic experiment with Python 3.12. This checkout is a sibling of
`db` (DomainBricks #61 c292edf6fd4e97f184f659f7459ccb14d511f1b7) and
`order` (AIComposeKit #87 358f5328dbe3b790f9b466d214b5ab34725f44c0).
Reuse the latter's offline Node runner, dependencies and GGUF as specified in its
lab/order-audit.md. The first command after export uses scripted replies only.

    export PYTHONPATH=.:lab:../db/lab
    python -B -m unittest test_bound_trial test_choice_trial test_m11_target test_m08_timeouts test_m04_receipt_timeout test_authorization_reply test_s01 test_s02
    python -B lab/bound_trial.py "$LOCAL_GGUF"

Use a process deadline. Each question gets a fresh Registry HTTP server process with synthetic
in-memory authorization and a separate synthetic tool process. Only loopback is used. The host
checks the digest of the full refreshed definition before authorization. An attribute change
with the same ID and version previously reached the adapter once (W9 replaced by W1).
There is still no atomicity guarantee across the last refresh, authorization and execution.

At b57504d the scripted group passed 45 tests. The local CPU Qwen3 1.7B turn consumed the
discovered definitions and question. On 20 separate runs all expected choices and outcomes
matched, including exactly four actual reads (two each), four denials, eight definition
changes (attribute or version) and four literal abstentions. Both discovery orders are exercised.
The prompt itself sorts the catalog. These questions are narrow and synthetic; #78 includes
harder counterexamples. The two-tool check does not replace the separate pagination trial in #84.
The output is scoped to synthetic inputs, includes a low-entropy test identifier digest and must
not be treated as an anonymization mechanism for real data.
