"""Daily candles from Binance's public archive, for rebuilding past watchlists.

Files stay in memory and are never extracted to disk. A file is used only if
its SHA-256 checksum matches. Downloads can be stopped and resumed.
"""

import asyncio
import csv
import hashlib
import io
import logging
import re
import zipfile
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any
from urllib.parse import quote
from xml.etree import ElementTree

import httpx
from sqlalchemy import Engine, text

from signalbot.collector.oi_archive import verify_checksum
from signalbot.concurrency import run_limited
from signalbot.config import RetryConfig
from signalbot.exchange.client import InvalidData, parse_candle, to_decimal
from signalbot.exchange.retry import Retrier, TransientError, raise_for_limit
from signalbot.timeutils import from_ms

log = logging.getLogger(__name__)

FILES_URL = "https://data.binance.vision"
LIST_URL = "https://s3-ap-northeast-1.amazonaws.com/data.binance.vision"
PREFIX = "data/futures/um/monthly/klines/"
XML = "{http://s3.amazonaws.com/doc/2006-03-01/}"
# Any characters, because some symbols are in Chinese. Old contracts can end in
# SETTLED, and may be different from a newer contract with the same base name.
SYMBOL = re.compile(r"[^_/]+USDT(SETTLED)*")
FIRST_MONTH = "2022-09"
LAST_MONTH = "2026-10"
MAX_BYTES = 5_000_000
DAY = timedelta(days=1)
COLUMNS = 12


@dataclass(frozen=True)
class ArchiveFile:
    path: str
    market_id: str
    month: str  # YYYY-MM
    size: int


@dataclass(frozen=True)
class DailyCandle:
    day: date
    open: Decimal
    high: Decimal
    low: Decimal
    close: Decimal
    volume: Decimal
    quote_volume: Decimal


def parse_daily(content: bytes, file: ArchiveFile) -> list[DailyCandle]:
    """Every candle in the file. Anything unexpected rejects the whole file."""
    name = file.path.rsplit("/", 1)[-1].removesuffix(".zip") + ".csv"
    try:
        with zipfile.ZipFile(io.BytesIO(content)) as archive:
            if archive.getinfo(name).file_size > MAX_BYTES:
                raise InvalidData(f"{name} is too large")
            lines = archive.read(name).decode("utf-8").splitlines()
    except (zipfile.BadZipFile, KeyError, UnicodeDecodeError) as error:
        raise InvalidData(f"cannot read {name}: {error}") from error

    candles: dict[date, DailyCandle] = {}
    for number, row in enumerate(csv.reader(lines), start=1):
        if number == 1 and row and row[0] == "open_time":
            continue  # older files have no header
        if len(row) != COLUMNS:
            raise InvalidData(f"{name} line {number} has {len(row)} columns")
        try:
            opened, closed = from_ms(int(row[0])), from_ms(int(row[6]))
        except (ValueError, OverflowError) as error:
            raise InvalidData(f"{name} line {number} has a bad time") from error
        if opened != datetime(opened.year, opened.month, opened.day, tzinfo=UTC):
            raise InvalidData(f"{name} line {number} doesn't start at midnight UTC")
        if closed != opened + DAY - timedelta(milliseconds=1) or f"{opened:%Y-%m}" != file.month:
            raise InvalidData(f"{name} line {number} has the wrong dates")
        values = parse_candle(row[:6])  # checks the prices and volume
        quote_volume = to_decimal(row[7])
        if quote_volume < 0 or (quote_volume > 0) != (values.volume > 0):
            raise InvalidData(f"{name} line {number} has volumes that don't agree")
        candle = DailyCandle(
            opened.date(), values.open, values.high, values.low, values.close,
            values.volume, quote_volume,
        )  # fmt: skip
        if candles.setdefault(candle.day, candle) != candle:
            raise InvalidData(f"{name} has two different candles for {candle.day}")
    if not candles:
        raise InvalidData(f"{name} is empty")
    return [candles[day] for day in sorted(candles)]


