"""Run one stored agent revision with a single prompt and no tools."""

from __future__ import annotations

import hashlib
import tomllib
import uuid
from dataclasses import asdict, dataclass, replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Protocol

from ai_compose_kit.definition import parse_and_validate_bundle
from ai_compose_kit.errors import DefinitionError
from ai_compose_kit.model import (
    MODEL_INPUT_LIMIT_CHARS,
    HttpModel,
    Model,
    ModelError,
    ModelRequest,
    ModelSettings,
)
from ai_compose_kit.opencode import MAX_MODEL_REF_CHARS, MODEL_COMPONENT_RE, MODEL_PATH_RE

MAX_PROMPT_BYTES = 4 * MODEL_INPUT_LIMIT_CHARS
_MODEL_ERRORS = {
    "runtime-timeout": "TIMEOUT",
    "runtime-unavailable": "MODEL_UNAVAILABLE",
    "runtime-rejected": "MODEL_REJECTED",
    "runtime-failed": "MODEL_FAILED",
    "runtime-output-limit": "OUTPUT_LIMIT",
    "model-input-too-large": "MODEL_REJECTED",
}


class BundleSource(Protocol):
    def get_bundle(self, definition_id: str, revision: int) -> bytes: ...


@dataclass(frozen=True)
class RunRequest:
    definition_id: str
    revision: int
    request_id: str | None
    model: str | None
    timeout_s: int | None
    prompt: bytes


def validate_request_id(value: str) -> str:
    try:
        size = len(value.encode("utf-8"))
    except UnicodeEncodeError:
        raise DefinitionError("USAGE") from None
    if size > 128:
        raise DefinitionError("USAGE")
    return value


def _split_model(value: str) -> tuple[str, str, str]:
    provider, _, path = value.partition("/")
    name, _, variant = path.partition("#")
    return provider, name, variant


def validate_model_option(value: str) -> str:
    provider, name, variant = _split_model(value)
    if (
        len(value) > MAX_MODEL_REF_CHARS
        or not MODEL_COMPONENT_RE.fullmatch(provider)
        or not MODEL_PATH_RE.fullmatch(name)
        or ("#" in value and not MODEL_COMPONENT_RE.fullmatch(variant))
    ):
        raise DefinitionError("USAGE")
    return value


def _authorize(
    config: dict, reference: str | dict | None, requested: str | None, provider_id: str
) -> tuple[str, str]:
    if config.get("disabled") or config["mode"] == "subagent" or reference is None:
        raise DefinitionError("UNAUTHORIZED")
    if isinstance(reference, str):
        provider, name, variant = _split_model(reference)
    else:
        provider, name, variant = reference["providerID"], reference["model"], reference.get("variant", "")
    if provider != provider_id or (
        requested is not None and _split_model(requested) != (provider, name, variant)
    ):
        raise DefinitionError("UNAUTHORIZED")
    if variant not in ("", "low", "high", "max"):
        raise DefinitionError("UNSUPPORTED_POLICY")
    return name, variant


def _model_ref(provider: str, name: str, variant: str) -> str:
    base = f"{provider}/{name}"
    return f"{base}#{variant}" if variant else base


def _decode_prompt(raw: bytes, system: str) -> str:
    if not raw or len(raw) > MAX_PROMPT_BYTES:
        raise DefinitionError("INVALID_INPUT")
    try:
        prompt = raw.decode("utf-8")
    except UnicodeDecodeError:
        raise DefinitionError("INVALID_INPUT") from None
    if len(system) + len(prompt) > MODEL_INPUT_LIMIT_CHARS:
        raise DefinitionError("INVALID_INPUT")
    return prompt


def _version() -> str:
    path = Path(__file__).resolve().parents[1] / "pyproject.toml"
    try:
        with path.open("rb") as source:
            return tomllib.load(source).get("project", {}).get("version", "unknown")
    except FileNotFoundError:
        return "unknown"


def _prepare(source: BundleSource, request: RunRequest) -> tuple[dict, bytes]:
    if request.request_id is not None:
        validate_request_id(request.request_id)
    if request.model is not None:
        validate_model_option(request.model)
    if request.timeout_s is not None and (
        type(request.timeout_s) is not int or not 1 <= request.timeout_s <= 3600
    ):
        raise DefinitionError("USAGE")
    bundle = source.get_bundle(request.definition_id, request.revision)
    return parse_and_validate_bundle(bundle)


def run(
    source: BundleSource, request: RunRequest, settings: ModelSettings, model: Model | None = None
) -> tuple[dict, int]:
    definition, canonical = _prepare(source, request)
    config = definition["native_config"]
    selection = _authorize(config, config.get("model"), request.model, settings.provider_id)
    return _execute(request, settings, model, config, canonical, selection)


def _execute(
    request: RunRequest,
    settings: ModelSettings,
    model: Model | None,
    config: dict,
    canonical: bytes,
    selection: tuple[str, str],
) -> tuple[dict, int]:
    name, variant = selection
    prompt = _decode_prompt(request.prompt, config["system"])
    if request.timeout_s is not None:
        settings = replace(settings, timeout_s=request.timeout_s)
    if model is None:
        model = HttpModel(settings)
    call = ModelRequest(config["system"], prompt, name, settings.output_limit, variant)
    run_id = str(uuid.uuid4())
    record = {
        "schema_version": 1,
        "run_id": run_id,
        "request_id": request.request_id if request.request_id is not None else run_id,
        "definition_id": request.definition_id,
        "definition_revision": request.revision,
        "definition_digest": hashlib.sha256(canonical).hexdigest(),
        "harness": {"id": "ai-compose-kit", "version": _version()},
        "model": _model_ref(settings.provider_id, name, variant),
        "tool_policy": "deny-all",
        "request": {
            "model": name,
            "reasoning_effort": variant,
            "max_tokens": settings.output_limit,
            "temperature": 0.1,
            "prompt_sha256": hashlib.sha256(request.prompt).hexdigest(),
            "prompt_chars": len(prompt),
        },
        "created_at": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
    }
    try:
        result = model.complete(call)
    except ModelError as error:
        result = error
        timed_out = error.code == "runtime-timeout"
        record.update(status="timed_out" if timed_out else "failed", error=_MODEL_ERRORS[error.code])
        exit_code = 6 if timed_out else 4
    else:
        record.update(status="succeeded", error=None, output=result.text)
        exit_code = 0
    record.update(
        finish_reason=result.finish_reason,
        response_model=result.model,
        usage=result.usage,
        reasoning_chars=result.reasoning_chars,
        elapsed_ms=result.elapsed_ms,
        attempt_log=[asdict(entry) for entry in result.attempt_log],
        attempts=result.attempts,
    )
    return record, exit_code
