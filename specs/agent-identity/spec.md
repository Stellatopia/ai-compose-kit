# Approved agent identity

[#131](https://github.com/Stellatopia/ai-compose-kit/issues/131) · Candidate contract for the trusted service.

The application verifies approval and ownership of the private library for the exact request before calling the library. It supplies canonical opaque references for the application, request, candidate version and private library. Each is a nonempty UTF-8 string of at most 512 bytes with no outer whitespace or NUL. The private reference must identify one library across applications in this store. The service also supplies the exact definition ID and integer revision. A reference alone grants no access.

Call `agent_identity.bind(conninfo, ApprovedRequest(...))` with the restricted runtime connection. A successful commit returns a UUID and the original request. Repeat the same approved fields after a lost response to recover the binding. The application and request reference form the stable key. Different approvals may share a definition and name. Each needs a distinct private reference. The store never reads library contents.

Invalid fields raise `INVALID_INPUT`. A missing revision raises `NOT_FOUND`. Changing the candidate, definition, revision or library for an existing key, or reusing a bound library, raises `REVISION_CONFLICT` when the requested revision exists. A corrupt bundle, incomplete or altered ledger, timeout or database failure raises `STORAGE_ERROR`. A failed commit acknowledgement leaves the outcome unknown.

An operator applies the ordered migrations and grants the runtime role SELECT and INSERT on `ai_compose_kit.agent_identity` alongside existing revision and ledger permissions. Runtime checks the full history before binding. The composite foreign key pins the revision. Unique constraints arbitrate concurrent deliveries. A separate read after an insert conflict checks the committed winner under READ COMMITTED.
