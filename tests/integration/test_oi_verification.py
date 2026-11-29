import io
import zipfile
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import ccxt
import pytest
from fakes import BTC, NOW, TAO, FakeExchange
from sqlalchemy import text

from signalbot.collector.oi_archive import SOURCE
from signalbot.collector.oi_verify import VERIFIED_SOURCE, ArchiveVerifier
from signalbot.collector.open_interest import compare_sources
from signalbot.collector.runner import Collector
from signalbot.config import ExcludedDay, OpenInterestConfig, load_config
from signalbot.db.repository import Repository, Series
from signalbot.exchange.client import MarkPrice, OpenInterestData

CONFIG = load_config()
DAY = timedelta(days=1)
M5 = timedelta(minutes=5)
TODAY = datetime(2026, 3, 1, tzinfo=UTC)
CHANGE = TODAY - 6 * DAY  # labels are 5 minutes early before this day
RAW = Series("open_interest", "binanceusdm", BTC, "30m", SOURCE)
VERIFIED = Series("open_interest", "binanceusdm", BTC, "30m", VERIFIED_SOURCE)
API_SOURCE = "binanceusdm:rest"


def step(time: datetime) -> int:
    return (time - datetime(2025, 1, 1, tzinfo=UTC)) // M5


def price(time: datetime) -> Decimal:
    return Decimal(10_000 + (step(time) * 7919) % 211)


def amount(time: datetime) -> Decimal:
    return Decimal(1_000 + step(time) % 997)


class Exchange(FakeExchange):
    prices_fail = False

    async def open_interest(self, symbol, timeframe, start, end):
        return [
            OpenInterestData(t, amount(t), amount(t) * price(t))
            for t in self._times(symbol, timeframe, start, end)
        ]

    async def mark_prices_5m(self, symbol, start, end):
        if self.prices_fail:
            raise ccxt.NetworkError("down")
        assert (end - start) // M5 + 1 <= self.capabilities.candle_page
        count = (end - start) // M5 + 1
        marks = {}
        for time in (start + i * M5 for i in range(count)):
            now, later = price(time), price(time + M5)
            marks[time] = MarkPrice(now, max(now, later), min(now, later))
        return marks


class Archive:
    """Like the real archive: labels are 5 minutes early before CHANGE."""

    def __init__(self) -> None:
        self.missing_days: set[datetime] = set()
        self.mixed_days: set[datetime] = set()
        self.corrupt_amounts: dict[datetime, Decimal] = {}  # by real reading time
        self.downloads: list[datetime] = []

    def taken_at(self, label: datetime, day: datetime) -> datetime:
        early = day < CHANGE
        if day in self.mixed_days and label.hour >= 12:
            early = not early
        return label + M5 if early else label

    async def download(self, market_id: str, day: datetime) -> bytes | None:
        self.downloads.append(day)
        if day in self.missing_days:
            return None
        lines = ["create_time,symbol,sum_open_interest,sum_open_interest_value"]
        for index in reversed(range(288)):
            label = day + index * M5
            time = self.taken_at(label, day)
            size = amount(time)
            if day == CHANGE - DAY and time in self.corrupt_amounts:
                size = self.corrupt_amounts[time]
            lines.append(f"{label:%Y-%m-%d %H:%M:%S},{market_id},{size},{size * price(time)}")
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w") as file:
            file.writestr(f"{market_id}-metrics-{day:%Y-%m-%d}.csv", "\n".join(lines))
        return buffer.getvalue()


@pytest.fixture
def exchange() -> Exchange:
    return Exchange()


@pytest.fixture
def archive() -> Archive:
    return Archive()


@pytest.fixture
def verifier(repo: Repository, exchange: Exchange, archive: Archive) -> ArchiveVerifier:
    return ArchiveVerifier(exchange, archive, repo, CONFIG)


