"""Opt-in selection from the trusted host's grants for one application task."""

from ai_compose_kit.definition import validate_definition_id, validate_revision
from ai_compose_kit.errors import DefinitionError
from ai_compose_kit.model import Model, ModelSettings
from ai_compose_kit.run import BundleSource, RunRequest, _authorize, _execute, _model_ref, _prepare


def run_for_application(
    source: BundleSource,
    request: RunRequest,
    settings: ModelSettings,
    model: Model,
    *,
    application_id: str,
    allowed: frozenset[str],
) -> tuple[dict, int]:
    """Use request.model if present, otherwise the definition's suggestion.

    The host supplies the current scope, exact provider/model#effort grants
    and matching adapter. A refusal raises DefinitionError before completion.
    """
    if (
        not isinstance(application_id, str)
        or not application_id.strip()
        or not isinstance(allowed, frozenset)
    ):
        raise DefinitionError("USAGE")
    validate_definition_id(request.definition_id)
    validate_revision(request.revision)
    definition, canonical = _prepare(source, request)
    if (definition["definition_id"], definition["revision"]) != (request.definition_id, request.revision):
        raise DefinitionError("UNAUTHORIZED")

    config = definition["native_config"]
    reference = request.model if request.model is not None else config.get("model")
    selection = _authorize(config, reference, request.model, settings.provider_id)
    if _model_ref(settings.provider_id, *selection) not in allowed or model is None:
        raise DefinitionError("UNAUTHORIZED")

    record, code = _execute(request, settings, model, config, canonical, selection)
    record["application_id"] = application_id
    return record, code
