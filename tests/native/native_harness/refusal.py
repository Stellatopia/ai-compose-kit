"""Structured refusal. The native lane is refused, never degraded to a weaker run."""

from __future__ import annotations

from typing import Any


class PreconditionFailure(Exception):
    """One unmet precondition: a stable ``code`` and a ``detail`` naming expected and observed."""

    __slots__ = ("code", "detail", "expected", "observed")

    def __init__(self, code: str, detail: str, *, expected: Any = None, observed: Any = None) -> None:
        super().__init__(f"{code}: {detail}")
        self.code = code
        self.detail = detail
        self.expected = expected
        self.observed = observed


def require(condition: object, code: str, detail: str) -> None:
    """Raise :class:`PreconditionFailure` unless ``condition`` holds."""
    if not condition:
        raise PreconditionFailure(code, detail)


def expect(observed: Any, expected: Any, code: str, what: str) -> None:
    """Raise unless ``observed`` equals the literal ``expected``."""
    if observed != expected:
        raise PreconditionFailure(
            code,
            f"{what}: expected {expected!r}, observed {observed!r}",
            expected=expected,
            observed=observed,
        )
