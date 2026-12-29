"""Stable public failures. Messages never carry raw input or connection details."""

EXIT_CODES: dict[str, int] = {
    "INVALID_INPUT": 2,
    "UNSUPPORTED_VERSION": 2,
    "USAGE": 2,
    "UNAUTHORIZED": 2,
    "UNSUPPORTED_POLICY": 2,
    "REVISION_CONFLICT": 3,
    "NOT_FOUND": 3,
    "STORAGE_ERROR": 4,
    "MODEL_UNAVAILABLE": 4,
    "IO_ERROR": 4,
}


class DefinitionError(Exception):
    """Expected failure with a stable public ``code``."""

    def __init__(self, code: str, message: str = "") -> None:
        super().__init__(message or code)
        self.code = code
