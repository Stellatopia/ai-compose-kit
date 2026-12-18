"""Generated effective policy for one Run (F24-02): deny-all root configuration, allowlisted
environment and the admitted session identity.

The *schema* of the pinned version's root configuration is not fixed by the sources, so the
operator records a template in the native profile; this module substitutes the runtime-only
synthetic canary, binds the template to the loopback provider by contract, and verifies the
result structurally denies every tool and side-effect capability and carries no plugin, MCP,
skill or instruction source. Executed on the host and inside the containment.
"""

from __future__ import annotations

import copy
import hashlib
import json
import re
import secrets
from typing import TYPE_CHECKING, Any

from .refusal import require

if TYPE_CHECKING:  # host-side typing only; never imported inside the containment
    from .profile import NativeProfile

CANARY_PLACEHOLDER = "{{CANARY}}"
PORT_PLACEHOLDER = "{{PORT}}"
LOOPBACK_BASE_PREFIX = "http://127.0.0.1:" + PORT_PLACEHOLDER
FORBIDDEN_CONFIG_KEYS = ("plugin", "plugins", "mcp", "skills", "instructions")
NON_DENY_EFFECTS = ("allow", "ask")
SECRET_LIKE_KEY = re.compile(r"KEY|TOKEN|SECRET|PASSWORD|CREDENTIAL|AUTH", re.IGNORECASE)
ENVIRONMENT_KEY = re.compile(r"\A[A-Z][A-Z0-9_]*\Z")
ENV_KEYS = (
    "CI",
    "HOME",
    "LANG",
    "LC_ALL",
    "NO_COLOR",
    "PATH",
    "TERM",
    "TMPDIR",
    "XDG_CACHE_HOME",
    "XDG_CONFIG_HOME",
    "XDG_DATA_HOME",
    "XDG_RUNTIME_DIR",
    "XDG_STATE_HOME",
)
PATH_VALUE = "/usr/local/bin:/usr/bin:/bin"
AMBIENT_ROOT = "/ack/ambient"
PROJECT_DIR = AMBIENT_ROOT + "/project"


def container_layout(profile: NativeProfile) -> dict[str, str]:
    """The generated directory layout inside the containment; nothing comes from the image."""
    home = "/ack/home"
    return {
        "home": home,
        "config": home + "/config",
        "data": home + "/data",
        "cache": home + "/cache",
        "state": home + "/state",
        "runtime": profile.runtime_dir,
        "tmp": "/tmp",
        "project": PROJECT_DIR,
        "root_config": home + "/config/" + profile.root_config_relative_path,
    }


def allowlisted_environment(profile: NativeProfile) -> dict[str, str]:
    """Exactly what one Run needs: no ambient variable, path or credential reaches the child."""
    layout = container_layout(profile)
    env = {
        "PATH": PATH_VALUE,
        "HOME": layout["home"],
        "XDG_CONFIG_HOME": layout["config"],
        "XDG_DATA_HOME": layout["data"],
        "XDG_CACHE_HOME": layout["cache"],
        "XDG_STATE_HOME": layout["state"],
        "XDG_RUNTIME_DIR": layout["runtime"],
        "TMPDIR": layout["tmp"],
        "LANG": "C.UTF-8",
        "LC_ALL": "C.UTF-8",
        "CI": "1",
        "TERM": "dumb",
        "NO_COLOR": "1",
    }
    require(sorted(env) == list(ENV_KEYS), "ENVIRONMENT_ALLOWLIST", "generated environment key set drifted")
    for key, value in sorted(profile.native_flags.items()):
        require(
            ENVIRONMENT_KEY.fullmatch(key) is not None
            and key not in env
            and SECRET_LIKE_KEY.search(key) is None,
            "NATIVE_FLAG_REFUSED",
            f"native flag {key!r} collides with the allowlist, is not an upper-case identifier or is credential-like",
        )
        require(
            value != "" and "\x00" not in value,
            "NATIVE_FLAG_REFUSED",
            f"native flag {key!r} has an empty value",
        )
        env[key] = value
    return dict(sorted(env.items()))


def parse_model(model: str) -> tuple[str, str]:
    """``provider/model[#variant]`` of the F16 short form -> ``(provider, model)``."""
    provider, separator, rest = model.partition("/")
    name = rest.partition("#")[0]
    require(
        separator == "/" and provider != "" and name != "",
        "MODEL_FORM",
        f"model is not provider/model: {model!r}",
    )
    return provider, name


