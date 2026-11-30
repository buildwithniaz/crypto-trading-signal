"""Archive listings, and strict checks on every daily file."""

import hashlib
import io
import zipfile
from datetime import UTC, date, datetime, timedelta
from urllib.parse import unquote
from xml.sax.saxutils import escape

import httpx
import pytest

from signalbot.collector.kline_archive import (
    PREFIX,
    FUNDING_PREFIX,
    ArchiveFile,
    KlineArchive,
    parse_candles,
    parse_daily,
    parse_funding,
)
from signalbot.config import load_config
from signalbot.exchange.client import InvalidData
from signalbot.exchange.retry import AccessBlocked, Retrier, TransientError

HEADER = (
    "open_time,open,high,low,close,volume,close_time,quote_volume,count,"
    "taker_buy_volume,taker_buy_quote_volume,ignore"
)


def make_file(market_id: str = "AUSDT", month: str = "2024-02") -> ArchiveFile:
    name = f"{market_id}-1d-{month}.zip"
    return ArchiveFile(f"{PREFIX}{market_id}/1d/{name}", market_id, month, 100)


def row(day: int, *, month: int = 2, hours: int = 0, **changes: str) -> str:
    opened = datetime(2024, month, day, hours, tzinfo=UTC)
    start = int(opened.timestamp() * 1000)
    values = {
        "open_time": str(start), "open": "10", "high": "12", "low": "9", "close": "11",
        "volume": "5", "close_time": str(start + 86_400_000 - 1), "quote_volume": "55",
        "count": "1", "a": "0", "b": "0", "ignore": "0",
    }  # fmt: skip
    return ",".join((values | changes).values())


def make_zip(lines: list[str], name: str = "AUSDT-1d-2024-02.csv") -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr(name, "\n".join(lines))
    return buffer.getvalue()


@pytest.mark.parametrize("header", [[HEADER], []])
def test_parses_files_with_or_without_a_header(header: list[str]) -> None:
    candles = parse_daily(make_zip([*header, row(2), row(1)]), make_file())
    assert [c.day for c in candles] == [date(2024, 2, 1), date(2024, 2, 2)]
    assert (candles[0].close, candles[0].volume, candles[0].quote_volume) == (11, 5, 55)


def test_flat_candles_without_volume_are_kept() -> None:
    """They show when a coin stopped trading."""
    flat = {"open": "1.59", "high": "1.59", "low": "1.59", "close": "1.59"}
    candles = parse_daily(make_zip([row(1, **flat, volume="0", quote_volume="0")]), make_file())
    assert candles[0].quote_volume == 0


def test_repeated_identical_rows_are_fine() -> None:
    assert len(parse_daily(make_zip([row(1), row(1)]), make_file())) == 1


@pytest.mark.parametrize(
    "lines",
    [
        [],
        [HEADER],
        [row(1), row(1, close="10")],  # two different candles for one day
        [row(1) + ",extra"],
        [row(1, hours=1)],
        [row(1, month=3)],
        [row(1, open_time=str(int(datetime(2024, 2, 1, tzinfo=UTC).timestamp() * 10**6)))],
        [row(1, close_time="0")],
        [row(1, open_time="abc")],
        [row(1, high="10.5")],
        [row(1, low="0")],
        [row(1, volume="-1")],
        [row(1, volume="nan")],
        [row(1, quote_volume="-1")],
        [row(1, quote_volume="0")],
        [row(1, volume="0")],
        [row(1), HEADER],
    ],
)
def test_anything_unexpected_rejects_the_whole_file(lines: list[str]) -> None:
    with pytest.raises(InvalidData):
        parse_daily(make_zip(lines), make_file())


def test_damaged_or_wrong_files_are_rejected() -> None:
    for content in (b"not a zip", make_zip([row(1)], "OTHERUSDT-1d-2024-02.csv")):
        with pytest.raises(InvalidData, match="cannot read"):
            parse_daily(content, make_file())


# --- 15m candles and funding ------------------------------------------------------

M15 = timedelta(minutes=15)


def row_15m(minute: int, day: int = 1, **changes: str) -> str:
    start = int(datetime(2024, 2, day, tzinfo=UTC).timestamp() * 1000) + minute * 60_000
    times = {"open_time": str(start), "close_time": str(start + 15 * 60_000 - 1)}
    return row(1, **(times | changes))


