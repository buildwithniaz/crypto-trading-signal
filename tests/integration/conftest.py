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
    name = f"signalbot_test_{uuid.uuid4().hex[:12]}"
    admin = make_engine(settings.url("postgres")).execution_options(isolation_level="AUTOCOMMIT")
    try:
        with admin.connect() as connection:
            connection.execute(text(f'CREATE DATABASE "{name}"'))
    except OperationalError:
        pytest.skip("database not running: docker compose up -d --wait")
    try:
        yield settings.url(name)
    finally:
        with admin.connect() as connection:
            connection.execute(text(f'DROP DATABASE "{name}" WITH (FORCE)'))
        admin.dispose()


@pytest.fixture(scope="session")
def engine(database_url: URL) -> Iterator[Engine]:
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
