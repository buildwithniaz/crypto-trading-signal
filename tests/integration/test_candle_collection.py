from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from fakes import BTC, NOW, TAO, FakeExchange
from sqlalchemy import select, text

from signalbot.collector.runner import CollectionError, Collector
from signalbot.config import load_config
from signalbot.db.models import Candle, CollectionRun
from signalbot.db.repository import Repository, Series

CONFIG = load_config()
M15 = timedelta(minutes=15)
SERIES = Series("candles", "binanceusdm", BTC, "15m")


@pytest.fixture
def exchange() -> FakeExchange:
    return FakeExchange()


@pytest.fixture
def collector(repo: Repository, exchange: FakeExchange) -> Collector:
    return Collector(exchange, repo, CONFIG)


async def backfill(collector: Collector, days: int = 7, symbols=(BTC,), **kwargs):
    return await collector.run(
        "backfill", full=True, days=days, symbols=symbols, datasets=["candles"], **kwargs
    )


async def update(collector: Collector, symbols=(BTC,)):
    return await collector.run("update", full=False, symbols=symbols, datasets=["candles"])


def saved_candles(repo: Repository) -> int:
    with repo.engine.connect() as connection:
        return connection.scalar(text("SELECT count(*) FROM candles"))


async def test_backfill_saves_every_closed_candle(collector, repo, exchange) -> None:
    report = await backfill(collector)
    assert (report.status, report.series, report.missing) == ("ok", 3, 0)
    # Exchange time is 12:05:00, so the newest closed 15m candle opened at 11:45.
    newest = {"15m": (11, 45), "30m": (11, 30), "1h": (11, 0)}
    for timeframe, (hour, minute) in newest.items():
        series = Series("candles", "binanceusdm", BTC, timeframe)
        assert repo.bounds(series)[1] == NOW.replace(hour=hour, minute=minute)
    with repo.engine.connect() as connection:
        assert connection.scalar(select(text("max(close_time)")).select_from(Candle)) <= NOW
    assert all(r[4] - r[3] < 500 * timedelta(hours=1) for r in exchange.requests)


async def test_repeating_a_backfill_adds_nothing(collector, repo) -> None:
    first = await backfill(collector)
    second = await backfill(collector)
    assert first.inserted > 0
    assert (second.inserted, second.revised, second.status) == (0, 0, "ok")


async def test_interrupted_backfill_resumes_without_refetching(collector, repo, exchange) -> None:
    exchange.fail_after = 2
    failed = await backfill(collector, days=30)
    assert failed.status in ("partial", "failed")
    # Pages finished before the failure were kept, and the report counts them.
    assert failed.inserted == saved_candles(repo) > 0

    exchange.fail_after = None
    exchange.requests.clear()
    resumed = await backfill(collector, days=30)
    assert resumed.status == "ok"
    # Each series starts after 12:05 and ends before it, so it has one candle fewer.
    expected = 30 * (96 + 48 + 24) - 3
    assert failed.inserted + resumed.inserted == saved_candles(repo) == expected


async def test_history_starts_when_the_coin_was_listed(collector, repo) -> None:
    report = await backfill(collector, days=365, symbols=(TAO,))
    assert (report.status, report.missing) == ("ok", 0)
    first = repo.bounds(Series("candles", "binanceusdm", TAO, "15m"))[0]
    assert first == datetime(2026, 2, 27, 3, 15, tzinfo=UTC)


async def test_shorter_backfill_never_shrinks_the_expected_history(collector, repo) -> None:
    await backfill(collector, days=7)
    start = repo.coverage_start(SERIES)
    await backfill(collector, days=1)
    assert repo.coverage_start(SERIES) == start
    await backfill(collector, days=10)
    assert repo.coverage_start(SERIES) == start - timedelta(days=3)


async def test_update_after_downtime_catches_up_and_rechecks_three(
    collector, repo, exchange
) -> None:
    await backfill(collector)
    exchange.now = NOW + timedelta(hours=10)
    exchange.requests.clear()
    report = await update(collector)
    assert (report.status, report.inserted) == ("ok", 40 + 20 + 10)
    start = next(r[3] for r in exchange.requests if r[2] == "15m")
    assert start == NOW.replace(hour=11, minute=15)  # 11:15, 11:30 and 11:45 again


async def test_update_saves_revised_values(collector, repo, exchange) -> None:
    await backfill(collector)
    revised = NOW.replace(hour=11, minute=45)
    exchange.close_prices[revised] = Decimal("3")
    report = await update(collector)
    assert (report.inserted, report.revised) == (0, 1)


async def test_update_does_not_extend_history(collector, repo) -> None:
    await backfill(collector, days=7)
    start = repo.coverage_start(SERIES)
    await update(collector)
    assert repo.coverage_start(SERIES) == start


async def test_gap_is_never_filled_in_and_becomes_unavailable(collector, repo, exchange) -> None:
    hole = NOW.replace(hour=3, minute=15)
    exchange.missing = {hole}
    for expected in ((1, 0), (1, 0), (0, 1)):
        report = await backfill(collector)
        assert (report.missing, report.unavailable) == expected
    assert hole not in repo.timestamps(SERIES, hole - M15, hole + M15)

    exchange.requests.clear()
    await backfill(collector)  # confirmed unavailable, so it isn't requested again
    assert not any(r[2] == "15m" and r[3] == hole for r in exchange.requests)

    exchange.missing = set()
    report = await backfill(collector, retry_unavailable=True)
    assert (report.inserted, report.missing, report.unavailable) == (1, 0, 0)
    assert [g.status for g in repo.gaps("binanceusdm", statuses=["repaired"])] == ["repaired"]


async def test_failed_requests_do_not_count_as_unavailable(collector, repo, exchange) -> None:
    exchange.missing = {NOW.replace(hour=3, minute=15)}
    await backfill(collector)
    exchange.fail_after = 0
    for _ in range(5):
        await backfill(collector)
    assert [(g.status, g.attempts) for g in repo.gaps("binanceusdm")] == [("open", 1)]


async def test_one_failing_symbol_does_not_stop_the_others(collector, repo, exchange) -> None:
    exchange.failing_symbols = {TAO}
    report = await backfill(collector, symbols=(BTC, TAO))
    assert report.status == "partial"
    assert set(report.errors) == {f"candles {TAO} {tf}" for tf in ("15m", "30m", "1h")}
    assert repo.bounds(SERIES)[2] == 7 * 96 - 1
    with repo.engine.connect() as connection:
        run = connection.execute(select(CollectionRun.status, CollectionRun.finished_at)).one()
    assert run.status == "partial" and run.finished_at is not None


async def test_needs_a_watchlist_or_symbols(collector, repo) -> None:
    with pytest.raises(CollectionError, match="universe refresh"):
        await backfill(collector, symbols=None)
    with pytest.raises(CollectionError, match="XAG"):
        await backfill(collector, symbols=["XAG/USDT:USDT"])
    with repo.engine.connect() as connection:
        assert set(connection.scalars(select(CollectionRun.status))) == {"failed"}


async def test_fallback_data_stays_separate(repo, exchange, collector) -> None:
    await backfill(collector, days=1)
    await backfill(Collector(FakeExchange("bybit"), repo, CONFIG), days=2)
    assert repo.bounds(SERIES)[2] == 96 - 1
    bybit = Series("candles", "bybit", BTC, "15m")
    assert repo.bounds(bybit)[2] == 2 * 96 - 1
