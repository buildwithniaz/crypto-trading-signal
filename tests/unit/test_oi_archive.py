import hashlib
import io
import zipfile
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import httpx
import pytest

from signalbot.collector.oi_archive import (
    OpenInterestArchive,
    last_expected_day,
    parse_metrics,
    verify_checksum,
)
from signalbot.config import load_config
from signalbot.exchange.client import InvalidData
from signalbot.exchange.retry import AccessBlocked, Retrier, TransientError

DAY = datetime(2026, 11, 27, tzinfo=UTC)
M30 = timedelta(minutes=30)
NAME = "BTCUSDT-metrics-2026-11-27"
HEADER = "create_time,symbol,sum_open_interest,sum_open_interest_value,other"


def make_zip(*rows: str, name: str = f"{NAME}.csv", header: str = HEADER) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr(name, "\n".join([header, *rows]))
    return buffer.getvalue()


def row(time: str, amount: str = "10.50", value: str = "999.9", symbol: str = "BTCUSDT") -> str:
    return f"{time},{symbol},{amount},{value},1"


def parse(*rows: str, step: timedelta = M30):
    return parse_metrics(make_zip(*rows), "BTCUSDT", DAY, step)


def test_reads_exact_values_from_unsorted_rows() -> None:
    readings = parse(
        row("2026-11-27 04:30:00", "2"),
        row("2026-11-27 00:05:00", "3"),
        row("2026-11-27 00:00:00", "98195.6340000000000000"),
    )
    assert [(r.timestamp, r.amount) for r in readings] == [
        (DAY, Decimal("98195.634")),
        (DAY + timedelta(hours=4, minutes=30), Decimal(2)),
    ]


def test_never_uses_a_nearby_reading_for_a_missing_one() -> None:
    assert parse(row("2026-11-27 00:25:00"), row("2026-11-27 00:30:01")) == []


def test_one_hour_skips_half_hour_readings() -> None:
    rows = [row("2026-11-27 01:00:00"), row("2026-11-27 01:30:00")]
    assert len(parse(*rows, step=timedelta(hours=1))) == 1


def test_bad_readings_are_left_out() -> None:
    readings = parse(
        row("2026-11-27 00:00:00", ""),
        row("2026-11-27 00:30:00", "0"),
        row("2026-11-27 01:00:00", "1"),
        row("2026-11-27 01:00:00", "2"),  # conflicts with the row above
        row("2026-11-27 01:30:00", "5"),
        row("2026-11-27 01:30:00", "5.0"),  # same value, so not a conflict
        row("2026-11-28 00:00:00", "7"),  # another day
    )
    assert [r.amount for r in readings] == [Decimal(5)]


@pytest.mark.parametrize(
    "content",
    [
        b"not a zip",
        make_zip(name="other.csv"),
        make_zip(header="create_time,symbol"),
        make_zip(row("2026-11-27 00:00:00", symbol="ETHUSDT")),
    ],
)
def test_wrong_files_are_rejected(content: bytes) -> None:
    with pytest.raises(InvalidData):
        parse_metrics(content, "BTCUSDT", DAY, M30)


def test_checksum() -> None:
    digest = hashlib.sha256(b"data").hexdigest()
    verify_checksum(b"data", f"{digest}  file.zip\n", "file.zip")
    for text in (f"{digest}  other.zip", f"{'0' * 64}  file.zip", ""):
        with pytest.raises(TransientError):
            verify_checksum(b"data", text, "file.zip")


def test_newest_two_days_are_not_expected_yet() -> None:
    now = datetime(2026, 11, 29, 13, 50, tzinfo=UTC)
    assert last_expected_day(now) == DAY


# --- downloads ------------------------------------------------------------


async def _no_wait(_: float) -> None:
    return None


def make_archive(handler) -> OpenInterestArchive:
    config = load_config().retry
    return OpenInterestArchive(
        config,
        2,
        transport=httpx.MockTransport(handler),
        retrier=Retrier("test", config, sleep=_no_wait),
    )


async def test_damaged_download_is_retried() -> None:
    good = make_zip(row("2026-11-27 00:00:00"))
    checksum = f"{hashlib.sha256(good).hexdigest()}  {NAME}.zip"
    downloads = [b"damaged", good]

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith(".CHECKSUM"):
            return httpx.Response(200, text=checksum)
        return httpx.Response(200, content=downloads.pop(0))

    async with make_archive(handler) as archive:
        assert await archive.download("BTCUSDT", DAY) == good
        assert archive.retrier.retries == 1


async def test_file_that_never_matches_its_checksum_is_not_used() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text=f"{'0' * 64}  {NAME}.zip")

    async with make_archive(handler) as archive:
        with pytest.raises(TransientError, match="does not match"):
            await archive.download("BTCUSDT", DAY)


async def test_missing_file_returns_none_but_server_error_fails() -> None:
    async with make_archive(lambda _: httpx.Response(404)) as archive:
        assert await archive.download("BTCUSDT", DAY) is None
    async with make_archive(lambda _: httpx.Response(500)) as archive:
        with pytest.raises(TransientError):
            await archive.download("BTCUSDT", DAY)


async def test_refused_access_stops_all_downloads() -> None:
    calls = 0

    def handler(_: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(403)

    async with make_archive(handler) as archive:
        for _ in range(3):
            with pytest.raises(AccessBlocked):
                await archive.download("BTCUSDT", DAY)
    assert calls == 1
