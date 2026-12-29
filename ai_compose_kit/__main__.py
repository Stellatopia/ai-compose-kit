"""Command-line composition root for AIComposeKit AI-F16."""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from typing import NoReturn

from ai_compose_kit.definition import MAX_DOCUMENT_BYTES, export_native, import_native, validate_bundle
from ai_compose_kit.errors import EXIT_CODES, DefinitionError
from ai_compose_kit.model import ModelError, ModelSettings
from ai_compose_kit.run import MAX_PROMPT_BYTES, RunRequest, run, validate_model_option, validate_request_id
from ai_compose_kit.store import MAX_LIST_LIMIT, RevisionStore


class _SanitizedArgumentParser(argparse.ArgumentParser):
    def error(self, message: str) -> NoReturn:
        raise DefinitionError("USAGE", "Invalid command-line usage")


_ASCII_INT_RE = re.compile(r"\A-?[0-9]+\Z", re.ASCII)


def _parse_int_arg(raw: str) -> int:
    if not _ASCII_INT_RE.fullmatch(raw):
        raise DefinitionError("USAGE", "Expected integer option")
    return int(raw)


def _parse_timeout(raw: str) -> int:
    try:
        seconds = _parse_int_arg(raw)
    except ValueError:
        raise DefinitionError("USAGE") from None
    if not 1 <= seconds <= 3600:
        raise DefinitionError("USAGE")
    return seconds


