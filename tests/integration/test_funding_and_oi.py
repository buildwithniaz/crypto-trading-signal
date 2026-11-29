import io
import zipfile
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from fakes import BTC, NOW, FakeExchange

from signalbot.collector.oi_archive import SOURCE
from signalbot.collector.open_interest import compare_sources
from signalbot.collector.runner import Collector
from signalbot.config import load_config
from signalbot.db.repository import Repository, Series

CONFIG = load_config()
FUNDING = Series("funding", "binanceusdm", BTC)
API = Series("open_interest", "binanceusdm", BTC, "1h", "binanceusdm:rest")
ARCHIVE = Series("open_interest", "binanceusdm", BTC, "1h", SOURCE)
DAY = timedelta(days=1)


class FakeArchive:
    def __init__(self) -> None:
        self.amount = "100"
        self.missing_days: set[datetime] = set()
        self.failing_days: set[datetime] = set()
        self.downloads: list[datetime] = []

    async def download(self, market_id: str, day: datetime) -> bytes | None:
        if day in self.failing_days:
            raise ConnectionError("lost")
        self.downloads.append(day)
        if day in self.missing_days:
            return None
        lines = ["create_time,symbol,sum_open_interest,sum_open_interest_value"]
        for index in reversed(range(288)):
            time = day + timedelta(minutes=5 * index)
            lines.append(f"{time:%Y-%m-%d %H:%M:%S},{market_id},{self.amount},5000")
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w") as file:
            file.writestr(f"{market_id}-metrics-{day:%Y-%m-%d}.csv", "\n".join(lines))
        return buffer.getvalue()


@pytest.fixture
def exchange() -> FakeExchange:
    exchange = FakeExchange()
    start = datetime(2025, 12, 1, tzinfo=UTC)
    # A few milliseconds late, as on the real exchange.
    exchange.funding_times = [
        start + i * timedelta(hours=8) + timedelta(milliseconds=i % 3) for i in range(400)
    ]
    return exchange


@pytest.fixture
def archive() -> FakeArchive:
    return FakeArchive()


@pytest.fixture
def collector(repo: Repository, exchange: FakeExchange, archive: FakeArchive) -> Collector:
    return Collector(exchange, repo, CONFIG, archive)


async def run(collector: Collector, dataset: str, *, full: bool = True, days: int | None = 60):
    return await collector.run(
        "test", full=full, days=days, symbols=[BTC], datasets=[dataset]
    )


# --- funding --------------------------------------------------------------


async def test_funding_backfill_repeat_and_update(collector, repo, exchange) -> None:
    first = await run(collector, "funding")
    assert (first.status, first.inserted, first.missing) == ("ok", 60 * 3, 0)
    assert repo.bounds(FUNDING)[1] <= NOW  # nothing that hasn't settled yet
    assert (await run(collector, "funding")).inserted == 0

    exchange.now = NOW + timedelta(hours=16)
    exchange.requests.clear()
    update = await run(collector, "funding", full=False, days=None)
    assert (update.inserted, update.revised) == (2, 0)
    assert exchange.requests[0][3] >= NOW - timedelta(hours=33)


async def test_missed_funding_is_flagged_for_review(collector, repo, exchange) -> None:
    missed = exchange.funding_times.pop(200)
    report = await run(collector, "funding")
    assert report.missing == 1
    [gap] = repo.gaps("binanceusdm")
    assert gap.status == "review"
    assert gap.start < missed < gap.end


# --- open interest --------------------------------------------------------


async def test_api_and_archive_are_stored_separately(collector, repo, archive) -> None:
    report = await run(collector, "open_interest")
    assert (report.status, report.missing, report.oi_sources_differ) == ("ok", 0, [])

    # The API goes back 28 days. The archive has all 60, except the newest days.
    assert repo.bounds(API)[0] == NOW.replace(hour=13, minute=0) - 28 * DAY
    assert repo.bounds(ARCHIVE)[0] == NOW.replace(hour=13, minute=0) - 60 * DAY
    assert repo.bounds(ARCHIVE)[1] == datetime(2026, 2, 27, 23, tzinfo=UTC)
    # One file per day covers both 30m and 1h.
    assert len(archive.downloads) == len(set(archive.downloads)) == 59

    comparison = compare_sources(repo, "binanceusdm", BTC, "1h", API.source)
    assert comparison.compatible and comparison.overlap > 600


async def test_repeating_oi_backfill_downloads_nothing_again(collector, archive) -> None:
    await run(collector, "open_interest")
    archive.downloads.clear()
    report = await run(collector, "open_interest")
    assert (report.inserted, report.revised, archive.downloads) == (0, 0, [])


async def test_different_values_are_reported_and_kept_apart(collector, repo, archive) -> None:
    archive.amount = "101"
    report = await run(collector, "open_interest")
    assert report.oi_sources_differ == [f"{BTC} 30m", f"{BTC} 1h"]
    comparison = compare_sources(repo, "binanceusdm", BTC, "1h", API.source)
    assert not comparison.compatible
    assert comparison.mismatched == comparison.overlap
    time = NOW.replace(hour=0, minute=0) - 10 * DAY
    assert repo.open_interest_values(API, time, time)[time][0] == Decimal(100)
    assert repo.open_interest_values(ARCHIVE, time, time)[time][0] == Decimal(101)


async def test_too_little_overlap_is_not_compatible(repo) -> None:
    assert not compare_sources(repo, "binanceusdm", BTC, "1h", API.source).compatible


async def test_interrupted_archive_download_resumes(collector, archive) -> None:
    failing = NOW.replace(hour=0, minute=0) - 20 * DAY
    archive.failing_days = {failing}
    report = await run(collector, "open_interest")
    assert report.status == "partial"
    assert "1 of 59 archive days failed" in report.errors[f"open_interest archive {BTC}"]

    archive.failing_days = set()
    archive.downloads.clear()
    assert (await run(collector, "open_interest")).status == "ok"
    assert archive.downloads == [failing]


async def test_missing_archive_day_becomes_unavailable(collector, repo, archive) -> None:
    day = NOW.replace(hour=0, minute=0) - 20 * DAY
    archive.missing_days = {day}
    for expected in ((48 + 24, 0), (48 + 24, 0), (0, 48 + 24)):
        report = await run(collector, "open_interest")
        assert (report.missing, report.unavailable) == expected
    assert repo.timestamps(ARCHIVE, day, day + DAY - timedelta(hours=1)) == []


async def test_long_downtime_never_requests_data_the_api_rejects(
    collector, repo, exchange
) -> None:
    await run(collector, "open_interest", days=5)
    exchange.now = NOW + 60 * DAY
    for full in (False, True):  # the fake fails if asked for data over 30 days old
        assert (await run(collector, "open_interest", full=full, days=None)).status == "ok"


async def test_updates_do_not_use_the_archive(collector, archive, exchange) -> None:
    await run(collector, "open_interest", days=5)
    archive.downloads.clear()
    exchange.now = NOW + 5 * DAY
    report = await run(collector, "open_interest", full=False, days=None)
    assert (report.status, report.inserted, archive.downloads) == ("ok", 5 * (48 + 24), [])


async def test_okx_collects_only_the_timeframes_it_supports(repo, archive) -> None:
    exchange = FakeExchange("okx")
    report = await run(Collector(exchange, repo, CONFIG, archive), "open_interest", days=2)
    assert report.status == "ok"
    assert {request[2] for request in exchange.requests} == {"1h"}
    assert archive.downloads == []
