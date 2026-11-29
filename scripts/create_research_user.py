"""Create or reset the research database user. Safe to run again.

    uv run alembic upgrade head
    uv run python scripts/create_research_user.py

It can't read the original open interest table. Its password is saved as
RESEARCH_DB_PASSWORD in .env and never printed.
"""

import secrets

from dotenv import dotenv_values

from signalbot.config import PROJECT_ROOT, DatabaseSettings, ResearchDatabaseSettings
from signalbot.db.readonly import ensure_research_role, require_research_login
from signalbot.db.session import make_engine

ENV_FILE = PROJECT_ROOT / ".env"
KEY = "RESEARCH_DB_PASSWORD"


def main() -> None:
    existing = dotenv_values(ENV_FILE).get(KEY)
    password = existing or secrets.token_hex(24)
    settings = DatabaseSettings()
    research = ResearchDatabaseSettings(password=password)

    engine = make_engine(settings.url())
    try:
        ensure_research_role(engine, research.user, password)
    finally:
        engine.dispose()

    if not existing:
        text = ENV_FILE.read_text(encoding="utf-8")
        lines = [line for line in text.splitlines() if not line.startswith(f"{KEY}=")]
        lines += ["", "# --- Research: read-only, without original open interest ---"]
        lines.append(f"{KEY}={password}")
        ENV_FILE.write_text("\n".join(lines) + "\n", encoding="utf-8")

    check = make_engine(research.url())
    try:
        require_research_login(check)
    finally:
        check.dispose()
    print(f"{research.user} is ready; {'kept' if existing else 'saved'} {KEY} in .env")


if __name__ == "__main__":
    main()
