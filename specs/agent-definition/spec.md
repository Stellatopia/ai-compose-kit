# Agent definition and configuration

Status: proposed living specification; domain direction confirmed by [Owner decision D01](https://github.com/Stellatopia/ai-compose-kit/issues/3#issuecomment-7657336154); configuration lifecycle and PostgreSQL selection confirmed by [Owner decision D02](https://github.com/Stellatopia/ai-compose-kit/issues/3#issuecomment-7657378413); not an implementation authorization. Requirement: [AI-F16](https://github.com/Stellatopia/ai-compose-kit/issues/3). Architecture: [Agent definition](../../docs/technical/architecture/agent-definition.md). Verification: [test design](test-design.md).

## Scope and public contract

Provide CLI/library create/import, validate, list, export and immutable revision management for one candidate OpenCode V2.5.0 Native Profile per revision. The Definition has a harness-independent domain identity; the profile contains harness-specific configuration. For this slice the envelope and profile are represented together in one bundle. No independent capability registry, multi-profile management, reference resolution or cross-harness conversion is provided. CLI and reusable Python library share the same behavior. No runtime execution, credential management, tool configuration, remote registry, service, UI, or persistent application Instance.

### F16-01 — Definition envelope

Strict UTF-8 JSON, one object, no BOM, duplicate keys, nonfinite numbers or unknown fields at any depth; input bounded to 256 KiB before decoding. The required fields are:
- schema_version: integer exactly 1 (not boolean).
- definition_id: ASCII matching ^ack-[a-z][a-z0-9-]{0,58}$, used unchanged as the OpenCode agent key. The prefix distinguishes exported custom profiles from built-ins.
- revision: integer 1 through 2147483647 (not boolean); chosen explicitly by caller; gaps permitted, no implicit latest selection or overwrite.
- name: non-blank display string, 1–128 Unicode code points.
- harness: Native Profile discriminator, object exactly { "id": "opencode", "version": "2.5.0" }.
- native_config: the Native Profile payload, a single native agent object as described below.

Strings must be valid Unicode scalar sequences; reject invalid surrogates, NUL and empty/whitespace-only required text. No Unicode normalization, interpolation or fetching external resources. Canonical serialization is UTF-8 JSON with sorted object keys, compact separators, unescaped Unicode and one trailing LF; array order and string content preserved. Re-check the 256 KiB bound on canonical representation. Version identity is scoped to a store, not global or cryptographically signed. Same validated canonical bytes under the same ID and revision mean the same configuration.

### F16-02 — Native profile and validation

Native agent fields: required nonblank description (1–1024 code points), system (1–65536 code points), mode (primary/subagent/all), permissions exactly the singleton rule {"action":"*","resource":"*","effect":"deny"}. Optional model is a short symbolic provider/model[#variant] reference: ASCII components [A-Za-z0-9._-]+, no whitespace/URL/credential; model component may contain slash-separated nonempty components; length <= 256. Optional steps is integer 1–1000. No other fields accepted, including request overlays, headers, providers, MCP, plugins, tools, external files, V1 legacy keys or arbitrary extensions. Model reference is structural only: availability, provider authorization, actual permission enforcement and effective runtime configuration are not validated or guaranteed. The conservative explicit deny profile is a configuration restriction, not a runtime sandbox. Future profile expansion needs spec change.

Validate both envelope and native input; invalid input produces a stable error code, no store mutation, no native output. Validation does not read environment variables, load configuration files referenced in text, execute scripts or make network/model calls. Credentials and sensitive text are prohibited by input contract. No credential fields or environment resolution are supported; arbitrary free text can contain undisclosed secrets, so validation cannot certify secret absence. Only authorized non-secret content may be exported; no raw input, prompts, values, database paths or exception traces in routine error diagnostics. Export is explicit stdout, not automatic publication. The revision store is not a secret vault or encryption boundary. Database connection secrets are supplied separately, never stored in a definition or emitted in routine diagnostics.

### F16-03 — Revision store

Store operations require an explicit connection configuration for the provisioned AIComposeKit PostgreSQL database and product schema. The exact CLI configuration name and migration mechanism remain detailed-design candidates. Database/schema creation and versioned transactional migration are separate authorized operations; normal reads/imports never create or migrate schema. Unknown or missing schema fails with STORAGE_ERROR. Runtime role can SELECT/INSERT revision rows, not UPDATE/DELETE/TRUNCATE or perform DDL. Insert validated canonical bundle bytes in one transaction. Same ID/revision and identical bytes is idempotent success. Same ID/revision with different bytes returns REVISION_CONFLICT and leaves the original unchanged. Different revision or ID can coexist; no update/delete/implicit selection. Read returns exactly requested revision or NOT_FOUND. List returns deterministic ascending ASCII ID then numeric revision, metadata only, with limit 1–100 (default 100) and exclusive cursor (ID, revision) when provided. An empty initialized store returns an empty list. Concurrent insertions must not overwrite existing revisions; use PostgreSQL uniqueness, explicit READ COMMITTED transaction and a fresh statement to read an existing conflicting row. Bound connection and statement/lock waits; exact limits remain detailed-design candidates. Unavailable database, unknown schema, malformed stored data, transaction failure or uncertain commit produces sanitized STORAGE_ERROR, never fabricated success. An exact-bundle retry is safe. Revalidate stored canonical bytes and row identity before export. Tests and normal operations must use an explicitly authorized AIComposeKit database, not another product's store.

### F16-04 — Import/export

Canonical bundle import preserves ID, revision and all accepted values; export yields canonical bytes. Native import accepts strict JSON root with exactly one key agents and exactly one entry, keyed by a valid definition_id; name and revision are supplied by caller. Native profile is validated and wrapped without changing native values; no provider/global config, JSONC comments, Markdown or multi-agent document conversion. Native export emits strict JSON {"agents": {"<definition_id>": <native_config>}} using canonical serialization. It intentionally omits common metadata. Reimport native export with original name and revision reproduces the original canonical bundle. Native export is a standalone candidate config document; caller decides whether and where to use it; never install into a workspace. Compatibility is restricted to the selected upstream decoder/version, not arbitrary configuration merging or actual execution.

### F16-05 — Local interface and failure behavior

Proposed module entry point: python -m ai_compose_kit. Commands:
- validate FILE (canonical bundle; no store access)
- import-bundle FILE
- import-native --name NAME --revision N FILE
- list [--limit N] [--after-id ID --after-revision N]
- export-bundle --id ID --revision N
- export-native --id ID --revision N

Store commands receive connection configuration through an explicitly designated environment/secret configuration mechanism (candidate: AICOMPOSEKIT_DATABASE_URL), not a password-bearing CLI argument. Validation alone never reads database settings or connects. Library operations receive explicit connection configuration or a caller-owned connection according to the final interface.

Successful validate/import emits JSON status (validated/created/unchanged); list emits JSON array of objects with definition_id, revision, name, harness; exports emit the document on stdout; success exit 0. Failure stdout empty; stderr contains JSON {"error":"CODE"} and nonzero exit (2 for INVALID_INPUT, UNSUPPORTED_VERSION, USAGE; 3 for REVISION_CONFLICT/NOT_FOUND; 4 for STORAGE_ERROR or IO_ERROR). No partial success output after validation/storage failure. CLI usage/help may display static command documentation; no raw argument values in error messages. Library exposes equivalent typed operations and stable error codes, not argparse or DB rows. No CLI command loads native configuration into OpenCode or invokes an agent.

### F16-06 — Definition/Instance boundary and reproducibility

A reference identifies one immutable revision within its store/bundle namespace; it does not identify a human, tenant, agent process or grant permission. Application-specific identity, overrides, secrets, resource scopes, sessions and runtime policy are outside the definition. Caller uses explicit revision and can choose another revision without changing the old one. The harness discriminator is revision-specific, not part of definition identity. This slice does not support switching to an additional harness. Future independently versioned capability references must use explicit versions or retained resolved configuration snapshots; mutable latest is not a reproducible reference. No effective environment, model responses, tools or execution result reproducibility claims. An editable working JSON file can be changed and saved under a new integer revision. No persistent draft, branch or publication state is needed; rollback is explicit selection of an older revision. For same supported input, export is deterministic and preserves all supported values across reconnect/import.

## Acceptance

All required cases in the linked test design must pass with the real PostgreSQL store and actual pinned OpenCode configuration decoder/load path. Record actual dependency versions, test revision, test-first evidence, commands, CI if applicable, known limitations and independent acceptance. Actual model invocation, MCP, HTTP, UI, container deployment, multi-user authentication, runtime cancellation and external integrations are outside this scope (N/A); actual native compatibility and actual store tests are required, not N/A.
