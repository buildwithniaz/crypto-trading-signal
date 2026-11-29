"""Runs the real scheduler on a simulated clock."""

import asyncio
from datetime import datetime, timedelta
from decimal import Decimal

import ccxt
import pytest
from fakes import BTC, NOW, TAO, FakeExchange
from sqlalchemy import text

from signalbot.collector.freshness import check_symbol
from signalbot.collector.gap_check import check_gaps
from signalbot.collector.runner import Collector
from signalbot.collector.scheduler import Scheduler
from signalbot.config import load_config
from signalbot.db.repository import Repository, Series
from signalbot.db.session import LockLost, collector_lock
from signalbot.exchange.retry import AccessBlocked

CONFIG = load_config()
CONFIG = CONFIG.model_copy(
    update={
        "universe": CONFIG.universe.model_copy(update={"size": 1, "always_include": []}),
        "collection": CONFIG.collection.model_copy(update={"history_days": 5}),
    }
)
PC_CLOCK_AHEAD = timedelta(seconds=1.2)


class Finished(Exception):
    pass


class SimulatedExchange(FakeExchange):
    """Its time moves only when the scheduler sleeps."""

    def __init__(self) -> None:
        super().__init__()
        self.retrier.blocked = None
        self.stop_at = NOW + timedelta(hours=1)
        self.offline_until: datetime | None = None
        self.jump: tuple[datetime, timedelta] | None = None  # PC sleep: (when, how long)

    async def server_time(self) -> datetime:
        if self.offline_until is not None and self.now < self.offline_until:
            raise ccxt.NetworkError("offline")
        return self.now

    async def daily_quote_volumes(self, market, start, end):
        volume = Decimal(100 if market.symbol == BTC else 1)
        return {start + timedelta(days=i): volume for i in range((end - start).days + 1)}

    async def sleep(self, seconds: float) -> None:
        await asyncio.sleep(0.02)  # let background maintenance run
        self.now += timedelta(seconds=seconds)
        if self.jump and self.now >= self.jump[0]:
            self.now += self.jump[1]
            self.jump = None
        if self.now >= self.stop_at:
            raise Finished

    def local_now(self) -> datetime:
        return self.now + PC_CLOCK_AHEAD


@pytest.fixture
def exchange() -> SimulatedExchange:
    exchange = SimulatedExchange()
    start = datetime(2026, 2, 20, tzinfo=NOW.tzinfo)
    exchange.funding_times = [start + i * timedelta(hours=8) for i in range(60)]
    return exchange


@pytest.fixture
def collector(repo: Repository, exchange: SimulatedExchange) -> Collector:
    return Collector(exchange, repo, CONFIG)


async def simulate(collector: Collector, check_lock=lambda: None) -> None:
    exchange = collector.exchange
    scheduler = Scheduler(
        collector, check_lock, sleep=exchange.sleep, local_now=exchange.local_now
    )
    with pytest.raises(Finished):
        await scheduler.run()


def runs(repo: Repository, command: str) -> list[str]:
    with repo.engine.connect() as connection:
        return list(
            connection.scalars(
                text("SELECT status FROM collection_runs WHERE command = :c ORDER BY started_at"),
                {"c": command},
            )
        )


async def test_starts_from_empty_and_keeps_every_series_fresh(collector, repo, exchange) -> None:
    exchange.stop_at = NOW + timedelta(hours=2, minutes=8)
    await simulate(collector)
    assert repo.latest_snapshot("binanceusdm")[1] == [BTC]
    assert runs(repo, "maintenance") == ["ok"]
    results = check_symbol(repo, CONFIG, "binanceusdm", BTC, exchange.now)
    assert [r.series for r in results if not r.fresh] == []
    for timeframe in ("15m", "30m", "1h"):
        series = Series("candles", "binanceusdm", BTC, timeframe)
        with repo.engine.connect() as connection:
            closed = connection.scalar(
                text("SELECT max(close_time) FROM candles WHERE timeframe = :t"),
                {"t": timeframe},
            )
        assert closed <= exchange.now
        assert repo.bounds(series)[2] > 0


async def test_candles_are_requested_11_seconds_after_each_close(
    collector, repo, exchange
) -> None:
    await collector.run("setup", full=True, symbols=[BTC])
    repo.save_snapshot(
        "binanceusdm", NOW, {},
        [{"symbol": BTC, "rank": 1, "median_daily_volume": None, "reason": "ranked"}],
    )
    times: list[datetime] = []
    original = collector.run

    async def record(command, **kwargs):
        if command == "update" and kwargs["datasets"] == ["candles"]:
            times.append(exchange.now)
        return await original(command, **kwargs)

    collector.run = record
    await simulate(collector)
    assert times[0] == NOW  # catches up immediately on start
    for time in times[1:]:
        # Exchange time, even though this PC's clock is 1.2 seconds ahead.
        assert time.minute % 15 == 0
        assert 10.9 <= time.second + time.microsecond / 1e6 <= 11.1
    assert len(times) == 1 + 4


