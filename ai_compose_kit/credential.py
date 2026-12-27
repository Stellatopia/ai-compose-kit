"""Read one credential for one model attempt."""

import os
import subprocess
from collections.abc import Mapping, Sequence

CREDENTIAL_ENV = (
    "PATH",
    "LANG",
    "LC_ALL",
    "LC_CTYPE",
    "TZ",
    "HOME",
    "USER",
    "XDG_CONFIG_HOME",
    "XDG_DATA_HOME",
    "XDG_CACHE_HOME",
    "XDG_STATE_HOME",
)


def read_key(token_command: Sequence[str], env: Mapping[str, str] | None = None) -> str:
    from .model import ModelError

    source = os.environ if env is None else env
    allowed = {name: source[name] for name in CREDENTIAL_ENV if name in source}
    try:
        result = subprocess.run(
            token_command,
            env=allowed,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            timeout=60,
            check=True,
        )
        key = result.stdout.decode("utf-8").strip()
    except (OSError, ValueError, subprocess.SubprocessError):
        raise ModelError("runtime-unavailable", "Credential command failed") from None
    if not key or not key.isascii() or not key.isprintable():
        raise ModelError("runtime-unavailable", "Empty or invalid credential")
    return key