async def collect(verifier: ArchiveVerifier, days: int = 12, symbols=(BTC,)) -> None:
    collector = Collector(verifier.exchange, verifier.repo, CONFIG, verifier.archive)
    report = await collector.run(
        "backfill", full=True, days=days, symbols=symbols, datasets=["open_interest"]
    )
    assert report.status == "ok"
    verifier.archive.downloads.clear()


def saved(repo: Repository, series: Series = VERIFIED) -> dict:
    return repo.open_interest_values(series, NOW - 30 * DAY, NOW)


def original(repo: Repository) -> str:
    with repo.engine.connect() as connection:
        return connection.scalar(
            text(
                "SELECT md5(string_agg(open_interest::text, ',' "
                'ORDER BY symbol, timeframe, "timestamp")) '
                "FROM open_interest WHERE source = :source"
            ),
            {"source": SOURCE},
        )


async def test_corrects_each_day_and_matches_the_api(verifier, repo) -> None:
    await collect(verifier)
    before = original(repo)
    raw = saved(repo, RAW)
    early = CHANGE - 2 * DAY + timedelta(hours=12)
    assert raw[early][0] == amount(early + M5)  # the look-ahead problem

    report = await verifier.run(symbols=[BTC])
    assert report.status == "ok"
    assert (report.days["unclear"], report.conflicts) == (0, 0)
    results = repo.shift_results("binanceusdm", BTC)
    assert results[(CHANGE - DAY).date()] == "5m"
    assert results[CHANGE.date()] == "0"

    verified = saved(repo)
    assert len(verified) > 400
    assert all(values[0] == amount(time) for time, values in verified.items())
    for timeframe in ("30m", "1h"):
        comparison = compare_sources(repo, "binanceusdm", BTC, timeframe, API_SOURCE)
        assert comparison.compatible and comparison.mismatched == 0
    assert original(repo) == before  # the original series is unchanged


async def test_original_archive_alone_is_never_compatible(verifier, repo) -> None:
    await collect(verifier)
    assert not compare_sources(repo, "binanceusdm", BTC, "30m", API_SOURCE).compatible


async def test_no_reading_is_ever_on_an_unclear_day(verifier, repo, archive) -> None:
    await collect(verifier)
    mixed, missing = CHANGE - 3 * DAY, CHANGE + DAY
    archive.mixed_days, archive.missing_days = {mixed}, {missing}
    report = await verifier.run(symbols=[BTC])
    assert report.days["unclear"] == 2
    results = repo.shift_results("binanceusdm", BTC)
    assert {day for day, result in results.items() if result == "unclear"} == {
        mixed.date(),
        missing.date(),
    }
    days = {time.date() for time in saved(repo)}
    # Includes 00:00 on the mixed day, which comes from the previous day's 23:55.
    assert not days & {mixed.date(), missing.date()}
    assert days <= set(results)


async def test_conflicting_readings_at_midnight_are_left_out(verifier, repo, archive) -> None:
    await collect(verifier)
    # The last early day's 23:55 and the next day's 00:00 are the same moment.
    archive.corrupt_amounts = {CHANGE: Decimal(5)}
    report = await verifier.run(symbols=[BTC])
    assert report.conflicts == 1
    assert CHANGE not in saved(repo)
    assert CHANGE + timedelta(minutes=30) in saved(repo)


async def test_second_run_checks_only_new_days(verifier, repo, archive, exchange) -> None:
    await collect(verifier)
    await verifier.run(symbols=[BTC])
    before = saved(repo)
    archive.downloads.clear()
    report = await verifier.run(symbols=[BTC])
    assert (archive.downloads, report.readings, sum(report.days.values())) == ([], 0, 0)

    exchange.now = NOW + DAY
    report = await verifier.run(symbols=[BTC])
    newest = TODAY - DAY
    assert sorted(archive.downloads) == [newest - DAY, newest]
    assert (sum(report.days.values()), report.readings) == (1, 48 + 24)
    assert before.items() <= saved(repo).items()