class KlineArchive:
    def __init__(
        self,
        retry: RetryConfig,
        concurrency: int,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
        retrier: Retrier | None = None,
    ) -> None:
        self.retrier = retrier or Retrier("binance-vision", retry)
        self._slots = asyncio.Semaphore(concurrency)
        self._client = httpx.AsyncClient(timeout=30, transport=transport)

    async def __aenter__(self) -> "KlineArchive":
        return self

    async def __aexit__(self, *_: object) -> None:
        await self._client.aclose()

    async def symbols(self) -> list[str]:
        """Every USDT perpetual symbol ever archived, including delisted ones."""
        folders, _ = await self._list(PREFIX)
        names = [folder.removeprefix(PREFIX).rstrip("/") for folder in folders]
        return sorted(name for name in names if SYMBOL.fullmatch(name))

    async def files(
        self,
        market_id: str,
        timeframe: str,
        first: str = FIRST_MONTH,
        last: str = LAST_MONTH,
    ) -> list[ArchiveFile]:
        """Monthly files from first to last, inclusive. Lists them without downloading."""
        prefix = f"{PREFIX}{market_id}/{timeframe}/"
        start = f"{prefix}{market_id}-{timeframe}-"
        _, entries = await self._list(prefix)
        found = []
        for path, size in entries:
            month = path.removeprefix(start).removesuffix(".zip")
            if (
                path == f"{start}{month}.zip"
                and re.fullmatch(r"\d{4}-\d{2}", month)
                and first <= month <= last
            ):
                found.append(ArchiveFile(path, market_id, month, size))
        return sorted(found, key=lambda file: file.month)

    async def download(self, file: ArchiveFile) -> bytes:
        """The file, once its checksum matches. A listed file that's missing is an error."""
        name = file.path.rsplit("/", 1)[-1]
        url = f"{FILES_URL}/{quote(file.path)}"

        async def fetch() -> bytes:
            content = await self._get(url)
            checksum = await self._get(f"{url}.CHECKSUM")
            verify_checksum(content, checksum.decode("utf-8", "replace"), name)
            return content

        async with self._slots:
            return await self.retrier.run(name, fetch)

    async def _list(self, prefix: str) -> tuple[list[str], list[tuple[str, int]]]:
        """Folders and files directly under the prefix, from every page."""
        folders: list[str] = []
        files: list[tuple[str, int]] = []
        marker = ""
        while True:
            params = {"prefix": prefix, "delimiter": "/"}
            if marker:
                params["marker"] = marker

            async def fetch(params: dict[str, str] = params) -> bytes:
                return await self._get(LIST_URL, params)

            async with self._slots:
                content = await self.retrier.run(f"list {prefix}", fetch)
            try:
                root = ElementTree.fromstring(content)
                for item in root.findall(f"{XML}CommonPrefixes"):
                    folders.append(_text(item, "Prefix"))
                for item in root.findall(f"{XML}Contents"):
                    files.append((_text(item, "Key"), int(_text(item, "Size"))))
                more = {"true": True, "false": False}[_text(root, "IsTruncated")]
                following = _text(root, "NextMarker") if more else ""
            except (ElementTree.ParseError, KeyError, ValueError) as error:
                raise InvalidData(f"unexpected listing for {prefix}: {error!r}") from error
            if not more:
                return folders, files
            if following <= marker:
                raise InvalidData(f"the listing for {prefix} doesn't move forward")
            marker = following

    async def _get(self, url: str, params: dict[str, Any] | None = None) -> bytes:
        try:
            async with self._client.stream("GET", url, params=params) as response:
                raise_for_limit("binance-vision", response.status_code, response.headers)
                if response.status_code == 404:
                    raise InvalidData(f"not found: {url}")
                if response.status_code != 200:
                    raise TransientError(f"HTTP {response.status_code} for {url}")
                content = bytearray()
                async for chunk in response.aiter_bytes():
                    content += chunk
                    if len(content) > MAX_BYTES:
                        raise InvalidData(f"{url} is too large")
                return bytes(content)
        except httpx.TransportError as error:
            raise TransientError(f"{type(error).__name__} for {url}") from error


def _text(parent: ElementTree.Element, name: str) -> str:
    value = parent.findtext(f"{XML}{name}")
    if not value:
        raise ValueError(f"missing {name}")
    return value


@dataclass
class DailyReport:
    symbols: int = 0
    files: int = 0
    new_files: int = 0
    new_bytes: int = 0
    new_candles: int = 0
    errors: dict[str, str] = field(default_factory=dict)

    @property
    def complete(self) -> bool:
        """Watchlists need every file, because one missing coin can change a ranking."""
        return not self.errors and self.files > 0


async def download_daily(
    archive: KlineArchive, engine: Engine, concurrency: int
) -> DailyReport:
    """Download every missing daily file. Each file is saved in its own transaction."""
    report = DailyReport()
    symbols = await archive.symbols()
    report.symbols = len(symbols)
    wanted: list[ArchiveFile] = []
    for symbol, result in await run_limited(
        symbols, concurrency, lambda name: archive.files(name, "1d")
    ):
        if isinstance(result, Exception):
            report.errors[symbol] = f"{type(result).__name__}: {result}"
        else:
            wanted += result
    report.files = len(wanted)

    with engine.connect() as connection:
        saved = set(connection.scalars(text("SELECT path FROM research.archive_files")))
    missing = [file for file in wanted if file.path not in saved]
    log.info("%d symbols, %d daily files, %d to download", len(symbols), len(wanted), len(missing))

    async def load(file: ArchiveFile) -> None:
        content = await archive.download(file)
        candles = parse_daily(content, file)
        save_daily(engine, file, content, candles)
        report.new_files += 1
        report.new_bytes += len(content)
        report.new_candles += len(candles)
        if report.new_files % 2000 == 0:
            log.info("%d of %d files saved", report.new_files, len(missing))

    for file, result in await run_limited(missing, concurrency, load):
        if isinstance(result, Exception):
            report.errors[file.path] = f"{type(result).__name__}: {result}"
    return report


def save_daily(
    engine: Engine, file: ArchiveFile, content: bytes, candles: Sequence[DailyCandle]
) -> None:
    with engine.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO research.archive_files "
                "(path, market_id, timeframe, sha256, bytes, candles) "
                "VALUES (:path, :market_id, '1d', :sha256, :bytes, :candles)"
            ),
            {
                "path": file.path,
                "market_id": file.market_id,
                "sha256": hashlib.sha256(content).hexdigest(),
                "bytes": len(content),
                "candles": len(candles),
            },
        )
        connection.execute(
            text(
                "INSERT INTO research.daily_candles (market_id, day, open, high, low, close, "
                "volume, quote_volume, source_path) VALUES (:market_id, :day, :open, :high, "
                ":low, :close, :volume, :quote_volume, :path)"
            ),
            [{"market_id": file.market_id, "path": file.path, **vars(c)} for c in candles],
        )
