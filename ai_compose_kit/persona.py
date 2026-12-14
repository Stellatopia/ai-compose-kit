"""AI-F17 Persona authoring: pure rendering and application to a definition revision.

Design Ready candidate. Both operations are rejecting seams: the product
behavior is held until the targeted baseline approval. They are real module
attributes and real CLI commands, so the protected baseline fails on the
behavior it specifies rather than on an import or wiring error.
"""

from __future__ import annotations

PERSONA_SCHEMA_VERSION = 1
# Required keys of the authoring document; interaction_guidance is optional.
PERSONA_KEYS_REQUIRED = frozenset({"schema_version", "role", "objectives"})
PERSONA_KEYS_OPTIONAL = frozenset({"interaction_guidance"})
# Upper bound of the rendered system text, in Unicode code points.
MAX_RENDERED_CODEPOINTS = 65536


def render_persona(data: bytes) -> bytes:
    """Render a strict Persona authoring document to deterministic system text.

    Held: raises until the F17 baseline is approved.
    """
    raise NotImplementedError("AI-F17 render_persona is not implemented")


def apply_persona(bundle: bytes, persona: bytes, *, revision: int) -> bytes:
    """Apply rendered Persona text to an existing bundle as a new explicit revision.

    Held: raises until the F17 baseline is approved.
    """
    raise NotImplementedError("AI-F17 apply_persona is not implemented")
