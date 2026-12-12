"""Explicit operator migration command; never invoked by normal import or read.

Non-behavior scaffold for the AI-F16 protected test baseline (CP2 pending).
"""

import sys
from pathlib import Path

MIGRATIONS = Path(__file__).with_name("migrations")


def apply(conninfo: str, migrations_dir: Path | None = None) -> list[str]:
    raise NotImplementedError("AI-F16 product behavior is not implemented: migrate.apply")


def main(argv: list[str] | None = None) -> int:
    raise NotImplementedError("AI-F16 product behavior is not implemented: cli.migrate")


if __name__ == "__main__":
    sys.exit(main())
