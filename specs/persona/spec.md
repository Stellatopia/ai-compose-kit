# Persona authoring, rendering and application

Status: proposed living specification; scope confirmed by [Owner decision P1](https://github.com/Stellatopia/ai-compose-kit/issues/2#issuecomment-7692630550) and consolidated by the [Product Lead candidate](https://github.com/Stellatopia/ai-compose-kit/issues/11#issuecomment-7692079213). Not yet approved; no production behavior. Requirement AI-F17.

## Scope and public contract

A Persona is a caller-owned, reusable, versioned authoring document: a role, ordered objectives and optional ordered interaction guidance. Rendering is pure and deterministic. Applying a Persona produces an explicit new revision of an existing [agent definition](../agent-definition/spec.md) whose native `system` text is the rendered Persona. Several definitions may reuse the same source file; every saved bundle carries the resolved system text, never a reference to a mutable "latest" Persona. Raw native system text remains supported unchanged. There is no Persona registry, store, lifecycle service, template engine, interpolation, path loading or authorization semantics: a Persona is data, not a grant.

### F17-01 — Authoring document

Strict UTF-8 JSON, one object, no BOM, no duplicate keys, no nonfinite numbers, no NUL and no invalid surrogate sequence, bounded to 256 KiB before decoding; the same strictness as [F16-01](../agent-definition/spec.md#f16-01--definition-envelope). Keys are exactly `schema_version`, `role`, `objectives` and optionally `interaction_guidance`; unknown keys are rejected.

- `schema_version`: integer exactly 1, not boolean. A well-typed other value is `UNSUPPORTED_VERSION`; shape and type errors are checked first and are `INVALID_INPUT`.
- `role`: nonblank literal Unicode string.
- `objectives`: non-empty array of nonblank literal Unicode strings.
- `interaction_guidance`: optional array of nonblank literal Unicode string items. An absent array and an empty array are identical.

Literal text is accepted without trimming or normalization: line feeds, leading and trailing whitespace, Unicode and template-like syntax such as `{{x}}` are preserved. A carriage return anywhere in the document is rejected rather than normalized. Strings are valid Unicode scalar sequences.

### F17-02 — Rendering

`render_persona(data: bytes) -> bytes` renders exactly:

```
Role:
<role>

Objectives:
- <objective 1>
- <objective 2>
```

followed, when `interaction_guidance` is non-empty, by

```

Interaction Guidance:
- <item 1>
```

and the renderer appends exactly one line feed of its own. The accepted literal text is not trimmed, so an item that already ends with a line feed is preserved as given. No escaping and no inverse parsing are promised. The result is UTF-8; when its length is not between 1 and 65536 Unicode code points the input is `INVALID_INPUT`. The bound on code points is not the only size control: F17-03 revalidates the full canonical bundle against its byte bound.

### F17-03 — Application

`apply_persona(bundle: bytes, persona: bytes, *, revision: int) -> bytes`:

1. validates the old bundle with the public F16 parser and the Persona with F17-01/F17-02;
2. requires `revision` to be a strict integer, not boolean, with `1 <= revision` and `revision >` the old bundle's revision; otherwise `INVALID_INPUT`;
3. replaces only `revision` and `native_config.system` in the validated envelope, leaving `definition_id`, `name`, `harness` and every other native field, including the ordered permission list, exactly as validated;
4. validates the result again as a canonical bundle through the public F16 parser, including the 256 KiB canonical byte bound, and returns its canonical bytes ending with one line feed.

Inputs are not mutated. Nothing is installed, stored or persisted; no environment, model or network access. Any invalid bundle, Persona or revision yields the stable code, no partial output.

### F17-04 — Command line

- `python -m ai_compose_kit render-persona FILE` writes the rendered UTF-8 bytes to standard output.
- `python -m ai_compose_kit apply-persona --bundle FILE --revision N FILE` writes the canonical new bundle to standard output.

`--revision` accepts an explicit positive integer. Failures print exactly `{"error":"<code>"}` and one line feed to standard error, nothing on standard output, and exit with the existing sanitized codes (`INVALID_INPUT`/`UNSUPPORTED_VERSION`/`USAGE` 2, `IO_ERROR` 4). Neither command reads a database configuration. Existing F16 commands are unchanged.

## Limits and non-goals

No interpolation, includes, file or environment references, secret resolution, Persona version history, registry, inheritance, per-agent override or harness-specific adaptation. Runtime integration (AI-F23 and later) consumes the resulting bundle like any other definition revision.
