# Expert opportunities

Status: proposed slice for [issue #119](https://github.com/Stellatopia/ai-compose-kit/issues/119), following the [cross-app decision](https://github.com/kovercjm/anchor/blob/6d2c4a9bc7d5b5bfc59846182235f1a64e412714/projects/stellatopia/decisions/2026-12-29-expert-identity-and-applications.md#从问题发现潜在专家). The [test design](test-design.md) lists verification. This slice only counts distinct host-reported abstract needs; it does not read source material, resolve identity, change permissions, nominate candidates or create experts.

## EO-01 — Input contract

`ai_compose_kit.expert_opportunities.count_host_reported_needs(records)` is a pure function over a sequence of records already grouped by topic and abstracted upstream. Each record is a mapping with exactly these fields:

- `topic`: nonblank string identifying the abstract topic.
- `need_ref`: nonblank stable reference for the abstract need.
- `host`: host identifier supplied by the trusted context.
- `submitter`: actual submitter identifier supplied by the trusted context.
- `eligible`: strict boolean from the trusted upstream scope stating that abstraction is complete and the record is countable.

Identifiers reject empty/whitespace-only text, NUL and invalid Unicode scalar sequences. Records never carry original prompts, materials, meeting bodies, source links or application-private notes. Unknown or missing fields, non-boolean `eligible`, non-mapping records and a non-sequence input produce `DefinitionError("INVALID_INPUT")` without returning a result. Missing trusted scope is never treated as eligible-by-default.

## EO-02 — Eligibility, submission and counting

Ineligible records (`eligible` false) are excluded first; their host/submitter relation and references do not affect the result. Among eligible records, only submissions whose `submitter` equals the host are accepted; participant submissions claiming a need are rejected before counting and cannot contribute to counts or conflicts. An independent researcher is eligible when they are the host.

Distinct needs are counted by the stable `(topic, need_ref)` pair. Repeated eligible submissions of the same reference by the same host, including retries, count once regardless of message, meeting or member totals. Different references remain independent. If one eligible `(topic, need_ref)` is asserted with different hosts, the whole input is inconsistent: raise `DefinitionError("INVALID_INPUT")` with a generic message, no partial success and no raw input in diagnostics.

## EO-03 — Output and isolation

Return a deterministically sorted list (by topic) containing every topic with at least one distinct eligible host-reported need. Each item has exactly `topic`, `distinct_count` and `single_host`; `single_host` is true only when every distinct counted need in the topic has the same host. Counts inform human review. Return an empty list when no needs qualify. Output carries no host names, need references, team breakdowns, source identifiers or original content. The function performs no source reads, storage, model calls, writes or creation; presenting an approved host name and any downstream nomination belong to other applications and scopes.
