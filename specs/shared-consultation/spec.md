# Shared consultation

Scope [#124](https://github.com/Stellatopia/ai-compose-kit/issues/124). See the [test design](test-design.md). The library exposes one in-process `Consultation` discussion with a fixed host. First delivery uses fixed identities and synthetic messages; live identity and host integration require separate evidence.

## K5-01 — Context and membership

The caller creates one discussion per application context and submits only content approved for the room. The caller supplies a nonblank host identity and the set of objects approved for invitation in this session. Host and actual speakers come from the trusted caller context, never from message text. The host is the first member and never changes; there is no transfer, removal, exit or nested discussion.

## K5-02 — Invitation

Only joined members may invite. A guest outside the approved set raises `UNAUTHORIZED`. Inviting an existing member is a no-op with no duplicate membership. Guest identities must be nonblank strings; violations raise `INVALID_INPUT`.

## K5-03 — Turns and reading

`post` records one shared `Turn` with its sequence, trusted speaker and nonblank text in the single shared context; `read` returns shared turns only to members. Non-member actors raise `UNAUTHORIZED` for reading, posting, inviting and membership enumeration. Private caller content never enters the consultation; nothing here persists, searches, reports or invokes models.
