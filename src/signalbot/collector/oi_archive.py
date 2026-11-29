"""Binance's public open interest archive (data.binance.vision), one file per day.

Files stay in memory and are never extracted to disk. A file is used only if
its SHA-256 checksum matches.
"""

import asyncio
import csv
import hashlib
import io
import logging
import zipfile
from datetime import UTC, datetime, timedelta

import httpx

from signalbot.config import RetryConfig
from signalbot.exchange.client import InvalidData, OpenInterestData, to_decimal
from signalbot.exchange.retry import Retrier, TransientError, raise_for_limit
from signalbot.timeutils import TIMEFRAMES, floor_time

log = logging.getLogger(__name__)

BASE_URL = "https://data.binance.vision/data/futures/um/daily/metrics"
SOURCE = "binance-vision:metrics"
DAY = TIMEFRAMES["1d"]
# Files are published late, so the newest days aren't expected yet.
PUBLICATION_DAYS = 2
# Real files are about 12 KB. These limits guard against a bad download.
MAX_ZIP_BYTES = 2_000_000
MAX_CSV_BYTES = 10_000_000
COLUMNS = {"create_time", "symbol", "sum_open_interest", "sum_open_interest_value"}


def last_expected_day(now: datetime) -> datetime:
    return floor_time(now, DAY) - PUBLICATION_DAYS * DAY


def verify_checksum(content: bytes, checksum: str, filename: str) -> None:
    parts = checksum.split()
    if len(parts) != 2 or parts[1].lstrip("*") != filename:
        raise TransientError(f"unexpected checksum file for {filename}")
    if hashlib.sha256(content).hexdigest() != parts[0].lower():
        raise TransientError(f"checksum does not match for {filename}")


def parse_metrics(
    content: bytes, market_id: str, day: datetime, step: timedelta
) -> list[OpenInterestData]:
    """Exact readings at each step within the day. Never interpolated.

    Rows aren't always in time order. Blank, zero or conflicting readings are
    left out, so they show up as gaps.
    """
    name = f"{market_id}-metrics-{day:%Y-%m-%d}.csv"
    try:
        with zipfile.ZipFile(io.BytesIO(content)) as archive:
            if archive.getinfo(name).file_size > MAX_CSV_BYTES:
                raise InvalidData(f"{name} is too large")
            text = archive.read(name).decode("utf-8")
    except (zipfile.BadZipFile, KeyError, UnicodeDecodeError) as error:
        raise InvalidData(f"cannot read {name}: {error}") from error

    reader = csv.DictReader(io.StringIO(text))
    if not COLUMNS <= set(reader.fieldnames or ()):
        raise InvalidData(f"{name} has unexpected columns: {reader.fieldnames}")

    readings: dict[datetime, OpenInterestData] = {}
    conflicts: set[datetime] = set()
    for row in reader:
        if row["symbol"] != market_id:
            raise InvalidData(f"{name} contains {row['symbol']}")
        timestamp = datetime.fromisoformat(row["create_time"]).replace(tzinfo=UTC)
        if not day <= timestamp < day + DAY or (timestamp - day) % step:
            continue
        if not row["sum_open_interest"] or not row["sum_open_interest_value"]:
            log.warning("%s: blank reading at %s", name, timestamp)
            continue
        reading = OpenInterestData(
            timestamp,
            to_decimal(row["sum_open_interest"]),
            to_decimal(row["sum_open_interest_value"]),
        )
        if reading.amount <= 0 or reading.value <= 0:
            log.warning("%s: reading of zero or less at %s", name, timestamp)
            continue
        if readings.setdefault(timestamp, reading) != reading:
            conflicts.add(timestamp)
    for timestamp in conflicts:
        log.warning("%s: conflicting readings at %s", name, timestamp)
        del readings[timestamp]
    return [readings[timestamp] for timestamp in sorted(readings)]


class OpenInterestArchive:
    """Downloads are limited separately from exchange API requests."""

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

    async def __aenter__(self) -> "OpenInterestArchive":
        return self

    async def __aexit__(self, *_: object) -> None:
        await self._client.aclose()

    async def download(self, market_id: str, day: datetime) -> bytes | None:
        """One day's verified ZIP file, or None if it doesn't exist (404)."""
        filename = f"{market_id}-metrics-{day:%Y-%m-%d}.zip"
        url = f"{BASE_URL}/{market_id}/{filename}"

        async def fetch() -> bytes | None:
            content = await self._get(url)
            if content is None:
                return None
            checksum = await self._get(f"{url}.CHECKSUM")
            if checksum is None:
                raise TransientError(f"no checksum published for {filename}")
            # A mismatch may be a damaged download, so it's retried. It's never used.
            verify_checksum(content, checksum.decode("utf-8", "replace"), filename)
            return content

        async with self._slots:
            return await self.retrier.run(filename, fetch)

    async def _get(self, url: str) -> bytes | None:
        try:
            async with self._client.stream("GET", url) as response:
                raise_for_limit("binance-vision", response.status_code, response.headers)
                if response.status_code == 404:
                    return None
                if response.status_code != 200:
                    raise TransientError(f"HTTP {response.status_code} for {url}")
                content = bytearray()
                async for chunk in response.aiter_bytes():
                    content += chunk
                    if len(content) > MAX_ZIP_BYTES:
                        raise InvalidData(f"{url} is too large")
                return bytes(content)
        except httpx.TransportError as error:
            raise TransientError(f"{type(error).__name__} for {url}") from error
