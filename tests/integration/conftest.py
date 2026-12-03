"""A throwaway TimescaleDB database per test run. Never touches collected data."""

import uuid
from collections.abc import Iterator

import pytest
from pydantic import ValidationError
from sqlalchemy import URL, Engine, text
from sqlalchemy.exc import OperationalError

from signalbot.config import DatabaseSettings
from signalbot.db.models import Base
from signalbot.db.repository import Repository
from signalbot.db.session import make_engine, migrate


TEST_PREFIX = "signalbot_test_"


def require_test_database(url: URL, real: str) -> None:
    """Refuse anything that isn't a temporary test database. Alembic must never touch
    the real one: it may be at a later migration made elsewhere."""
    name = url.database or ""
    if name == real or not name.startswith(TEST_PREFIX) or len(name) <= len(TEST_PREFIX):
        raise RuntimeError(f"refusing to use {name!r}: it isn't a temporary test database")


def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    for item in items:
        if "integration" in item.path.parts:
            item.add_marker(pytest.mark.integration)


@pytest.fixture(scope="session")
def database_url() -> Iterator[URL]:
    try:
        settings = DatabaseSettings()
    except ValidationError:
        pytest.skip("no database password: create .env first")
    name = f"{TEST_PREFIX}{uuid.uuid4().hex[:12]}"
    url = settings.url(name)
    require_test_database(url, settings.db)  # before anything is created or migrated
    admin = make_engine(settings.url("postgres")).execution_options(isolation_level="AUTOCOMMIT")
    try:
        with admin.connect() as connection:
            connection.execute(text(f'CREATE DATABASE "{name}"'))
    except OperationalError:
        pytest.skip("database not running: docker compose up -d --wait")
    try:
        yield url
    finally:
        with admin.connect() as connection:
            connection.execute(text(f'DROP DATABASE "{name}" WITH (FORCE)'))
        admin.dispose()


@pytest.fixture(scope="session")
def engine(database_url: URL) -> Iterator[Engine]:
    require_test_database(database_url, DatabaseSettings().db)
    migrate(database_url)
    engine = make_engine(database_url)
    yield engine
    engine.dispose()


@pytest.fixture
def repo(engine: Engine) -> Repository:
    names = ", ".join(table.name for table in Base.metadata.sorted_tables)
    with engine.begin() as connection:
        assert connection.scalar(text("SELECT current_database()")).startswith("signalbot_test_")
        connection.execute(text(f"TRUNCATE {names} RESTART IDENTITY CASCADE"))
    return Repository(engine)
