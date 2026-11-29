"""Original open interest must be out of reach, using a real research login."""

import uuid
from collections.abc import Iterator
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import pytest
from psycopg import errors, sql
from sqlalchemy import URL, Engine, insert, text
from sqlalchemy.exc import ProgrammingError

from signalbot.db.models import OpenInterestExcludedDay, OpenInterestShiftCheck
from signalbot.db.readonly import (
    RESEARCH_RELATIONS,
    UnsafeResearchLogin,
    ensure_readonly_role,
    ensure_research_role,
    require_research_login,
)
from signalbot.db.repository import MissingRange, Repository, Series
from signalbot.db.session import make_engine
from signalbot.marketdata.candles import load_candles
from signalbot.marketdata.funding import load_funding
from signalbot.marketdata.oi import OpenInterestReader
from signalbot.marketdata.scope import development_scope

EXCHANGE = "binanceusdm"
COIN = "BTC/USDT:USDT"
RAW = "binance-vision:metrics"
VERIFIED = "binance-vision:metrics-verified"
API = "binanceusdm:rest"
PASSWORD = "test-only-password"
RAW_AMOUNT = Decimal(666_666_666)  # must never appear in any result
D0 = datetime(2026, 1, 1, tzinfo=UTC)
DAYS = 8
DAY = timedelta(days=1)
M15 = timedelta(minutes=15)
M30 = timedelta(minutes=30)
EXCLUDED = D0 + 4 * DAY
UNCLEAR = D0 + 6 * DAY


def _drop(engine: Engine, name: str) -> None:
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
def research(engine: Engine, database_url: URL) -> Iterator[Engine]:
    name = f"signalbot_test_research_{uuid.uuid4().hex[:8]}"
    ensure_research_role(engine, name, PASSWORD)
    login = make_engine(database_url.set(username=name, password=PASSWORD))
    yield login
    login.dispose()
    _drop(engine, name)


