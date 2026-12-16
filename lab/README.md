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
