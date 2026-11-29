"""Alembic environment. Tests pass their own URL in config.attributes["url"]."""

from alembic import context

from signalbot.config import DatabaseSettings
from signalbot.db.models import Base
from signalbot.db.session import make_engine

if context.is_offline_mode():
    raise SystemExit("offline migrations are not supported")

url = context.config.attributes.get("url") or DatabaseSettings().url()
engine = make_engine(url)
with engine.connect() as connection:
    context.configure(connection=connection, target_metadata=Base.metadata)
    with context.begin_transaction():
        context.run_migrations()
engine.dispose()
