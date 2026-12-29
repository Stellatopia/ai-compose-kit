# AI-F56 offline comparison

The independent evaluator freezes a Plan before scoring. Pass it to
`compare_runs(baseline, candidate, plan=plan)`. The synthetic PLAN and scored()
in tests/test_regression.py give a complete example. The result applies only
to the named expert, application, task and measured configurations.

Each run carries its own recorded scope (a matching Plan), dataset, run_id,
version (definition revision), configuration (exact setup identifier), records,
checks and calls. Run IDs and the (version, configuration) pairs must differ.
The evaluator attests the scope and completeness. The comparator checks these
declarations against the plan and cannot authenticate their origin.

Each planned case needs one PASS or FAIL status and one finite value per metric.
Missing or extra records, duplicate keys, ERROR, NOT_RUN and mismatches raise
DefinitionError(INVALID_INPUT) before a recommendation. Each metric declares
unit, direction and inclusive tolerance. Include a quality metric. Required
metrics have zero tolerance. The evaluator supplies the following measurements.

- total_tokens in tokens and elapsed_ms in ms under
  request-to-answer:all-calls-tools-retries. Include every attempt and tool.
  Count cached and reasoning subsets once. Use wall time across parallel calls.
- steps counts actual workflow steps. For a named skill, include skill_length
  under one measurement method. All four measures favor lower values.
- checks maps each case to named PASS or FAIL outcomes. The source check covers
  provenance and correctness. The workflow check covers required work and
  verifies that savings did not come from shifting work elsewhere.
- calls maps each case to ordered actual step, model and effort records.
  Each record describes one actual call. Optional local tokens and elapsed_ms
  never earn credit. For each case in each run, the sum of known per-call
  tokens, including retries and parallel calls, must fit total_tokens.
  Each known call duration must fit the request-to-answer wall time.
  Durations may overlap, so they are never summed. Missing local values
  stay missing. These bounds use no comparison tolerance. Violations raise
  INVALID_INPUT before scoring. Calls must align by position and step. Changed settings
  need an explicit low-to-high ordering in the plan. Unmatched calls stop
  comparison.

The report retains both setups, checks, calls and case-level changes. Numeric
deltas are candidate minus baseline. An accept recommendation requires a
material gain, no regression, all candidate cases passing and all checks
passing. Keep ties and blocked candidates. Reject regressions and flag mixed
gains and losses for review when checks pass. Combined changes describe the
pair only. Billing, feedback and self-reports have no role in the decision.

The historical regression-v1 fixture tests diagnostic pairing only. Its
incomplete records lack the evidence needed for a recommendation.
