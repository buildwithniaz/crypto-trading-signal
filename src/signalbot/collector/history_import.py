"""Download 15m candles and funding for past watchlist coins, before the holdout only.

Three separate checks keep holdout data out: which files are requested, the
date of every row here, and the database itself (migration 0007).

Each file is saved in its own transaction, so it's safe to stop and resume.
"""

import hashlib
import logging
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from typing import Any

import psycopg
from sqlalchemy import Engine, text

from signalbot.collector.funding import unusual_spacing
from signalbot.collector.kline_archive import (
    ArchiveFile,
    KlineArchive,
    parse_candles,
    parse_funding,
)
from signalbot.concurrency import run_limited
from signalbot.marketdata.scope import HOLDOUT_START
from signalbot.timeutils import TIMEFRAMES

log = logging.getLogger(__name__)

CANDLES, FUNDING = "15m", "funding"
STEP = TIMEFRAMES["15m"]
LAST_MONTH = f"{HOLDOUT_START - timedelta(days=1):%Y-%m}"

# These coins' 04:00 settlement is missing from the API. The user decided on
# 29 November 2026 to leave it missing, so never take it from the archive.
GAP_START = datetime(2026, 6, 24, 3, 0, tzinfo=UTC)
GAP_END = datetime(2026, 6, 24, 5, 0, tzinfo=UTC)
GAP_COINS = frozenset({"AKEUSDT", "ENAUSDT", "EVAAUSDT", "HYPEUSDT", "PUMPUSDT", "TAOUSDT"})

COPY_CANDLES = (
    "COPY research.candles_15m "
    '(market_id, "timestamp", open, high, low, close, volume, source_path) FROM STDIN'
)
COPY_FUNDING = (
    'COPY research.funding_rates (market_id, "timestamp", rate, source_path) FROM STDIN'
)
Row = tuple[Any, ...]


class HoldoutData(RuntimeError):
    """A file or row is from the holdout. It must never be saved."""


@dataclass
class ImportReport:
    symbols: int = 0
    files: int = 0
    new_files: int = 0
    new_bytes: int = 0
    new_rows: dict[str, int] = field(default_factory=lambda: {CANDLES: 0, FUNDING: 0})
    # Rows left out because they're from before the coin's start date.
    too_early: dict[str, int] = field(default_factory=dict)
    # Settlements in the June 2026 gap that the archive has. None were saved.
    gap_left_out: list[str] = field(default_factory=list)
    gaps: int = 0
    errors: dict[str, str] = field(default_factory=dict)

    @property
    def complete(self) -> bool:
        return not self.errors and self.files > 0


@dataclass(frozen=True)
class _Job:
    kind: str
    file: ArchiveFile


async def import_history(
    archive: KlineArchive,
    engine: Engine,
    wanted: Mapping[str, tuple[str, str]],
    valid_from: Mapping[str, date],
    concurrency: int,
) -> ImportReport:
    """`wanted` has the first and last month for each coin, inclusive."""
    for market_id, (_, last) in wanted.items():
        if last > LAST_MONTH:
            raise HoldoutData(f"{market_id} asks for {last}, which is in the holdout")
    report = ImportReport(symbols=len(wanted))

    async def find(market_id: str) -> list[_Job]:
        first, last = wanted[market_id]
        candles = await archive.files(market_id, CANDLES, first, last)
        funding = await archive.funding_files(market_id, first, last)
        if not candles or not funding:
            raise RuntimeError("no candle or funding files")
        return [_Job(CANDLES, f) for f in candles] + [_Job(FUNDING, f) for f in funding]

    jobs: list[_Job] = []
    for market_id, result in await run_limited(sorted(wanted), concurrency, find):
        if isinstance(result, Exception):
            report.errors[market_id] = f"{type(result).__name__}: {result}"
        else:
            jobs += result
    report.files = len(jobs)
    with engine.connect() as connection:
        saved = set(connection.scalars(text("SELECT path FROM research.archive_files")))
    missing = [job for job in jobs if job.file.path not in saved]
    log.info("%d coins, %d files, %d to download", len(wanted), len(jobs), len(missing))

    async def load(job: _Job) -> None:
        if job.file.month > LAST_MONTH:
            raise HoldoutData(f"{job.file.path} is in the holdout")
        content = await archive.download(job.file)
        rows = _rows(job, content, valid_from.get(job.file.market_id), report)
        _save(engine, job, content, rows)
        report.new_files += 1
        report.new_bytes += len(content)
        report.new_rows[job.kind] += len(rows)
        if report.new_files % 500 == 0:
            log.info("%d of %d files saved", report.new_files, len(missing))

    for job, result in await run_limited(missing, concurrency, load):
        if isinstance(result, Exception):
            report.errors[job.file.path] = f"{type(result).__name__}: {result}"
    if report.complete:
        report.gaps = save_funding_gaps(engine)
    return report


