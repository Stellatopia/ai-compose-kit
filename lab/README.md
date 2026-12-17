# ST-P1-BATCH-001 Buddy

Base 62a7ce9 plus unchanged composition.py from #68 b21d3d9 and telemetry.py
from #73 60e881b. #62 d19c753 supplies the trusted host/driver boundary only.
No Runtime stub is advertised as a working agent. Solo GLM generated s01 and s02
candidates and synthetic cases. Mac removed the manifest fallback and redundant
sort, repaired the invalid test comprehension and added real client/trace checks.
Registry type and allowlist are not selected by the model. Input is untrusted
data, checked against the actual permitted catalog and rechecked at execution.

From this checkout with db alongside, PYTHONPATH=. python3.12 -m unittest discover -s lab -v
and PYTHONPATH=. python3.12 lab/bridge.py for real loopback discovery.

Run PYTHONPATH=. python3.12 lab/buddy.py. Read the candidate page and run ID from
stdout, provide a single JSON selection line on stdin (or null). The run ID is assigned
by the trusted caller. The model never receives database access, credentials or a shell.
The operator fixture launches a private loopback Registry instance and a synthetic local
map. Discovery, fresh authorization, strict per-tool argument limits and current revision
are checked before the read-only lookup. The receipt holds the selection, call count and
closed events. The trace store is in-memory and the fixture uses one synthetic scope.
The controlled live test uses a separate Mac launcher and a single natural-language
question. One eligible tool does not establish multi-tool ranking quality.

## Choice regression

Use python -m pytest tests/test_lab.py for deterministic discovery, decoding,
authorization failures and invocation contracts. A decoded decision is not
evidence of model judgment. For AI05/13–15 and the original integration tests,
check out the companion domain-bricks PR #61 next to this checkout under db.
Run PYTHONPATH=.:lab python3.12 -m unittest test_buddy. Session retains IDs
only within its lifetime. The local adapter never evaluates model code.
No crash-safe deduplication or distributed execution guarantees.

To run the separate bounded diagnostic, import evaluate from lab/evaluate.py
with PYTHONPATH=.:lab and call evaluate(infer, save). The trusted infer callback
receives only the synthetic prompt and returns (raw_text, metadata) from a
fresh tool-disabled model session. Save each record privately. Do not enable
this by default. Use three intentions, both orders and three rounds. The last
reverse inventory trial uses the V2 publication and rephrased request for E2E01.
A recording can be replayed by matching each exact prompt and returning its
saved raw response. That replay does not count as another model trial.
