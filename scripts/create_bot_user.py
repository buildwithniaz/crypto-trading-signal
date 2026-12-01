"""Create or reset the Telegram bot's database user. Safe to run again.

    uv run alembic upgrade head
    uv run python scripts/create_bot_user.py

It can write only to the bot's own tables, can't delete anything and can't read
open interest values. Its password is saved as BOT_DB_PASSWORD in .env and
never printed.
"""

import secrets

from dotenv import dotenv_values

from signalbot.config import PROJECT_ROOT, BotDatabaseSettings, DatabaseSettings
from signalbot.db.readonly import ensure_bot_role, require_bot_login
from signalbot.db.session import make_engine

ENV_FILE = PROJECT_ROOT / ".env"
KEY = "BOT_DB_PASSWORD"


def main() -> None:
    existing = dotenv_values(ENV_FILE).get(KEY)
    password = existing or secrets.token_hex(24)
    settings = DatabaseSettings()
    bot = BotDatabaseSettings(password=password)

    engine = make_engine(settings.url())
    try:
        ensure_bot_role(engine, bot.user, password)
    finally:
        engine.dispose()

    if not existing:
        text = ENV_FILE.read_text(encoding="utf-8")
        lines = [line for line in text.splitlines() if not line.startswith(f"{KEY}=")]
        lines += ["", "# --- Telegram bot's database login ---", f"{KEY}={password}"]
        ENV_FILE.write_text("\n".join(lines) + "\n", encoding="utf-8")

    check = make_engine(bot.url())
    try:
        require_bot_login(check)
    finally:
        check.dispose()
    print(f"{bot.user} is ready; {'kept' if existing else 'saved'} {KEY} in .env")


if __name__ == "__main__":
    main()