async def test_recovers_after_pc_sleep_and_being_offline(collector, repo, exchange) -> None:
    exchange.jump = (NOW + timedelta(minutes=20), timedelta(hours=9))
    exchange.offline_until = NOW + timedelta(hours=9, minutes=40)
    exchange.stop_at = NOW + timedelta(hours=10, minutes=8)
    # Online at first, offline after the PC wakes up.
    real_server_time = exchange.server_time

    async def server_time() -> datetime:
        if exchange.jump is not None:
            return exchange.now
        return await real_server_time()

    exchange.server_time = server_time
    await simulate(collector)
    now = exchange.now
    results = check_symbol(repo, CONFIG, "binanceusdm", BTC, now)
    assert [r.series for r in results if not r.fresh] == []
    check_gaps(repo, CONFIG.collection, "binanceusdm", now)
    assert [g for g in repo.gaps("binanceusdm") if g.dataset == "candles"] == []


async def test_failed_candle_update_is_retried_two_minutes_later(
    collector, repo, exchange
) -> None:
    exchange.stop_at = NOW + timedelta(minutes=1)
    await simulate(collector)

    exchange.now = NOW.replace(hour=13, minute=0, second=11)
    exchange.stop_at = exchange.now + timedelta(minutes=5)
    datasets: list[list[str]] = []
    original = collector.run

    async def record(command, **kwargs):
        if command != "update":
            return await original(command, **kwargs)
        datasets.append(list(kwargs["datasets"]))
        exchange.failing_symbols = {BTC} if len(datasets) == 1 else set()
        return await original(command, **kwargs)

    collector.run = record
    await simulate(collector)
    assert datasets[:2] == [["candles"], ["candles", "funding", "open_interest"]]


async def test_new_coin_is_left_to_maintenance(collector, repo, exchange) -> None:
    await collector.run("setup", full=True, symbols=[BTC])
    repo.save_snapshot(
        "binanceusdm", NOW, {},
        [
            {"symbol": s, "rank": i, "median_daily_volume": None, "reason": "ranked"}
            for i, s in enumerate((BTC, TAO), start=1)
        ],
    )
    scheduler = Scheduler(
        collector, lambda: None, sleep=exchange.sleep, local_now=exchange.local_now
    )
    assert scheduler._far_behind() == {TAO}
    exchange.requests.clear()
    await scheduler._update(["candles"])
    assert {request[1] for request in exchange.requests} == {BTC}
    await scheduler._maintain()
    assert scheduler._far_behind() == set()


async def test_stops_when_access_is_blocked(collector, exchange) -> None:
    exchange.retrier.blocked = "HTTP 418"
    scheduler = Scheduler(collector, lambda: None, sleep=exchange.sleep)
    with pytest.raises(AccessBlocked, match="418"):
        await scheduler.run()
    assert exchange.requests == []


async def test_stops_when_the_database_lock_is_lost(collector, repo, exchange) -> None:
    with collector_lock(repo.engine) as check:
        check()  # still held
        with repo.engine.begin() as connection:
            connection.execute(
                text(
                    "SELECT pg_terminate_backend(pid) FROM pg_locks "
                    "WHERE locktype = 'advisory' AND granted AND pid <> pg_backend_pid() "
                    "AND database = (SELECT oid FROM pg_database "
                    "WHERE datname = current_database())"
                )
            )
        scheduler = Scheduler(collector, check, sleep=exchange.sleep)
        with pytest.raises(LockLost):
            await scheduler.run()
    assert exchange.requests == []


def test_crashed_runs_are_marked_failed(repo: Repository) -> None:
    repo.start_run("update", "binanceusdm")
    assert repo.close_abandoned_runs() == 1
    assert runs(repo, "update") == ["failed"]


async def test_gap_check_finds_deleted_rows_and_repair_restores_them(
    collector, repo, exchange
) -> None:
    await collector.run("setup", full=True, symbols=[BTC])
    start = NOW.replace(hour=2, minute=0)
    with repo.engine.begin() as connection:
        connection.execute(
            text(
                "DELETE FROM candles WHERE timeframe = '15m' "
                'AND "timestamp" BETWEEN :start AND :end'
            ),
            {"start": start, "end": start + timedelta(minutes=45)},
        )
    exchange.requests.clear()
    check_gaps(repo, CONFIG.collection, "binanceusdm", exchange.now)
    assert exchange.requests == []  # checking downloads nothing
    [gap] = repo.gaps("binanceusdm")
    assert (gap.start, gap.missing, gap.attempts, gap.status) == (start, 4, 0, "open")

    report = await collector.run("gaps repair", full=True, symbols=[BTC])
    assert (report.inserted, report.missing) == (4, 0)
    assert repo.gaps("binanceusdm") == []