async def test_recheck_replaces_earlier_results(verifier, repo, archive) -> None:
    await collect(verifier)
    await verifier.run(symbols=[BTC])
    day = CHANGE + DAY
    archive.mixed_days = {day}
    await verifier.run(symbols=[BTC], recheck=True)
    assert repo.shift_results("binanceusdm", BTC)[day.date()] == "unclear"
    assert day.date() not in {time.date() for time in saved(repo)}


async def test_failed_coin_saves_nothing_and_does_not_stop_others(
    verifier, repo, exchange
) -> None:
    exchange.listed[TAO] = exchange.listed[BTC]
    await collect(verifier, symbols=(BTC, TAO))
    real = exchange.mark_prices_5m

    async def fail_late(symbol, start, end):
        if symbol == BTC and start > CHANGE:
            raise ccxt.NetworkError("down")
        return await real(symbol, start, end)

    exchange.mark_prices_5m = fail_late
    report = await verifier.run(symbols=[BTC, TAO])
    assert (report.status, set(report.errors)) == ("partial", {BTC})
    assert repo.shift_results("binanceusdm", BTC) == {}
    assert saved(repo) == {}
    assert repo.shift_results("binanceusdm", TAO)


async def test_5m_prices_are_never_stored(verifier, repo) -> None:
    await collect(verifier)
    await verifier.run(symbols=[BTC])
    with repo.engine.connect() as connection:
        assert connection.scalar(text("SELECT count(*) FROM candles")) == 0
        timeframes = connection.scalars(text("SELECT DISTINCT timeframe FROM open_interest"))
        assert set(timeframes) == {"30m", "1h"}


async def test_needs_the_archive_to_be_collected_first(verifier) -> None:
    report = await verifier.run(symbols=[BTC])
    assert report.status == "failed"
    assert "backfill" in report.errors[BTC]


def test_other_exchanges_have_no_archive(repo, archive) -> None:
    with pytest.raises(ValueError, match="bybit"):
        ArchiveVerifier(Exchange("bybit"), archive, repo, CONFIG)


# --- excluded days ----------------------------------------------------------

BAD_DAY = CHANGE - 2 * DAY
COINS = [f"{base}/USDT:USDT" for base in ("AAA", "BBB", "CCC", "DDD", "EEE")]


def excluding(verifier: ArchiveVerifier, *days: datetime) -> ArchiveVerifier:
    config = CONFIG.model_copy(
        update={
            "open_interest": OpenInterestConfig(
                excluded_days=[ExcludedDay(day=day.date(), reason="known fault") for day in days]
            )
        }
    )
    return ArchiveVerifier(verifier.exchange, verifier.archive, verifier.repo, config)


def days_saved(repo: Repository, symbol: str = BTC) -> set:
    series = Series("open_interest", "binanceusdm", symbol, "30m", VERIFIED_SOURCE)
    return {time.date() for time in saved(repo, series)}


async def test_excluding_a_day_removes_saved_readings_for_every_coin(
    verifier, repo, exchange, archive
) -> None:
    exchange.listed[TAO] = exchange.listed[BTC]
    await collect(verifier, symbols=(BTC, TAO))
    await verifier.run(symbols=[BTC, TAO])
    before, raw = saved(repo), original(repo)
    assert BAD_DAY.date() in days_saved(repo)
    archive.downloads.clear()

    # Only BTC is in this run, but the exclusion applies to TAO too.
    report = await excluding(verifier, BAD_DAY).run(symbols=[BTC])
    assert (report.status, archive.downloads) == ("ok", [])
    for symbol in (BTC, TAO):
        assert BAD_DAY.date() not in days_saved(repo, symbol)
        assert repo.shift_results("binanceusdm", symbol)[BAD_DAY.date()] == "unclear"
    # The next 00:00 reading came from the bad day's 23:55 label, so it's gone too.
    removed = set(before) - set(saved(repo))
    assert min(removed) == BAD_DAY
    assert max(removed) == BAD_DAY + DAY
    assert len(removed) == 49
    assert original(repo) == raw


