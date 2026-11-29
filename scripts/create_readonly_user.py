"""Create or reset the Postgres MCP's read-only user. Safe to run again.

    uv run python scripts/create_readonly_user.py

Its connection string is saved as DATABASE_URI in .env and never printed.
"""

import secrets

from dotenv import dotenv_values
from sqlalchemy import make_url

from signalbot.config import PROJECT_ROOT, DatabaseSettings
from signalbot.db.readonly import ensure_readonly_role
from signalbot.db.session import make_engine

ROLE = "signalbot_readonly"
ENV_FILE = PROJECT_ROOT / ".env"


def main() -> None:
    settings = DatabaseSettings()
    existing = dotenv_values(ENV_FILE).get("DATABASE_URI")
    if existing:
        url = make_url(existing)
        if url.username != ROLE or not url.password:
            raise SystemExit(f"DATABASE_URI in .env must use {ROLE} and include a password")
        password = str(url.password)
    else:
        password = secrets.token_hex(24)

    engine = make_engine(settings.url())
    try:
        ensure_readonly_role(engine, ROLE, password)
    finally:
        engine.dispose()

    if existing:
        print(f"{ROLE} is ready; kept DATABASE_URI in .env")
        return
    uri = f"postgresql://{ROLE}:{password}@{settings.host}:{settings.port}/{settings.db}"
    text = ENV_FILE.read_text(encoding="utf-8")
    lines = [line for line in text.splitlines() if not line.startswith("DATABASE_URI=")]
    lines += ["", "# --- Postgres MCP: read-only user ---", f"DATABASE_URI={uri}"]
    ENV_FILE.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"{ROLE} is ready; saved DATABASE_URI to .env")


if __name__ == "__main__":
    main()
