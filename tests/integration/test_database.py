import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import URL, Engine, select, text

from conftest import TEST_PREFIX, require_test_database

from signalbot.config import DatabaseSettings
from signalbot.db.models import Base, Candle
from signalbot.db.repository import MissingRange, Repository, Series, WriteResult
from signalbot.db.session import CollectorAlreadyRunning, collector_lock, migrate

T0 = datetime(2026, 1, 1, tzinfo=UTC)
STEP = timedelta(minutes=15)
CANDLES = Series("candles", "binanceusdm", "BTC/USDT:USDT", "15m")


def candle(index: int, close: str = "1.5", series: Series = CANDLES) -> dict:
    timestamp = T0 + index * STEP
    return {
        "exchange": series.exchange,
        "symbol": series.symbol,
        "timeframe": series.timeframe,
        "timestamp": timestamp,
        "close_time": timestamp + STEP,
        "open": Decimal("1"),
        "high": Decimal("2"),
        "low": Decimal("0.5"),
        "close": Decimal(close),
        "volume": Decimal("10"),
        "source": "test",
    }


def test_time_series_tables_are_hypertables(engine: Engine) -> None:
    with engine.connect() as connection:
        names = connection.scalars(
            text("SELECT hypertable_name FROM timescaledb_information.hypertables")
        )
        assert set(names) == {"candles", "funding_rates", "open_interest"}


def test_migration_matches_models(engine: Engine) -> None:
    with engine.connect() as connection:
        context = MigrationContext.configure(connection, opts={"compare_type": True})
        differences = [
            item
            for item in compare_metadata(context, Base.metadata)
            if not (item[0] == "remove_index" and item[1].name == "universe_snapshots_latest")
        ]
    assert differences == []


def test_migrating_twice_is_safe(database_url: URL, engine: Engine) -> None:
    require_test_database(database_url, DatabaseSettings().db)
    migrate(database_url)


def test_only_a_temporary_test_database_is_ever_used(database_url: URL, engine: Engine) -> None:
    real = DatabaseSettings().db
    assert database_url.database != real
    assert database_url.database.startswith(TEST_PREFIX)
    with engine.connect() as connection:
        assert connection.scalar(text("SELECT current_database()")) == database_url.database
    for wrong in (real, "crypto_signals", "postgres", TEST_PREFIX, "other_test_db"):
        with pytest.raises(RuntimeError, match="isn't a temporary test database"):
            require_test_database(database_url.set(database=wrong), real)
    # Even a test-looking name is refused if it's the real database's name.
    with pytest.raises(RuntimeError, match="isn't a temporary test database"):
        require_test_database(database_url, database_url.database)


def test_repeated_write_changes_nothing(repo: Repository) -> None:
    rows = [candle(i) for i in range(1500)]
    assert repo.write(CANDLES, rows) == WriteResult(1500, 0)
    assert repo.write(CANDLES, rows) == WriteResult(0, 0)
    assert repo.bounds(CANDLES) == (T0, T0 + 1499 * STEP, 1500)


def test_revision_updates_value_but_keeps_first_saved_time(repo: Repository) -> None:
    def stored():
        with repo.engine.connect() as connection:
            return connection.execute(
                select(Candle.close, Candle.ingested_at, Candle.updated_at)
            ).one()

    repo.write(CANDLES, [candle(0)])
    before = stored()
    assert repo.write(CANDLES, [candle(0, close="1.6")]) == WriteResult(0, 1)
    after = stored()
    assert after.close == Decimal("1.6")
    assert after.ingested_at == before.ingested_at
    assert after.updated_at > before.updated_at


def test_exchanges_are_stored_separately(repo: Repository) -> None:
    bybit = Series("candles", "bybit", CANDLES.symbol, "15m")
    repo.write(CANDLES, [candle(0)])
    repo.write(bybit, [candle(0, "9", bybit)])
    assert repo.bounds(CANDLES)[2] == 1
    assert repo.bounds(bybit)[2] == 1


def test_gap_needs_three_separate_runs_to_be_unavailable(repo: Repository) -> None:
    gap = [MissingRange(T0, T0 + STEP, 2)]
    run = uuid.uuid4()
    for _ in range(3):  # the same run only counts once
        repo.reconcile_gaps(CANDLES, gap, attempted_run=run, attempts_before_unavailable=3)
    assert [(g.status, g.attempts) for g in repo.gaps("binanceusdm")] == [("open", 1)]
    for _ in range(2):
        repo.reconcile_gaps(
            CANDLES, gap, attempted_run=uuid.uuid4(), attempts_before_unavailable=3
        )
    assert repo.gaps("binanceusdm")[0].status == "unavailable"
    assert repo.unavailable_ranges(CANDLES) == gap

    repo.reconcile_gaps(CANDLES, gap)  # a check without a fetch keeps the result
    assert repo.gaps("binanceusdm")[0].attempts == 3


def test_changed_gap_restarts_attempts_and_filled_gap_is_repaired(repo: Repository) -> None:
    repo.reconcile_gaps(
        CANDLES,
        [MissingRange(T0, T0, 1)],
        attempted_run=uuid.uuid4(),
        attempts_before_unavailable=3,
    )
    repo.reconcile_gaps(CANDLES, [MissingRange(T0, T0 + STEP, 2)])
    assert repo.gaps("binanceusdm")[0].attempts == 0
    repo.reconcile_gaps(CANDLES, [])
    assert repo.gaps("binanceusdm") == []
    assert len(repo.gaps("binanceusdm", statuses=["repaired"])) == 1


def test_symbols_that_drop_out_are_still_collected(repo: Repository) -> None:
    for day, symbols in ((0, ["A", "B"]), (1, ["B", "C"])):
        members = [
            {"symbol": s, "rank": i + 1, "median_daily_volume": Decimal(1), "reason": "ranked"}
            for i, s in enumerate(symbols)
        ]
        repo.save_snapshot("binanceusdm", T0 + timedelta(days=day), {}, members)
    assert repo.latest_snapshot("binanceusdm") == (T0 + timedelta(days=1), ["B", "C"])
    assert repo.all_members("binanceusdm") == ["A", "B", "C"]


def test_only_one_collector_can_run(engine: Engine) -> None:
    with collector_lock(engine):
        with pytest.raises(CollectorAlreadyRunning):
            with collector_lock(engine):
                pass
    with collector_lock(engine):  # released afterwards
        pass