async def test_recheck_never_brings_an_excluded_day_back(verifier, repo, archive) -> None:
    await collect(verifier)
    await excluding(verifier, BAD_DAY).run(symbols=[BTC])
    archive.downloads.clear()
    # Even if it's later removed from the settings, the database remembers it.
    await excluding(verifier).run(symbols=[BTC], recheck=True)
    assert BAD_DAY not in archive.downloads
    assert BAD_DAY.date() not in days_saved(repo)
    assert BAD_DAY + DAY not in saved(repo)
    assert repo.excluded_days("binanceusdm") == {BAD_DAY.date(): "known fault"}
    with repo.engine.connect() as connection:
        reason = connection.scalar(
            text("SELECT reason FROM oi_shift_checks WHERE day = :day"), {"day": BAD_DAY.date()}
        )
    assert reason == "excluded: known fault"


async def test_exclusion_still_applies_when_a_coin_fails(verifier, repo, exchange) -> None:
    await collect(verifier)
    await verifier.run(symbols=[BTC])
    exchange.prices_fail = True
    report = await excluding(verifier, BAD_DAY).run(symbols=[BTC], recheck=True)
    assert report.status == "failed"
    assert BAD_DAY.date() not in days_saved(repo)


def scale_amounts(archive: Archive, coins: list[str]) -> None:
    """Make amount AND value wrong by the same factor, so the price still looks right."""
    real = archive.download
    market_ids = {coin.split("/")[0] + "USDT" for coin in coins}

    async def download(market_id: str, day: datetime) -> bytes | None:
        content = await real(market_id, day)
        if market_id not in market_ids or day != BAD_DAY:
            return content
        lines = ["create_time,symbol,sum_open_interest,sum_open_interest_value"]
        for index in range(288):
            label = day + index * M5
            time = archive.taken_at(label, day)
            faulty = 11 <= time.hour < 13
            size = Decimal(1000) * (Decimal("0.4") if faulty else 1)
            lines.append(f"{label:%Y-%m-%d %H:%M:%S},{market_id},{size},{size * price(time)}")
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w") as file:
            file.writestr(f"{market_id}-metrics-{day:%Y-%m-%d}.csv", "\n".join(lines))
        return buffer.getvalue()

    archive.download = download


async def verify_coins(verifier: ArchiveVerifier, monkeypatch, faulty: int):
    # Smooth normal amounts, so only the fault can look like a jump.
    monkeypatch.setitem(globals(), "amount", lambda time: Decimal(1000))
    for coin in COINS:
        verifier.exchange.listed[coin] = datetime(2020, 1, 1, tzinfo=UTC)
    await collect(verifier, symbols=COINS)
    scale_amounts(verifier.archive, COINS[:faulty])
    return await excluding(verifier).run(symbols=COINS)


async def test_fault_on_five_coins_is_excluded_for_good(verifier, repo, monkeypatch) -> None:
    report = await verify_coins(verifier, monkeypatch, faulty=5)
    # Every coin's time check passed. Only the cross-coin check found the fault.
    assert report.days["unclear"] == 0
    assert list(report.excluded) == [BAD_DAY.date().isoformat()]
    assert all(BAD_DAY.date() not in days_saved(repo, coin) for coin in COINS)

    # Checking one coin again mustn't bring the day back, although the other
    # coins' readings for it are gone.
    report = await excluding(verifier).run(symbols=COINS[:1], recheck=True)
    assert report.excluded == {}
    assert BAD_DAY.date() not in days_saved(repo, COINS[0])
    assert "5 coins" in repo.excluded_days("binanceusdm")[BAD_DAY.date()]


async def test_jump_on_four_coins_is_kept(verifier, repo, monkeypatch) -> None:
    report = await verify_coins(verifier, monkeypatch, faulty=4)
    assert report.excluded == {}
    assert all(BAD_DAY.date() in days_saved(repo, coin) for coin in COINS)
    assert repo.excluded_days("binanceusdm") == {}