def amount_at(time: datetime) -> Decimal:
    return Decimal(1_000_000 + (time - D0) // M30 % 7)


def write_oi(repo: Repository, source: str, times: list[datetime], amount=amount_at) -> None:
    for timeframe in ("30m", "1h"):
        series = Series("open_interest", EXCHANGE, COIN, timeframe, source)
        repo.write(
            series,
            [
                {
                    "exchange": EXCHANGE,
                    "symbol": COIN,
                    "timeframe": timeframe,
                    "timestamp": time,
                    "source": source,
                    "amount": amount(time),
                    "value": amount(time) * 100,
                }
                for time in times
                if timeframe == "30m" or time.minute == 0
            ],
        )


@pytest.fixture
def data(repo: Repository, engine: Engine) -> Repository:
    """Verified and original archive OI everywhere, including on the bad days.

    The collector wouldn't save verified OI on bad days. It's written here to
    prove that the view filters those days itself.
    """
    times = [D0 + i * M30 for i in range(DAYS * 48)]
    write_oi(repo, RAW, times, lambda _: RAW_AMOUNT)
    write_oi(repo, VERIFIED, times)
    write_oi(repo, API, times)
    repo.write(
        Series("candles", EXCHANGE, COIN, "15m"),
        [
            {
                "exchange": EXCHANGE,
                "symbol": COIN,
                "timeframe": "15m",
                "timestamp": time,
                "close_time": time + M15,
                "source": API,
                "open": Decimal(100),
                "high": Decimal(101),
                "low": Decimal(99),
                "close": Decimal(100),
                "volume": Decimal(50_000),
            }
            for time in (D0 - DAY + i * M15 for i in range((DAYS + 1) * 96))
        ],
    )
    with engine.begin() as connection:
        connection.execute(
            insert(OpenInterestShiftCheck),
            [
                {
                    "exchange": EXCHANGE,
                    "symbol": COIN,
                    "day": (D0 + i * DAY).date(),
                    "result": "unclear" if D0 + i * DAY == UNCLEAR else "5m",
                    "reason": "test",
                    "readings": 288,
                }
                for i in range(DAYS)
            ],
        )
        connection.execute(
            insert(OpenInterestExcludedDay),
            {"exchange": EXCHANGE, "day": EXCLUDED.date(), "reason": "test"},
        )
    return repo


def visible(research: Engine) -> dict[tuple[datetime, str], Decimal]:
    with research.connect() as connection:
        rows = connection.execute(
            text('SELECT "timestamp", source, amount FROM research.usable_open_interest')
        ).all()
    result = {(row.timestamp, row.source): row.amount for row in rows}
    assert len(result) == len(rows)  # 30m only, so there are no duplicates
    return result


def test_view_never_shows_the_original_archive(data: Repository, research: Engine) -> None:
    rows = visible(research)
    assert {source for _, source in rows} == {VERIFIED, API}
    assert RAW_AMOUNT not in rows.values()


@pytest.mark.parametrize("source", [VERIFIED, API])
def test_view_removes_bad_days_from_both_sources(
    data: Repository, research: Engine, source: str
) -> None:
    times = {time for time, name in visible(research) if name == source}
    assert EXCLUDED - M30 in times
    assert not any(EXCLUDED <= time <= EXCLUDED + DAY for time in times)
    assert EXCLUDED + DAY + M30 in times
    assert UNCLEAR - M30 in times
    assert not any(UNCLEAR <= time < UNCLEAR + DAY for time in times)
    assert UNCLEAR + DAY in times


def test_verified_readings_need_a_clear_result(
    data: Repository, research: Engine, engine: Engine
) -> None:
    with engine.begin() as connection:
        connection.execute(
            text("DELETE FROM oi_shift_checks WHERE day = :day"), {"day": D0.date()}
        )
    times = {time for time, source in visible(research) if source == VERIFIED}
    assert min(times) == D0 + DAY


@pytest.mark.parametrize(
    "statement",
    [
        "SELECT * FROM open_interest",
        "SELECT * FROM public.open_interest WHERE source LIKE '%verified'",
        "SELECT * FROM oi_shift_checks",
        "SELECT * FROM oi_excluded_days",
        "COPY open_interest TO STDOUT",
        "CREATE VIEW mine AS SELECT * FROM open_interest",
        "INSERT INTO candles SELECT * FROM candles",
    ],
)
def test_research_login_is_refused(data: Repository, research: Engine, statement: str) -> None:
    with research.connect() as connection:
        connection.execute(text("SET default_transaction_read_only = off"))
        connection.commit()
        with pytest.raises(ProgrammingError) as error:
            connection.execute(text(statement))
    assert isinstance(error.value.orig, errors.InsufficientPrivilege)


def test_storage_chunks_are_not_a_way_around(
    data: Repository, research: Engine, engine: Engine
) -> None:
    """TimescaleDB keeps the rows in separate tables, so check those too."""
    with engine.connect() as connection:
        chunks = connection.scalars(text("SELECT show_chunks('open_interest')::text")).all()
    assert chunks
    for chunk in chunks:
        with research.connect() as connection, pytest.raises(ProgrammingError) as error:
            connection.execute(text(f"SELECT * FROM {chunk}"))
        assert isinstance(error.value.orig, errors.InsufficientPrivilege)


def test_research_login_reads_only_the_listed_tables(
    data: Repository, research: Engine, engine: Engine
) -> None:
    with engine.begin() as connection:
        connection.execute(text("CREATE TABLE added_later (a int)"))
    try:
        with research.connect() as connection:
            readable = connection.execute(
                text(
                    "SELECT n.nspname, c.relname FROM pg_class c "
                    "JOIN pg_namespace n ON n.oid = c.relnamespace "
                    "WHERE n.nspname IN ('public', 'research') AND c.relkind IN ('r', 'v', 'm', 'p') "
                    "AND has_table_privilege(c.oid, 'SELECT')"
                )
            ).all()
        # PostgreSQL's own extension views, such as TimescaleDB's, are not ours.
        assert {tuple(row) for row in readable} == set(RESEARCH_RELATIONS)
    finally:
        with engine.begin() as connection:
            connection.execute(text("DROP TABLE added_later"))


def test_reader_refuses_the_owner_and_the_mcp_user(engine: Engine, database_url: URL) -> None:
    with pytest.raises(UnsafeResearchLogin):
        OpenInterestReader(engine, EXCHANGE, [])
    name = f"signalbot_test_ro_{uuid.uuid4().hex[:8]}"
    ensure_readonly_role(engine, name, PASSWORD)
    login = make_engine(database_url.set(username=name, password=PASSWORD))
    try:
        with pytest.raises(UnsafeResearchLogin):
            require_research_login(login)
    finally:
        login.dispose()
        _drop(engine, name)


def test_reader_never_returns_original_bad_day_or_too_new_readings(
    data: Repository, research: Engine
) -> None:
    end = D0 + DAYS * DAY
    history = OpenInterestReader(research, EXCHANGE, []).load(development_scope(end))
    statuses = set()
    t = D0
    while t <= end:
        snapshot = history.as_of(COIN, t)
        statuses.add(snapshot.status)
        for reading in snapshot.readings:
            assert reading.timestamp <= t - M15
            assert reading.source in (VERIFIED, API)
            assert reading.amount == float(amount_at(reading.timestamp))
            assert not EXCLUDED <= reading.timestamp <= EXCLUDED + DAY
            assert not UNCLEAR <= reading.timestamp < UNCLEAR + DAY
        t += M15
    assert statuses == {"ok", "blocked", "unavailable"}


def test_excluded_days_in_settings_apply_before_the_database_has_them(
    data: Repository, research: Engine
) -> None:
    extra = D0 + 3 * DAY
    t = extra + timedelta(hours=12)
    end = D0 + DAYS * DAY
    assert OpenInterestReader(research, EXCHANGE, []).load(development_scope(end)).as_of(COIN, t).status == "ok"
    days: list[date] = [extra.date()]
    snapshot = OpenInterestReader(research, EXCHANGE, days).load(development_scope(end)).as_of(COIN, t)
    assert (snapshot.status, snapshot.readings) == ("unavailable", ())


def test_funding_stops_at_the_scope_end_and_keeps_recorded_gaps(
    data: Repository, research: Engine
) -> None:
    end = D0 + timedelta(hours=8)
    late = timedelta(milliseconds=2)
    times = [D0, end, end + late]
    data.write(
        Series("funding", EXCHANGE, COIN),
        [
            {
                "exchange": EXCHANGE,
                "symbol": COIN,
                "timestamp": time,
                "rate": Decimal("0.0001"),
                "source": API,
            }
            for time in times
        ],
    )
    gap = MissingRange(D0 + late, end - late, 1)
    data.reconcile_gaps(Series("funding", EXCHANGE, COIN), [gap], status="review")
    history = load_funding(research, EXCHANGE, [COIN], development_scope(end))[COIN]
    assert list(history.rates.index) == [D0, end]
    assert history.gaps == ((gap.start, gap.end),)


def test_candles_are_loaded_only_after_they_close(data: Repository, research: Engine) -> None:
    end = D0 + timedelta(hours=1)
    frame = load_candles(research, EXCHANGE, [COIN], "15m", development_scope(end))[COIN]
    assert frame.index[-1] == end - M15
    early = load_candles(
        research, EXCHANGE, [COIN], "15m", development_scope(end - timedelta(milliseconds=1))
    )
    assert early[COIN].index[-1] == end - 2 * M15