def test_15m_candles() -> None:
    file = make_file()
    candles = parse_candles(make_zip([row_15m(15), row_15m(0)]), file, M15)
    assert [c.timestamp.minute for c in candles] == [0, 15]
    for bad in ([row_15m(5)], [row(1)], [row_15m(0), row_15m(0, close="10")]):
        with pytest.raises(InvalidData):
            parse_candles(make_zip(bad), file, M15)


FUNDING_HEADER = "calc_time,funding_interval_hours,last_funding_rate"


def settlement(hour: float, rate: str = "0.0001", month: int = 2, offset_ms: int = 0) -> str:
    start = int(datetime(2024, month, 1, tzinfo=UTC).timestamp() * 1000)
    return f"{start + int(hour * 3_600_000) + offset_ms},8,{rate}"


def test_funding_keeps_exact_times_and_ignores_the_interval_column() -> None:
    lines = [FUNDING_HEADER, settlement(8, "-0.0002", offset_ms=15), settlement(0)]
    rates = parse_funding(make_zip(lines), make_file())
    assert [(t.hour, t.microsecond, str(r)) for t, r in rates] == [
        (0, 0, "0.0001"),
        (8, 15_000, "-0.0002"),
    ]


@pytest.mark.parametrize(
    "lines",
    [
        [],
        [FUNDING_HEADER],
        [settlement(0)],  # no header
        ["calc_time,last_funding_rate", "0,1"],
        [FUNDING_HEADER, settlement(0), settlement(0, "0.5")],
        [FUNDING_HEADER, settlement(0.5)],
        [FUNDING_HEADER, settlement(0, offset_ms=30_001)],
        [FUNDING_HEADER, settlement(0, month=3)],
        [FUNDING_HEADER, settlement(0, "nan")],
        [FUNDING_HEADER, settlement(0) + ",extra"],
        [FUNDING_HEADER, "abc,8,0.1"],
    ],
)
def test_unexpected_funding_rejects_the_whole_file(lines: list[str]) -> None:
    with pytest.raises(InvalidData):
        parse_funding(make_zip(lines), make_file())


async def test_funding_files_are_limited_to_the_requested_months() -> None:
    paths = [
        f"{FUNDING_PREFIX}AUSDT/AUSDT-fundingRate-{m}.zip"
        for m in ("2024-01", "2024-02", "2024-03", "2024-04")
    ]
    async with connect(Server(dict.fromkeys(paths, b"x"))) as archive:
        found = await archive.funding_files("AUSDT", "2024-02", "2024-03")
    assert [f.path for f in found] == paths[1:3]


# --- downloads -------------------------------------------------------------------


class Server:
    """A small copy of the archive, with two entries per listing page."""

    def __init__(self, files: dict[str, bytes]) -> None:
        self.files = files
        self.status: dict[str, list[int]] = {}
        self.checksums: dict[str, str] = {}
        self.listings = 0

    def __call__(self, request: httpx.Request) -> httpx.Response:
        if request.url.host.startswith("s3"):
            return self._list(request)
        path = unquote(request.url.path).removeprefix("/")
        if self.status.get(path):
            return httpx.Response(self.status[path].pop(0))
        target = path.removesuffix(".CHECKSUM")
        if target not in self.files:
            return httpx.Response(404)
        if path == target:
            return httpx.Response(200, content=self.files[path])
        default = hashlib.sha256(self.files[target]).hexdigest()
        name = target.rsplit("/", 1)[-1]
        return httpx.Response(200, text=f"{self.checksums.get(target, default)}  {name}\n")

    def _list(self, request: httpx.Request) -> httpx.Response:
        self.listings += 1
        prefix, marker = request.url.params["prefix"], request.url.params.get("marker", "")
        entries = set()
        for path in [*self.files, *(f"{path}.CHECKSUM" for path in self.files)]:
            if path.startswith(prefix):
                folder, separator, _ = path.removeprefix(prefix).partition("/")
                entries.add(prefix + folder + separator)
        ordered = sorted(entry for entry in entries if entry > marker)
        page, more = ordered[:2], len(ordered) > 2
        body = "".join(
            f"<CommonPrefixes><Prefix>{escape(e)}</Prefix></CommonPrefixes>"
            if e.endswith("/")
            else f"<Contents><Key>{escape(e)}</Key><Size>7</Size></Contents>"
            for e in page
        )
        following = f"<NextMarker>{escape(page[-1])}</NextMarker>" if more else ""
        return httpx.Response(
            200,
            text='<?xml version="1.0" encoding="UTF-8"?>'
            '<ListBucketResult xmlns="http://s3.amazonaws.com/doc/2006-03-01/">'
            f"<Prefix>{escape(prefix)}</Prefix><IsTruncated>{str(more).lower()}</IsTruncated>"
            f"{following}{body}</ListBucketResult>",
        )


