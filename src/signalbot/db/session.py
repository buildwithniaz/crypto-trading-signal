"""Engine, migrations and the single-collector lock."""

from collections.abc import Callable, Iterator
from contextlib import contextmanager

from alembic import command
from alembic.config import Config
from sqlalchemy import URL, Engine, create_engine, text
from sqlalchemy.exc import DBAPIError, InvalidRequestError

from signalbot.config import PROJECT_ROOT

# Arbitrary, but must stay the same: identifies our lock within the database.
COLLECTOR_LOCK_ID = 727_100_001


class CollectorAlreadyRunning(RuntimeError):
    """Another process is already collecting into this database."""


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


@contextmanager
def collector_lock(engine: Engine) -> Iterator[Callable[[], None]]:
    """Hold a database lock; PostgreSQL releases it if this process dies.

    Yields a function that raises LockLost if the lock is no longer held.
    """
    with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as connection:
        params = {"id": COLLECTOR_LOCK_ID}
        if not connection.scalar(text("SELECT pg_try_advisory_lock(:id)"), params):
            raise CollectorAlreadyRunning("another collector is already running")
        backend = connection.scalar(text("SELECT pg_backend_pid()"))

        def check() -> None:
            try:
                current = connection.scalar(text("SELECT pg_backend_pid()"))
            except DBAPIError as error:
                raise LockLost("lost the database lock; start the collector again") from error
            if current != backend:  # reconnected, so the lock belongs to nobody
                raise LockLost("lost the database lock; start the collector again")

        try:
            yield check
        finally:
            try:
                connection.execute(text("SELECT pg_advisory_unlock(:id)"), params)
            except (DBAPIError, InvalidRequestError):
                pass  # connection already gone, so PostgreSQL released the lock