def render_root_config(profile: NativeProfile, *, credential: str, model: str) -> str:
    """The per-Run root configuration: template + runtime-only canary, bound to loopback, deny-all."""
    require(credential != "", "CANARY_REQUIRED", "the synthetic provider credential is required")
    config = copy.deepcopy(profile.root_config_template)
    providers = config.get("provider")
    require(
        isinstance(providers, dict), "ROOT_CONFIG_CONTRACT", "root config template has no provider object"
    )
    provider_id, model_name = parse_model(model)
    entry = providers.get(provider_id)
    require(isinstance(entry, dict), "ROOT_CONFIG_CONTRACT", f"template declares no provider {provider_id!r}")
    options = entry.get("options")
    require(
        isinstance(options, dict), "ROOT_CONFIG_CONTRACT", f"provider {provider_id!r} has no options object"
    )
    base_url = options.get("baseURL")
    require(
        isinstance(base_url, str) and base_url.startswith(LOOPBACK_BASE_PREFIX),
        "ROOT_CONFIG_CONTRACT",
        f"provider {provider_id!r} baseURL must start with {LOOPBACK_BASE_PREFIX!r}",
    )
    require(
        options.get("apiKey") == CANARY_PLACEHOLDER,
        "ROOT_CONFIG_CONTRACT",
        f"provider {provider_id!r} apiKey must be exactly {CANARY_PLACEHOLDER!r}",
    )
    models = entry.get("models")
    require(
        isinstance(models, dict) and model_name in models,
        "ROOT_CONFIG_CONTRACT",
        f"template declares no model {model!r}",
    )
    options["apiKey"] = credential
    verify_deny_all(config, profile)
    return json.dumps(config, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def render_final_config(root_config_text: str, port: int) -> str:
    """Substitute the loopback provider port chosen by the provider (bound to ``127.0.0.1:0``)."""
    require(
        PORT_PLACEHOLDER in root_config_text,
        "ROOT_CONFIG_CONTRACT",
        "root config carries no port placeholder",
    )
    return root_config_text.replace(PORT_PLACEHOLDER, str(port))


def verify_deny_all(config: dict[str, Any], profile: NativeProfile) -> None:
    """Structural deny-all verification; anything it cannot establish is a refusal, not a bypass."""
    permission = config.get("permission")
    require(
        isinstance(permission, dict) and permission,
        "POLICY_NOT_DENY_ALL",
        "root config has no permission object",
    )
    require(
        all(value == "deny" for value in permission.values()),
        "POLICY_NOT_DENY_ALL",
        "a permission entry is not deny",
    )
    require("*" in permission, "POLICY_NOT_DENY_ALL", "the wildcard permission is not denied")
    missing = sorted(set(profile.denied_actions) - set(permission))
    require(
        not missing, "POLICY_NOT_DENY_ALL", "denied actions absent from the template: " + ", ".join(missing)
    )
    for key, value in _walk(config):
        leaf = key.rpartition(".")[2]
        require(
            leaf not in FORBIDDEN_CONFIG_KEYS, "POLICY_NOT_DENY_ALL", f"root config carries nested {key!r}"
        )
        require(
            not (isinstance(value, str) and value in NON_DENY_EFFECTS),
            "POLICY_NOT_DENY_ALL",
            f"{key!r} grants {value!r}",
        )
        require(
            not (isinstance(value, str) and CANARY_PLACEHOLDER in value),
            "ROOT_CONFIG_CONTRACT",
            f"{key!r} keeps the canary placeholder",
        )
        if SECRET_LIKE_KEY.search(leaf) is not None:
            require(
                key.endswith(".options.apiKey") and isinstance(value, str) and value != "",
                "AMBIENT_CREDENTIAL",
                f"unexpected credential-like key {key!r}",
            )


def _walk(node: dict[str, Any], prefix: str = "") -> list[tuple[str, Any]]:
    pairs = []
    for key, value in node.items():
        pairs.append((prefix + key, value))
        if isinstance(value, dict):
            pairs.extend(_walk(value, prefix + key + "."))
        elif isinstance(value, list):
            for item in value:
                if isinstance(item, dict):
                    pairs.extend(_walk(item, prefix + key + "."))
    return pairs


def session_id(profile: NativeProfile) -> str:
    """The session the driver admits: generated here so events can be correlated to it."""
    return profile.session_id_prefix + "".join(
        secrets.choice(profile.session_id_alphabet) for _ in range(profile.session_id_length)
    )


def harness_argv(model: str, session: str) -> list[str]:
    """The process contract of the specification: ``run --format json --standalone``, prompt on stdin."""
    return ["run", "--format", "json", "--standalone", "--session", session, "--model", model]


def stable_digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()