def _build_parser() -> _SanitizedArgumentParser:
    parser = _SanitizedArgumentParser(
        prog="python -m ai_compose_kit",
        description="Manage versioned agent definitions and OpenCode V2.5.0 native profiles.",
        allow_abbrev=False,
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_validate = sub.add_parser("validate", help="Validate a canonical bundle file", allow_abbrev=False)
    p_validate.add_argument("file", help="Path to JSON bundle file")

    p_import_bundle = sub.add_parser(
        "import-bundle", help="Import a canonical bundle into the revision store", allow_abbrev=False
    )
    p_import_bundle.add_argument("file", help="Path to JSON bundle file")

    p_import_native = sub.add_parser(
        "import-native", help="Import a standalone OpenCode V2.5.0 native document", allow_abbrev=False
    )
    p_import_native.add_argument("--name", required=True, help="Display name for the definition revision")
    p_import_native.add_argument(
        "--revision", required=True, type=_parse_int_arg, help="Explicit positive integer revision"
    )
    p_import_native.add_argument("file", help="Path to standalone native JSON file")

    p_list = sub.add_parser("list", help="List stored definition revisions", allow_abbrev=False)
    p_list.add_argument("--limit", type=_parse_int_arg, default=MAX_LIST_LIMIT, help="Page size (1-100)")
    p_list.add_argument("--after-id", default=None, help="Exclusive cursor definition_id")
    p_list.add_argument(
        "--after-revision", type=_parse_int_arg, default=None, help="Exclusive cursor revision"
    )

    p_export_bundle = sub.add_parser(
        "export-bundle", help="Export canonical bundle bytes for an exact revision", allow_abbrev=False
    )
    p_export_bundle.add_argument("--id", dest="definition_id", required=True, help="Definition ID")
    p_export_bundle.add_argument(
        "--revision", required=True, type=_parse_int_arg, help="Explicit positive integer revision"
    )

    p_export_native = sub.add_parser(
        "export-native",
        help="Export standalone OpenCode V2.5.0 native bytes for an exact revision",
        allow_abbrev=False,
    )
    p_export_native.add_argument("--id", dest="definition_id", required=True, help="Definition ID")
    p_export_native.add_argument(
        "--revision", required=True, type=_parse_int_arg, help="Explicit positive integer revision"
    )

    p_run = sub.add_parser("run", help="Run one stored revision with a prompt from stdin", allow_abbrev=False)
    p_run.add_argument("--id", dest="definition_id", required=True)
    p_run.add_argument("--revision", required=True, type=_parse_int_arg)
    p_run.add_argument("--request-id", type=validate_request_id)
    p_run.add_argument("--model", type=validate_model_option)
    p_run.add_argument("--timeout-s", type=_parse_timeout)

    return parser


def _read_file(path: str) -> bytes:
    try:
        with open(path, "rb") as handle:
            return handle.read(MAX_DOCUMENT_BYTES + 1)
    except (OSError, ValueError) as exc:
        raise DefinitionError("IO_ERROR", "Unable to read input file") from exc


def _require_store() -> RevisionStore:
    conninfo = os.environ.get("AICOMPOSEKIT_DATABASE_URL", "")
    if not conninfo.strip():
        raise DefinitionError("STORAGE_ERROR", "Runtime database configuration is required")
    return RevisionStore(conninfo)


def _write_json_stdout(obj: object) -> None:
    payload = (
        json.dumps(obj, ensure_ascii=False, separators=(",", ":"), sort_keys=True).encode("utf-8") + b"\n"
    )
    sys.stdout.buffer.write(payload)
    sys.stdout.buffer.flush()


def _write_bytes_stdout(data: bytes) -> None:
    sys.stdout.buffer.write(data)
    sys.stdout.buffer.flush()


def _run(argv: list[str]) -> int:
    parser = _build_parser()
    try:
        ns = parser.parse_args(argv)
    except SystemExit as exc:
        return 0 if exc.code == 0 else EXIT_CODES["USAGE"]

    if ns.command == "run":
        try:
            settings = ModelSettings.from_env()
        except ModelError:
            raise DefinitionError("MODEL_UNAVAILABLE") from None
        request = RunRequest(
            definition_id=ns.definition_id,
            revision=ns.revision,
            request_id=ns.request_id,
            model=ns.model,
            timeout_s=ns.timeout_s,
            prompt=sys.stdin.buffer.read(MAX_PROMPT_BYTES + 1),
        )
        record, exit_code = run(_require_store(), request, settings)
        _write_json_stdout(record)
        return exit_code

    if ns.command == "validate":
        validate_bundle(_read_file(ns.file))
        _write_json_stdout({"status": "validated"})
        return 0

    if ns.command == "list":
        has_id = ns.after_id is not None
        has_rev = ns.after_revision is not None
        if has_id != has_rev:
            raise DefinitionError("USAGE", "Cursor requires both --after-id and --after-revision")
        after = (ns.after_id, ns.after_revision) if has_id else None
        store = _require_store()
        items = store.list_revisions(limit=ns.limit, after=after)
        _write_json_stdout(items)
        return 0

    if ns.command == "import-bundle":
        store = _require_store()
        status = store.import_bundle(_read_file(ns.file))
        _write_json_stdout({"status": status})
        return 0

    if ns.command == "import-native":
        store = _require_store()
        bundle_bytes = import_native(_read_file(ns.file), name=ns.name, revision=ns.revision)
        status = store.import_bundle(bundle_bytes)
        _write_json_stdout({"status": status})
        return 0

    if ns.command == "export-bundle":
        store = _require_store()
        bundle_bytes = store.get_bundle(ns.definition_id, ns.revision)
        _write_bytes_stdout(bundle_bytes)
        return 0

    if ns.command == "export-native":
        store = _require_store()
        bundle_bytes = store.get_bundle(ns.definition_id, ns.revision)
        _write_bytes_stdout(export_native(bundle_bytes))
        return 0

    raise DefinitionError("USAGE", "Unknown command")


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    try:
        return _run(args)
    except DefinitionError as exc:
        err = json.dumps({"error": exc.code}, separators=(",", ":")) + "\n"
        sys.stderr.write(err)
        sys.stderr.flush()
        return EXIT_CODES.get(exc.code, 4)


if __name__ == "__main__":
    sys.exit(main())