def connect(handler) -> KlineArchive:  # noqa: ANN001
    async def no_wait(_: float) -> None:
        return None

    # The clock moves forward, so a cooldown never lasts.
    ticks = iter(range(0, 10**9, 1000))
    retrier = Retrier("test", load_config().retry, sleep=no_wait, clock=lambda: next(ticks))
    return KlineArchive(
        load_config().retry, 4, transport=httpx.MockTransport(handler), retrier=retrier
    )


async def test_symbols_include_chinese_and_settled_contracts() -> None:
    wanted = ["AUSDT", "BUSDT", "PUMPUSDT", "PUMPUSDTSETTLED", "XUSDTSETTLEDSETTLED", "龙虾USDT"]
    other = ["BTCUSDT_240628", "ETHBUSD", "ETHUSDC", "USDTBUSD", "BTCUSD1"]
    server = Server({f"{PREFIX}{n}/1d/{n}-1d-2024-02.zip": b"x" for n in [*wanted, *other]})
    async with connect(server) as archive:
        assert await archive.symbols() == sorted(wanted)
    assert server.listings > 1  # it read every page


async def test_files_are_limited_to_the_requested_months() -> None:
    paths = [f"{PREFIX}AUSDT/1d/AUSDT-1d-{m}.zip" for m in ("2022-08", "2022-09", "2023-01",
                                                          "2026-10", "2026-11")]  # fmt: skip
    extra = [f"{PREFIX}AUSDT/1d/AUSDT-1d-2023-01-05.zip", f"{PREFIX}AUSDT/1d/readme.txt"]
    async with connect(Server(dict.fromkeys([*paths, *extra], b"x"))) as archive:
        found = await archive.files("AUSDT", "1d")
        assert [f.month for f in found] == ["2022-09", "2023-01", "2026-10"]
        assert found[0] == ArchiveFile(paths[1], "AUSDT", "2022-09", 7)
        # Another symbol that starts with the same name isn't included.
        assert await archive.files("AUSD", "1d") == []


async def test_download_checks_the_checksum_and_handles_chinese_names() -> None:
    file = make_file("龙虾USDT")
    async with connect(Server({file.path: b"content"})) as archive:
        assert await archive.download(file) == b"content"


async def test_wrong_checksum_is_never_used() -> None:
    file = make_file()
    server = Server({file.path: b"content"})
    server.checksums[file.path] = "0" * 64
    async with connect(server) as archive:
        with pytest.raises(TransientError, match="checksum"):
            await archive.download(file)


async def test_temporary_errors_are_retried_but_missing_files_and_bans_are_not() -> None:
    file = make_file()
    server = Server({file.path: b"content"})
    server.status[file.path] = [503, 429]
    async with connect(server) as archive:
        assert await archive.download(file) == b"content"
        # It was listed, so leaving it out could change a ranking.
        with pytest.raises(InvalidData, match="not found"):
            await archive.download(make_file("GONEUSDT"))
        server.status[file.path] = [403]
        with pytest.raises(AccessBlocked):
            await archive.download(file)
        with pytest.raises(AccessBlocked):
            await archive.symbols()


@pytest.mark.parametrize(
    "body",
    [
        "not xml",
        "<ListBucketResult/>",
        '<ListBucketResult xmlns="http://s3.amazonaws.com/doc/2006-03-01/">'
        "<IsTruncated>true</IsTruncated></ListBucketResult>",
    ],
)
async def test_unexpected_listings_are_errors_not_empty_results(body: str) -> None:
    async with connect(lambda _: httpx.Response(200, text=body)) as archive:
        with pytest.raises(InvalidData):
            await archive.symbols()


async def test_listing_that_repeats_a_page_is_an_error() -> None:
    body = (
        '<ListBucketResult xmlns="http://s3.amazonaws.com/doc/2006-03-01/">'
        "<IsTruncated>true</IsTruncated><NextMarker>same</NextMarker></ListBucketResult>"
    )
    async with connect(lambda _: httpx.Response(200, text=body)) as archive:
        with pytest.raises(InvalidData, match="move forward"):
            await archive.symbols()


def test_dates_cover_the_approved_period() -> None:
    from signalbot.collector import kline_archive

    assert (kline_archive.FIRST_MONTH, kline_archive.LAST_MONTH) == ("2022-09", "2026-10")
    assert kline_archive.DAY == timedelta(days=1)
