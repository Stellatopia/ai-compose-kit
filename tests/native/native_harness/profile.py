"""Required-input native profile: operator-recorded, never assumed by the harness.

The specification, test design and architecture note do not fix these values, so every key is a
required input without a default. ``profile.template.json`` records every key as ``null``; the
loader refuses an unset key and any key outside the closed set. Source-pinned constants (the
pinned upstream commit, the supported harness version) are compared against the profile, never
read from it.
"""

from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from native_harness.refusal import PreconditionFailure, require

# Architecture note, "Selected delivery and reuse": pinned upstream OpenCode v2.5.0 commit.
PINNED_UPSTREAM_COMMIT = "e6b216fd824d02493c7696e0dd012ddead3e6135"
HARNESS_ID = "opencode"
PROFILE_VERSION = 1
# Normalized terminal tokens a native event may carry; cancelled/timed_out come from the driver.
GRAMMAR_TERMINAL_TOKENS = ("succeeded", "failed")
RESPONSE_MODES = ("json", "sse")

KEYS = (
    "profile_version",
    "harness_id",
    "harness_version",
    "upstream_commit",
    "binary_host_path",
    "binary_sha256",
    "binary_container_path",
    "binary_version_recorded",
    "podman_version",
    "image_reference",
    "image_python",
    "image_uid",
    "image_gid",
    "root_config_relative_path",
    "root_config_template",
    "denied_actions",
    "native_flags",
    "runtime_dir",
    "lease_entries_during_run",
    "stale_daemon_sockets",
    "session_id_prefix",
    "session_id_length",
    "session_id_alphabet",
    "grammar",
    "provider_request_path",
    "provider_response_mode",
)
GRAMMAR_KEYS = (
    "session_id_path",
    "type_path",
    "text_event_type",
    "text_path",
    "tool_event_type",
    "tool_name_path",
    "tool_status_path",
    "terminal_types",
    "usage_path",
)

_SHA256 = re.compile(r"\A[0-9a-f]{64}\Z")
_COMMIT = re.compile(r"\A[0-9a-f]{40}\Z")
_IMAGE = re.compile(r"\A[A-Za-z0-9][A-Za-z0-9._:/-]*@sha256:[0-9a-f]{64}\Z")
_ALPHABET = re.compile(r"\A[a-z0-9]{8,}\Z")
_VERSION = re.compile(r"\A\d+\.\d+\.\d+\Z")


@dataclass(frozen=True)
class Grammar:
    """Where the captured native JSONL carries the session id, terminal outcome, text and usage."""

    session_id_path: tuple[str, ...]
    type_path: tuple[str, ...]
    text_event_type: str
    text_path: tuple[str, ...]
    tool_event_type: str
    tool_name_path: tuple[str, ...]
    tool_status_path: tuple[str, ...]
    terminal_types: tuple[tuple[str, str], ...]
    usage_path: tuple[str, ...]


