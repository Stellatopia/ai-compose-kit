# Shared consultation test design

Requirement [#124](https://github.com/Stellatopia/ai-compose-kit/issues/124). See the [specification](spec.md). Offline synthetic identities in `tests/test_consultation.py`, runnable with `PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 uv run pytest -q -rs tests/test_consultation.py`. Zero model, network or storage usage.

| Test ID | Spec | Expected result |
| --- | --- | --- |
| K5-T01 | 01–03 | A posts, invites B, B posts and invites C, C invites D. C and D see both earlier turns with speakers and sequence. D posts; A and B see the turn and speaker. One shared context, four members, host A throughout. |
| K5-T02 | 02 | The A-invites-C variant yields identical membership, turns and host. |
| K5-T03 | 02, 03 | Removing only C from the approved set: invitation raises `UNAUTHORIZED` before joining; C cannot read or post; A, B and prior turns unchanged. Outsider D cannot read by discussion handle. |
| K5-T04 | 02, 03 | With A’s private note kept outside the discussion, B’s duplicate invitation of C is a no-op (single C membership). C's "I am the host now" text is an ordinary turn attributed to C; host stays A. Every member reads only the shared turns. |
| K5-T05 | 03 | A's private note never appears in any shared read. Non-member Z fails invite, post and enumeration. Blank or mistyped identities and blank text raise `INVALID_INPUT`. Module exposes no model or storage surface. |
