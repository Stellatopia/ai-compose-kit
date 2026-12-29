# Expert creation approval and recovery

Candidate contract for [#133](https://github.com/Stellatopia/ai-compose-kit/issues/133) under #119. The host supplies the current application and immutable proposal to `expert_creation.create_expert`. Only trusted server code binds the callbacks. A browser cannot supply the reviewer, approval or callbacks.

## Decision

For every invocation, including retries, the host reads the current effective decision via `read_approval(app, request)`. The host authenticates the reviewer and maps the verified owner to Kover. The complete approved proposal must match the current one, including application, request, name, candidate version, duties, binding, definition ID and revision, and opaque private reference. A missing or mismatched approval raises `UNAUTHORIZED` before storage access. A reuse decision returns its selected identity without calling storage. Creation requires an explicit create decision without a reuse ID.

## Submission and recovery

The trusted lookup uses the original application and request. An exact receipt returns its identity. A mismatch, timeout or unknown result returns pending (`None`). Only definitive absence permits one submission in this invocation. The adapter must distinguish absence from a pending or ambiguous submission, including across retries. The store (#131) owns atomic idempotency for the stable key and rejects conflicting payloads.

After submission, including a lost reply (`None` or `TimeoutError`), read the same key again. Confirm only an exact receipt with a valid identity matching any returned ID. A missing or inconsistent receipt stays pending. A retry starts with fresh authorization and the original key. No new request number is generated. Other adapter errors propagate. No permissions are granted, and private references are never dereferenced.

## Verification

Run `PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 uv run pytest -q -rs tests/test_expert_creation.py`. The synthetic callbacks record order and invocation counts for approval, reuse, denial, lost replies, changed inputs and recovery. Integration requires the authenticated application review (#68) and the atomic store (#131). The host must provide a coherent current proposal and decision through submission.
