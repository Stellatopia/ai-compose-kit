"""Explicit-connection PostgreSQL revision store.

Non-behavior scaffold for the AI-F16 protected test baseline (CP2 pending).
No connection or environment access at import or construction time.
"""


def _pending(name):
    raise NotImplementedError("AI-F16 product behavior is not implemented: " + name)


class RevisionStore:
    def __init__(self, conninfo: str) -> None:
        self._conninfo = conninfo

    def import_bundle(self, data: bytes) -> str:
        _pending("store.import_bundle")

    def get_bundle(self, definition_id: str, revision: int) -> bytes:
        _pending("store.get_bundle")

    def list_revisions(self, *, limit: int = 100, after: tuple[str, int] | None = None) -> list[dict]:
        _pending("store.list_revisions")
