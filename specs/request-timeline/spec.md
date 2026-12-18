# Request timeline • #42 #43 #77

First isolated slice. For a single trusted request, measure local monotonic intervals in milliseconds. Keep the existing TraceStore v1 closed event schema intact. Supplemental diagnostics use generated IDs, no free-form content. Null first response means unknown. Gaps exclude the union of overlapping work, clipped between model requests.

A proposed tool call is distinct from an attempt. A call can be rejected before dispatch. Every attempt requires validation and authorization. Retry only confirmed transient read failures after backoff and a new authorization. Unknown outcome and denial stop. Host-side observations are diagnostic only and must never confer permission. Distinguish malformed proposals from executed failures. Keep synthetic transcript fixtures outside production data.

Baseline: run pytest tests/test_observation_rules.py before implementation and retain negative controls. New tests must include overlapping waits, missing first response, duplicate attempts, cancellation and no content leakage. External persistence and live model claims require separate evidence.
