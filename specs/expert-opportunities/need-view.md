# Expert need review (#132)

The trusted application calls `ai_compose_kit.expert_need_view.review_need` for one approved abstract topic.
It supplies the proposed role name and current usable expert IDs with evidence of coverage for that topic.
A full match gives reuse. Otherwise, experts confirmed to cover the need together (joint) give collaboration.
An unavailable catalog (None), or unresolved coverage without a confirmed option, gives pending.
A successful empty catalog or exclusively negative evidence (none) gives a gap. One eligible need suffices
to show the proposed name. A covered topic can show experts with zero history. Names alone confer no coverage.

Direct tasks contain exactly topic, need_ref and eligible. Reports follow [EO-01 and EO-02](spec.md).
The caller supplies stable references across applications and approval, scoped to the topic. Count the union
of accepted references once. This measures needs only. Conflicting hosts or invalid records raise INVALID_INPUT.
The caller supplies a fresh allowed_sources mapping for this topic and viewer, keyed by need_ref. Each value
contains the approved context, identity and link in that order. Omit the entry on revocation. Only accepted
references with a grant contribute source tuples, in reference order. Grants do not change the abstract count.
The function returns topic, distinct_count, action, candidate, experts and sources without writes or creation.

Run `PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 uv run pytest -q -rs tests/test_expert_need_view.py` for first use,
retry, approval, zero history, revocation, cross-app overlap, host conflicts and uncertain coverage.
