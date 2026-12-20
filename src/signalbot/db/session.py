"""Engine, migrations and the single-collector lock."""

from collections.abc import Callable, Iterator
from contextlib import AbstractContextManager, contextmanager

from alembic import command
from alembic.config import Config
from sqlalchemy import URL, Engine, create_engine, text
from sqlalchemy.exc import DBAPIError, InvalidRequestError

from signalbot.config import PROJECT_ROOT

# Arbitrary, but must stay the same: identifies our lock within the database.
COLLECTOR_LOCK_ID = 727_100_001
BOT_LOCK_ID = 727_100_002


class CollectorAlreadyRunning(RuntimeError):
    """Another process is already collecting into this database."""


class BotAlreadyRunning(RuntimeError):
    """Another copy of the Telegram bot is using this database."""


def make_engine(url: URL) -> Engine:
    return create_engine(
        url,
        pool_pre_ping=True,
        connect_args={"options": "-c timezone=UTC", "connect_timeout": 10},
    )


def migrate(url: URL) -> None:
    config = Config(str(PROJECT_ROOT / "alembic.ini"))
    config.attributes["url"] = url
    command.upgrade(config, "head")


class LockLost(RuntimeError):
    """The database connection holding our lock was lost, for example by a restart."""


def collector_lock(engine: Engine) -> AbstractContextManager[Callable[[], None]]:
    busy = CollectorAlreadyRunning("another collector is already running")
    return _lock(engine, COLLECTOR_LOCK_ID, busy)


def bot_lock(engine: Engine) -> AbstractContextManager[Callable[[], None]]:
    busy = BotAlreadyRunning("the bot is already running")
    return _lock(engine, BOT_LOCK_ID, busy)


@contextmanager
def _lock(
    engine: Engine, lock_id: int, busy: RuntimeError
) -> Iterator[Callable[[], None]]:
    """Hold a database lock; PostgreSQL releases it if this process dies.

    Yields a function that raises LockLost if the lock is no longer held.
    """
    with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as connection:
        params = {"id": lock_id}
        if not connection.scalar(text("SELECT pg_try_advisory_lock(:id)"), params):
            raise busy
        backend = connection.scalar(text("SELECT pg_backend_pid()"))

        def check() -> None:
            try:
                current = connection.scalar(text("SELECT pg_backend_pid()"))
            except DBAPIError as error:
                raise LockLost("lost the database lock; start this program again") from error
            if current != backend:  # reconnected, so the lock belongs to nobody
                raise LockLost("lost the database lock; start this program again")

        try:
            yield check
        finally:
            try:
                connection.execute(text("SELECT pg_advisory_unlock(:id)"), params)
            except (DBAPIError, InvalidRequestError):
                pass  # connection already gone, so PostgreSQL released the lock
