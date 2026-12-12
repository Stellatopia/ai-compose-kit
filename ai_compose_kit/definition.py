"""Pure definition envelope, canonical serialization and native bundle conversion.

Non-behavior scaffold for the AI-F16 protected test baseline (CP2 pending).
No database, environment or network access at import time.
"""


def _pending(name):
    raise NotImplementedError("AI-F16 product behavior is not implemented: " + name)


def validate_bundle(data: bytes) -> bytes:
    _pending("definition.validate_bundle")


def import_native(data: bytes, *, name: str, revision: int) -> bytes:
    _pending("definition.import_native")


def export_native(data: bytes) -> bytes:
    _pending("definition.export_native")
