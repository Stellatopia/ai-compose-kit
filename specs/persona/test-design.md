# Persona test design

Status: protected test baseline candidate, not yet approved or executed. Owner: AIComposeKit maintainers; requirement AI-F17. The [specification](spec.md) supplies normative behavior. The module and CLI exist as rejecting seams, so every behavioral case below is Meaningful Red until implementation; only the CLI usage cases can be Green beforehand.

Fixture: synthetic [Persona](fixtures/persona-v1.json). Negative variants are generated independently from it, not from implementation output. Temporary files are created per case under pytest's `tmp_path`. Tests run with `PYTEST_DISABLE_PLUGIN_AUTOLOAD=1`, without a database, network, model or OpenCode installation; the CLI helper removes every `AICOMPOSEKIT_*` variable from the environment.

| Test ID | Spec | Layer | Oracle / expected result |
| --- | --- | --- | --- |
| F17-T01 | 02 | Component | Literal oracle: the fixture renders to exactly `Role:\nReviewer\n\nObjectives:\n- Check evidence\n- Keep {{x}} literal\n\nInteraction Guidance:\n- State uncertainty\n`, compared as independent bytes including the final line feed. |
| F17-T02 | 01, 02 | Component | Absent and empty `interaction_guidance` render identically; multiline, leading/trailing whitespace, non-ASCII and template-like text are preserved untrimmed; two renders of equal input are byte-identical. |
| F17-T03 | 01 | Component | Reject carriage return, blank role or objective, empty objectives, wrong scalar and container types, boolean schema version, unknown keys, duplicate keys, invalid UTF-8, BOM, surrogate, NUL and oversized document with `INVALID_INPUT`; well-typed `schema_version` 2 is `UNSUPPORTED_VERSION` and shape errors take precedence. |
| F17-T04 | 02 | Component | Rendered length exactly 65536 code points is accepted; 65537 is `INVALID_INPUT`. |
| F17-T05 | 03 | Component | Application replaces only `revision` and `native_config.system`; every other field and the permission order equal the source bundle; the result revalidates and is canonical; input objects are not mutated. |
| F17-T06 | 03 | Component | Boolean, equal and lower revision, revision 0, and a Persona whose 4-byte characters make the canonical bundle exceed 256 KiB although the render stays within 65536 code points are `INVALID_INPUT`; an invalid old bundle is `INVALID_INPUT`. |
| F17-T07 | 04 | CLI | `render-persona` and `apply-persona` write the expected bytes with exit 0 and empty stderr; invalid input, invalid revision and usage print exactly the sanitized error object with empty stdout and exit 2; no database configuration is read. |

Coverage notes: the native decoder is unaffected because only `native_config.system` changes within the already validated F16 bounds; the existing F16 regression suite stays the guard for that. No store change, so no PostgreSQL acceptance is repeated.
