"""Stable public failures. Messages never carry raw input or connection details."""


class DefinitionError(Exception):
    """Expected failure with a stable public ``code``."""

    def __init__(self, code: str, message: str = "") -> None:
        super().__init__(message or code)
        self.code = code
