"""Start the read-only Postgres MCP. Started by .mcp.json.

Claude Code doesn't load .env for MCP servers. This passes the MCP only
DATABASE_URI (the read-only user), never the owner's password or other secrets.

Uses only the standard library. Nothing may be printed to stdout, because the
MCP uses it to communicate.
"""

import os
import subprocess
import sys
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]
TOOL = ROOT / "tools" / "postgres-mcp"
VERSION = "0.3.0"
ROLE = "signalbot_readonly"
# Set by mistake or by another tool, these could change which database is used.
BLOCKED_PREFIXES = ("POSTGRES_", "PG", "RESEARCH_", "TELEGRAM_", "DATABASE_", "OPENAI_")


def read_env(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        key, separator, value = line.strip().partition("=")
        if separator and not key.startswith("#"):
            values[key.strip()] = value.strip().strip("\"'")
    return values


def child_environment(uri: str, current: dict[str, str]) -> dict[str, str]:
    """The current environment without database settings or secrets, plus the URI."""
    kept = {
        key: value
        for key, value in current.items()
        if not key.upper().startswith(BLOCKED_PREFIXES)
    }
    # uv must not load .env itself, which would pass on every secret in it.
    return kept | {"DATABASE_URI": uri, "UV_NO_ENV_FILE": "1"}


def command() -> list[str]:
    return [
        "uvx",
        "--python", "3.12",
        "--from", f"postgres-mcp=={VERSION}",
        "--constraints", str(TOOL / "constraints.txt"),
        "--overrides", str(TOOL / "overrides.txt"),
        "postgres-mcp",
        "--access-mode=restricted",
    ]  # fmt: skip


def main() -> int:
    env_file = ROOT / ".env"
    uri = read_env(env_file).get("DATABASE_URI", "") if env_file.exists() else ""
    if urlsplit(uri).username != ROLE:
        print(
            f"DATABASE_URI in .env must use {ROLE}. "
            "Run: uv run python scripts/create_readonly_user.py",
            file=sys.stderr,
        )
        return 1
    environment = child_environment(uri, dict(os.environ))
    return subprocess.run(command(), env=environment, cwd=TOOL, check=False).returncode


if __name__ == "__main__":
    sys.exit(main())
