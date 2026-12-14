# Persona architecture

Status: proposed architecture for AI-F17. Scope confirmed by [Owner decision P1](https://github.com/Stellatopia/ai-compose-kit/issues/2#issuecomment-7692630550); this document is a Design Ready candidate, not approved behavior.

## Boundary and ownership

A Persona is a reusable authoring asset owned by the caller. It is not an entity with its own lifecycle: there is no Persona table, registry, identifier or "latest" pointer. The only persisted artifact is the definition revision produced by application, and it stores the resolved system text. The same authoring file can be applied to several definitions and to several revisions of one definition; each result is independent.

## Composition

```
Persona document --render_persona--> system text --apply_persona--> canonical bundle (new revision)
old bundle -------(public F16 parser)--> validated envelope ---------------^
```

Both operations are pure functions over bytes. They compose the existing F16 parser and canonical serializer instead of duplicating them; if the parser needs to expose a narrow internal helper for building a new envelope, that refactor stays private and is protected by the unchanged F16 regression suite. No new dependency, database, environment variable or runtime access.

## Implementation layout

- `ai_compose_kit/persona.py`: `render_persona` and `apply_persona`; strict document validation reuses the F16 strict JSON reader.
- `ai_compose_kit/__main__.py`: `render-persona` and `apply-persona` commands; the sanitized argument parser and error path are shared with F16.
- `specs/persona/`: specification, test design and the literal fixture.
- `tests/test_persona_contract.py`: protected component and CLI baseline.

## Decisions

- **Resolved text, not a reference.** A saved revision never depends on a later edit of the authoring file; re-applying is an explicit new revision.
- **No template engine.** The rendering grammar is fixed and literal. Template-like syntax in input is data.
- **Bound twice.** The render is bounded in code points so it always fits the native `system` limit; application revalidates the whole canonical bundle against the byte bound, because multibyte text can exceed it without exceeding the code-point limit.
- **Explicit revision.** Same rule as F16: the caller chooses a strict positive integer greater than the source revision; no implicit latest or overwrite.

## Security and failure behavior

Input is untrusted data. Failures carry the existing stable codes and never echo input. Nothing is installed, persisted or started. A Persona grants nothing: permissions come only from the native profile, which application leaves untouched.
