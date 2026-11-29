"""The read-only user must be refused even with the read-only default turned off."""

import uuid
from collections.abc import Iterator
from datetime import UTC, datetime
from decimal import Decimal

import psycopg
import pytest
from psycopg import errors, sql
from sqlalchemy import URL, Engine

from signalbot.db.readonly import ensure_readonly_role
from signalbot.db.repository import Repository, Series

SERIES = Series("candles", "binanceusdm", "BTC/USDT:USDT", "15m")
PASSWORD = "test-only-password"


@pytest.fixture
def role(engine: Engine) -> Iterator[str]:
    name = f"signalbot_test_ro_{uuid.uuid4().hex[:8]}"
    ensure_readonly_role(engine, name, PASSWORD)
    yield name
    connection = engine.raw_connection()
    try:
        with connection.driver_connection.cursor() as cursor:
            identifier = sql.Identifier(name)
            cursor.execute(sql.SQL("DROP OWNED BY {}").format(identifier))
            cursor.execute(sql.SQL("DROP ROLE {}").format(identifier))
        connection.commit()
    finally:
        connection.close()


@pytest.fixture
def reader(role: str, repo: Repository, database_url: URL) -> Iterator[psycopg.Connection]:
    time = datetime(2026, 1, 1, tzinfo=UTC)
    values = dict.fromkeys(("open", "high", "low", "close", "volume"), Decimal(1))
    repo.write(
        SERIES,
        [
            {
                "exchange": SERIES.exchange,
                "symbol": SERIES.symbol,
                "timeframe": SERIES.timeframe,
                "timestamp": time,
                "close_time": time,
                "source": "test",
                **values,
            }
        ],
    )
    connection = psycopg.connect(
        host=database_url.host,
        port=database_url.port,
        dbname=database_url.database,
        user=role,
        password=PASSWORD,
        autocommit=True,
    )
    yield connection
    connection.close()


def test_can_read_every_table_including_hypertables(reader: psycopg.Connection) -> None:
    assert reader.execute("SELECT count(*) FROM candles").fetchone() == (1,)
    tables = reader.execute(
        "SELECT tablename FROM pg_tables WHERE schemaname = 'public'"
    ).fetchall()
    assert len(tables) == 12
    for (table,) in tables:
        reader.execute(sql.SQL("SELECT count(*) FROM {}").format(sql.Identifier(table)))


def test_limits_are_set(reader: psycopg.Connection) -> None:
    assert reader.execute("SHOW default_transaction_read_only").fetchone() == ("on",)
    assert reader.execute("SHOW statement_timeout").fetchone() == ("30s",)
    flags = reader.execute(
        "SELECT rolsuper, rolcreatedb, rolcreaterole, rolreplication, rolbypassrls "
        "FROM pg_roles WHERE rolname = current_user"
    ).fetchone()
    assert flags == (False,) * 5


@pytest.mark.parametrize(
    "statement",
    [
        "INSERT INTO data_gaps SELECT * FROM data_gaps",
        "UPDATE candles SET close = 2",
        "DELETE FROM candles",
        "TRUNCATE candles",
        "DROP TABLE candles",
        "ALTER TABLE candles ADD COLUMN x int",
        "CREATE TABLE x (a int)",
        "CREATE TEMP TABLE x (a int)",
        "CREATE SCHEMA x",
        "CREATE ROLE x",
        "SELECT drop_chunks('candles', older_than => now())",
        "SELECT pg_read_file('/etc/passwd')",
        "SELECT rolpassword FROM pg_authid",
        "COPY (SELECT 1) TO PROGRAM 'true'",
        "COPY candles TO '/tmp/x'",
        "SELECT * FROM candles FOR UPDATE",
    ],
)
def test_changes_are_refused_by_missing_privileges(
    reader: psycopg.Connection, repo: Repository, statement: str
) -> None:
    # Turn off the read-only default, so only the privileges can stop it.
    reader.execute("SET default_transaction_read_only = off")
    with pytest.raises((errors.InsufficientPrivilege, errors.ExternalRoutineException)):
        reader.execute(statement)
    assert repo.bounds(SERIES)[2] == 1


@pytest.mark.parametrize("target", ["PUBLIC", "CURRENT_USER"])
def test_cannot_grant_itself_or_others_access(
    reader: psycopg.Connection, engine: Engine, target: str
) -> None:
    permissions = "SELECT relacl::text FROM pg_class WHERE oid = 'public.candles'::regclass"
    with engine.connect() as connection:
        before = connection.exec_driver_sql(permissions).scalar()

    reader.execute("SET default_transaction_read_only = off")
    # PostgreSQL may only warn here, so check that nothing was actually granted.
    try:
        reader.execute(f"GRANT INSERT, UPDATE, DELETE ON candles TO {target}")
    except errors.InsufficientPrivilege:
        pass

    with engine.connect() as connection:
        assert connection.exec_driver_sql(permissions).scalar() == before
    with pytest.raises(errors.InsufficientPrivilege):
        reader.execute("DELETE FROM candles")


def test_default_also_blocks_writes(reader: psycopg.Connection) -> None:
    with pytest.raises((errors.ReadOnlySqlTransaction, errors.InsufficientPrivilege)):
        reader.execute("DELETE FROM candles")


def test_new_tables_are_readable_but_not_writable(
    reader: psycopg.Connection, engine: Engine
) -> None:
    with engine.begin() as connection:
        connection.exec_driver_sql("CREATE TABLE added_later (a int)")
    try:
        assert reader.execute("SELECT count(*) FROM added_later").fetchone() == (0,)
        reader.execute("SET default_transaction_read_only = off")
        with pytest.raises(errors.InsufficientPrivilege):
            reader.execute("INSERT INTO added_later VALUES (1)")
    finally:
        with engine.begin() as connection:
            connection.exec_driver_sql("DROP TABLE added_later")


def test_running_again_removes_extra_rights(
    role: str, reader: psycopg.Connection, engine: Engine
) -> None:
    with engine.begin() as connection:
        connection.exec_driver_sql(f'GRANT DELETE ON candles TO "{role}"')
    ensure_readonly_role(engine, role, PASSWORD)
    reader.execute("SET default_transaction_read_only = off")
    with pytest.raises(errors.InsufficientPrivilege):
        reader.execute("DELETE FROM candles")
