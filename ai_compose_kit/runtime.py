"""AI-F23 Runtime Foundation component contract: rejecting seam only.

No production runtime behavior. ``run`` raises ``NotImplementedError`` carrying the
named marker so every behavioral oracle in the protected baseline fails with a
meaningful behavior Red, never an import or fixture error. Native process execution,
isolation and provider integration are deliberately absent until applicable Design
Ready approval and explicit implementation allocation.

Authority boundary (Lead review R01): the public function accepts a bundle, a request
mapping and a ``RuntimeAuthority``. It accepts no execution callback and no proof
booleans. The authority is a trusted integration input that only the trusted local
composition root builds, from an operator-selected verified synthetic binding and the
contained driver it names; a request can select no endpoint, executable, configuration,
environment or credential, and there is no uncontained fallback. The contained driver
is reached only through the module-private ``_run_with_driver`` seam, which is also the
test injection point. An authority object is not authentication against arbitrary code
running in the same process.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any, Protocol

NOT_IMPLEMENTED = "runtime foundation is not implemented"

SUPPORTED_HARNESS_VERSION = "2.5.0"
MAX_PROMPT_BYTES = 65536
MAX_REQUEST_ID_BYTES = 128
MAX_RESULT_TEXT_BYTES = 256 * 1024
MAX_NATIVE_OUTPUT_BYTES = 2 * 1024 * 1024

# Recognized only to be refused, by presence (even when null), before any spawn.
REFUSED_BY_PRESENCE = ("hard_token_limit", "hard_cost_limit")

TERMINAL_TOKENS = ("succeeded", "failed", "cancelled", "timed_out", "unparseable")
CLEANUP_STATES = ("verified", "unverified", "failed", "not_started")


class Driver(Protocol):
    """The contained native driver named by a verified synthetic binding.

    Owned by the trusted composition root, never by a request. It admits one Run and
    returns normalized observations; it never hands back a native event object.
    """

    def execute(
        self,
        *,
        model: str,
        definition_digest: str,
        prompt: str,
        timeout_s: int,
        cancellation: Callable[[], bool] | None,
        credential: str | None,
    ) -> DriverObservation: ...


@dataclass(frozen=True)
class DriverObservation:
    """Normalized admission and terminal observations of one contained run.

    ``admitted_session_id`` is the session the driver itself admitted. ``event_session_ids``
    are the distinct session ids carried by the native events it observed; they are kept
    separately so a foreign session can be told from the expected one. ``terminal`` is a
    closed normalized token, not a native event. ``streamed_bytes`` counts native stdout
    and stderr as streamed, before any parse.
    """

    admitted_session_id: str | None
    event_session_ids: tuple[str, ...]
    terminal: str | None
    exit_code: int | None
    output: str
    streamed_bytes: int
    cleanup: str
    usage: Mapping[str, Any] | None
    failure: str | None = None  # sanitized earlier cause, reported with a cleanup failure


class RuntimeAuthority:
    """Trusted integration input for one Run; never a field of the request.

    Built only by :func:`_trusted_authority`, which the trusted local composition root
    calls with an operator-selected verified synthetic binding and the contained driver
    that binding names. It binds the exact parsed model tuple. A credential is a
    runtime-only synthetic canary in this slice: it reaches the driver and is never
    returned, logged or placed in a result, error or trace.
    """

    __slots__ = ("_binding_id", "_credential", "_driver", "_model")

    def __init__(self, *_args: Any, **_kwargs: Any) -> None:
        raise TypeError("RuntimeAuthority is built only by the trusted composition root")

    def __repr__(self) -> str:  # never exposes the credential
        return f"RuntimeAuthority(model={self._model!r}, binding={self._binding_id!r})"


def _trusted_authority(
    *, model: str, binding_id: str, driver: Driver, credential: str | None = None
) -> RuntimeAuthority:
    """Module-private: the only way a ``RuntimeAuthority`` comes into existence."""
    if not model or not binding_id or driver is None:
        raise ValueError("authority needs a model, a verified synthetic binding and a driver")
    authority = object.__new__(RuntimeAuthority)
    authority._model = model
    authority._binding_id = binding_id
    authority._driver = driver
    authority._credential = credential
    return authority


def _run_with_driver(
    bundle: bytes,
    request: Mapping[str, object],
    authority: RuntimeAuthority,
    driver: Driver,
    *,
    cancellation: Callable[[], bool] | None = None,
) -> dict[str, object]:
    """Module-private execution seam with an explicitly supplied driver (test injection)."""
    raise NotImplementedError(NOT_IMPLEMENTED)


def run(
    bundle: bytes,
    request: Mapping[str, object],
    authority: RuntimeAuthority,
    *,
    cancellation: Callable[[], bool] | None = None,
) -> dict[str, object]:
    """Rejecting seam for the synchronous one-shot Run contract."""
    raise NotImplementedError(NOT_IMPLEMENTED)
