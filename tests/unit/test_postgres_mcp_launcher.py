"""The MCP must only ever receive the read-only connection string."""

import importlib.util
import json
from pathlib import Path

import pytest

from signalbot.config import PROJECT_ROOT

spec = importlib.util.spec_from_file_location(
    "postgres_mcp_launcher", PROJECT_ROOT / "scripts" / "postgres_mcp.py"
)
launcher = importlib.util.module_from_spec(spec)
spec.loader.exec_module(launcher)

URI = "postgresql://signalbot_readonly:secret@127.0.0.1:5432/crypto_signals"


def test_no_other_secrets_or_database_settings_are_passed_on() -> None:
    environment = launcher.child_environment(
        URI,
        {
            "PATH": "x",
            "POSTGRES_PASSWORD": "owner",
            "PGPASSWORD": "owner",
            "RESEARCH_DB_PASSWORD": "research",
            "PGOPTIONS": "-c x=y",
            "TELEGRAM_BOT_TOKEN": "token",
            "DATABASE_URI": "postgresql://crypto:owner@host/db",
            "OPENAI_API_KEY": "key",
        },
    )
    assert environment == {"PATH": "x", "DATABASE_URI": URI, "UV_NO_ENV_FILE": "1"}


def test_command_is_pinned_and_restricted() -> None:
    command = launcher.command()
    assert "postgres-mcp==0.3.0" in command
    assert command[-1] == "--access-mode=restricted"
    assert "secret" not in " ".join(command)
    constraints = (launcher.TOOL / "constraints.txt").read_text(encoding="utf-8")
    pins = [
        line
        for line in constraints.splitlines()
        if line.strip() and not line.lstrip().startswith("#")
    ]
    assert "pglast==7.20" in pins
    assert all("==" in pin for pin in pins)


@pytest.mark.parametrize(
    "content",
    [
        "",
        "DATABASE_URI=",
        "DATABASE_URI=postgresql://crypto:owner@127.0.0.1:5432/crypto_signals",
        "# DATABASE_URI=" + URI,
    ],
)
def test_refuses_to_start_without_the_readonly_user(
    content: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys
) -> None:
    (tmp_path / ".env").write_text(content, encoding="utf-8")
    monkeypatch.setattr(launcher, "ROOT", tmp_path)
    monkeypatch.setattr(launcher.subprocess, "run", lambda *a, **k: pytest.fail("started"))
    assert launcher.main() == 1
    output = capsys.readouterr()
    assert output.out == ""
    assert "owner" not in output.err


def test_config_has_no_credentials_and_pins_every_server() -> None:
    text = (PROJECT_ROOT / ".mcp.json").read_text(encoding="utf-8")
    assert "postgresql://" not in text
    servers = json.loads(text)["mcpServers"]
    assert servers["postgres"]["args"][-1] == "scripts/postgres_mcp.py"
    assert "ccxt-mcp@0.1.3" in servers["ccxt"]["args"]
    assert "@upstash/context7-mcp@4.9.1" in servers["context7"]["args"]