def _rows(
    job: _Job, content: bytes, valid_from: date | None, report: ImportReport
) -> list[Row]:
    market_id, path = job.file.market_id, job.file.path
    if job.kind == CANDLES:
        rows: list[Row] = [
            (market_id, c.timestamp, c.open, c.high, c.low, c.close, c.volume, path)
            for c in parse_candles(content, job.file, STEP)
        ]
    else:
        rows = [(market_id, time, rate, path) for time, rate in parse_funding(content, job.file)]

    kept = []
    for row in rows:
        time: datetime = row[1]
        if time >= HOLDOUT_START:
            raise HoldoutData(f"{path} has a row from {time.isoformat()}")
        if valid_from and time.date() < valid_from:
            report.too_early[path] = report.too_early.get(path, 0) + 1
        elif job.kind == FUNDING and market_id in GAP_COINS and GAP_START <= time < GAP_END:
            report.gap_left_out.append(f"{market_id} {time.isoformat()}")
        else:
            kept.append(row)
    return kept


def _save(engine: Engine, job: _Job, content: bytes, rows: Sequence[Row]) -> None:
    with engine.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO research.archive_files "
                "(path, market_id, timeframe, sha256, bytes, candles) "
                "VALUES (:path, :market_id, :kind, :sha256, :bytes, :rows)"
            ),
            {
                "path": job.file.path,
                "market_id": job.file.market_id,
                "kind": job.kind,
                "sha256": hashlib.sha256(content).hexdigest(),
                "bytes": len(content),
                "rows": len(rows),
            },
        )
        driver: psycopg.Connection = connection.connection.driver_connection
        with (
            driver.cursor() as cursor,
            cursor.copy(COPY_CANDLES if job.kind == CANDLES else COPY_FUNDING) as copy,
        ):
            for row in rows:
                copy.write_row(row)


def save_funding_gaps(engine: Engine) -> int:
    """Find and replace every coin's gaps. This never adds a rate.

    It uses the same rule as the collector. That needs the next settlement too,
    but a gap can only make funding unavailable.
    """
    times = _by_coin(
        engine, 'SELECT market_id, "timestamp" FROM research.funding_rates ORDER BY 1, 2'
    )
    rows = [
        {"market_id": market_id, "start": gap.start, "end": gap.end}
        for market_id, settled in times.items()
        # Starting from the first settlement means it can't be counted as a gap.
        for gap in unusual_spacing(settled, settled[0])
    ]
    with engine.begin() as connection:
        connection.execute(text("DELETE FROM research.funding_gaps"))
        if rows:
            connection.execute(
                text(
                    'INSERT INTO research.funding_gaps (market_id, start, "end") '
                    'VALUES (:market_id, :start, :end)'
                ),
                rows,
            )
    return len(rows)


def _by_coin(engine: Engine, query: str) -> dict[str, list[datetime]]:
    found: dict[str, list[datetime]] = {}
    with engine.connect() as connection:
        for market_id, time in connection.execute(text(query)):
            found.setdefault(market_id, []).append(time)
    return found

