# Candidate evaluation

Call `candidate_evaluation.submit(source, plan, current, candidate, evaluator)`
only for an explicit adoption proposal. The caller supplies the current
revision. Plan.expert is the definition ID. Plan.application names the app.
Each Target supplies a revision and the effective default as
`provider/model#effort` (low, high or max). An app may propose a different
default on the same revision. This interface grants no runtime permissions.

Validate the plan and identifiers, read each exact revision once and verify
the returned identity. Invalid submissions or source errors propagate.
Identical targets return keep without evaluation. Otherwise the independent
evaluator receives one Pair with the frozen plan and both canonical bundles
and SHA-256 digests. It owns reference answers and sends only the question,
permitted materials and applicable agent instructions to the answerer.

Return two scored runs in current, candidate order using the regression spec.
Each run supplies its own scope, decimal revision string as version, exact
configuration and digest. Each call records the provider/model and effort
actually used. The evaluator attests these facts. The Kit checks agreement,
including the application, dataset and rubric, before using compare_runs.
Absent, failed, stale or incomplete evidence returns unverified. The report
includes the submitted pair. Only accept recommends adoption. No writes,
switches, background calls or retry. Ordinary runs and imports are independent.

## Synthetic baseline

Run `uv run pytest -q tests/test_candidate_evaluation.py tests/test_regression.py`.
The primary ack-sample revision 2 and system-only revision 3 receive the
same question and materials. Equal quality with 1000 to 850 tokens yields
accept. Equal usage yields keep. A higher effort with token savings yields
review. Replaying the pass for revision 4 or a different rubric yields
unverified. For the same revision, A's low to high proposal shares a single
bundle read. B's evidence and mismatched actual settings are refused.
The ordinary revision 2 run uses an in-process substitute.