@dataclass(frozen=True)
class NativeProfile:
    """Every unverified detail of the pinned harness and its containment, recorded by an operator."""

    harness_id: str
    harness_version: str
    upstream_commit: str
    binary_host_path: str
    binary_sha256: str
    binary_container_path: str
    binary_version_recorded: str
    podman_version: str
    image_reference: str
    image_python: str
    image_uid: int
    image_gid: int
    root_config_relative_path: str
    root_config_template: dict[str, Any]
    denied_actions: tuple[str, ...]
    native_flags: dict[str, str]
    runtime_dir: str
    lease_entries_during_run: tuple[str, ...]
    stale_daemon_sockets: tuple[str, ...]
    session_id_prefix: str
    session_id_length: int
    session_id_alphabet: str
    grammar: Grammar
    provider_request_path: str
    provider_response_mode: str

    @classmethod
    def load(cls, path: str | os.PathLike[str] | None) -> NativeProfile:
        require(
            path is not None and str(path) != "",
            "PROFILE_NOT_SELECTED",
            "AICOMPOSEKIT_NATIVE_PROFILE must name the filled native profile JSON file",
        )
        file = Path(path)
        require(file.is_file(), "PROFILE_NOT_READABLE", f"native profile is not a file: {file}")
        try:
            document = json.loads(file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            raise PreconditionFailure("PROFILE_NOT_READABLE", f"native profile is not JSON: {file}") from None
        require(isinstance(document, dict), "PROFILE_MALFORMED", "native profile must be a JSON object")
        missing = sorted(set(KEYS) - set(document))
        require(not missing, "PROFILE_INCOMPLETE", "keys not recorded: " + ", ".join(missing))
        extra = sorted(set(document) - set(KEYS))
        require(not extra, "PROFILE_MALFORMED", "unknown keys: " + ", ".join(extra))
        unset = sorted(key for key, value in document.items() if value is None)
        require(
            not unset,
            "PROFILE_INCOMPLETE",
            "required inputs not recorded (null): " + ", ".join(unset),
        )
        expect_profile(document["profile_version"] == PROFILE_VERSION, "profile_version")
        expect_profile(document["harness_id"] == HARNESS_ID, "harness_id")
        return cls._build(document)

    @classmethod
    def _build(cls, document: dict[str, Any]) -> NativeProfile:
        def text(key: str) -> str:
            value = document[key]
            expect_profile(isinstance(value, str) and value.strip() != "" and "\x00" not in value, key)
            return value

        def absolute(key: str) -> str:
            value = text(key)
            expect_profile(value.startswith("/"), key)
            return value

        def path_list(key: str) -> tuple[str, ...]:
            value = document[key]
            expect_profile(
                isinstance(value, list) and value and all(isinstance(item, str) and item for item in value),
                key,
            )
            return tuple(value)

        def number(key: str) -> int:
            value = document[key]
            expect_profile(isinstance(value, int) and not isinstance(value, bool) and value > 0, key)
            return value

        def regex(key: str, pattern: re.Pattern[str]) -> str:
            value = text(key)
            expect_profile(pattern.fullmatch(value) is not None, key)
            return value

        template = document["root_config_template"]
        expect_profile(isinstance(template, dict) and template, "root_config_template")
        flags = document["native_flags"]
        expect_profile(
            isinstance(flags, dict)
            and all(isinstance(k, str) and isinstance(v, str) for k, v in flags.items()),
            "native_flags",
        )
        denied = document["denied_actions"]
        expect_profile(isinstance(denied, list) and "*" in denied, "denied_actions")
        expect_profile(document["provider_response_mode"] in RESPONSE_MODES, "provider_response_mode")
        grammar = document["grammar"]
        expect_profile(isinstance(grammar, dict) and set(grammar) == set(GRAMMAR_KEYS), "grammar")
        terminals = grammar["terminal_types"]
        expect_profile(
            isinstance(terminals, dict)
            and terminals
            and set(terminals.values()) <= set(GRAMMAR_TERMINAL_TOKENS),
            "grammar.terminal_types",
        )
        relative = text("root_config_relative_path")
        expect_profile(
            not relative.startswith("/") and ".." not in relative.split("/"), "root_config_relative_path"
        )
        return cls(
            harness_id=text("harness_id"),
            harness_version=regex("harness_version", _VERSION),
            upstream_commit=regex("upstream_commit", _COMMIT),
            binary_host_path=absolute("binary_host_path"),
            binary_sha256=regex("binary_sha256", _SHA256),
            binary_container_path=absolute("binary_container_path"),
            binary_version_recorded=regex("binary_version_recorded", _VERSION),
            podman_version=regex("podman_version", _VERSION),
            image_reference=regex("image_reference", _IMAGE),
            image_python=absolute("image_python"),
            image_uid=number("image_uid"),
            image_gid=number("image_gid"),
            root_config_relative_path=relative,
            root_config_template=template,
            denied_actions=tuple(denied),
            native_flags=dict(flags),
            runtime_dir=absolute("runtime_dir"),
            lease_entries_during_run=tuple(_string_list(document, "lease_entries_during_run")),
            stale_daemon_sockets=tuple(_string_list(document, "stale_daemon_sockets")),
            session_id_prefix=text("session_id_prefix"),
            session_id_length=number("session_id_length"),
            session_id_alphabet=regex("session_id_alphabet", _ALPHABET),
            grammar=Grammar(
                session_id_path=_grammar_path(grammar, "session_id_path"),
                type_path=_grammar_path(grammar, "type_path"),
                text_event_type=_grammar_text(grammar, "text_event_type"),
                text_path=_grammar_path(grammar, "text_path"),
                tool_event_type=_grammar_text(grammar, "tool_event_type"),
                tool_name_path=_grammar_path(grammar, "tool_name_path"),
                tool_status_path=_grammar_path(grammar, "tool_status_path"),
                terminal_types=tuple(sorted(terminals.items())),
                usage_path=_grammar_path(grammar, "usage_path"),
            ),
            provider_request_path=text("provider_request_path"),
            provider_response_mode=document["provider_response_mode"],
        )


def expect_profile(condition: object, key: str) -> None:
    require(condition, "PROFILE_MALFORMED", f"{key} is not of the required shape")


def _string_list(document: dict[str, Any], key: str) -> list[str]:
    value = document[key]
    expect_profile(isinstance(value, list) and all(isinstance(item, str) and item for item in value), key)
    return value


def _grammar_path(grammar: dict[str, Any], key: str) -> tuple[str, ...]:
    value = grammar[key]
    expect_profile(
        isinstance(value, list) and value and all(isinstance(item, str) and item for item in value), key
    )
    return tuple(value)


def _grammar_text(grammar: dict[str, Any], key: str) -> str:
    value = grammar[key]
    expect_profile(isinstance(value, str) and value != "", key)
    return value
