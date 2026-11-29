"""All reads and writes used by the collector."""

import logging
import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from typing import Any

from sqlalchemy import Date, Engine, Table, and_, cast, delete, func, insert, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert

from signalbot.db.models import (
    Candle,
    CollectionRun,
    DataGap,
    FundingRate,
    Instrument,
    OpenInterest,
    OpenInterestExcludedDay,
    OpenInterestShiftCheck,
    SeriesCoverage,
    UniverseMember,
    UniverseSnapshot,
)

log = logging.getLogger(__name__)

BATCH_SIZE = 1000
Row = dict[str, Any]


@dataclass(frozen=True)
class WriteResult:
    inserted: int = 0
    revised: int = 0

    def __add__(self, other: "WriteResult") -> "WriteResult":
        return WriteResult(self.inserted + other.inserted, self.revised + other.revised)


@dataclass(frozen=True)
class Series:
    """One time series, e.g. binanceusdm BTC/USDT:USDT 15m candles."""

    dataset: str  # candles, funding or open_interest
    exchange: str
    symbol: str
    timeframe: str = ""
    source: str = ""

    @property
    def table(self) -> Table:
        return TABLES[self.dataset]

    def filters(self) -> list[Any]:
        columns = self.table.c
        result = [columns.exchange == self.exchange, columns.symbol == self.symbol]
        if self.dataset != "funding":
            result.append(columns.timeframe == self.timeframe)
        if self.dataset == "open_interest":
            result.append(columns.source == self.source)
        return result


@dataclass(frozen=True)
class MissingRange:
    start: datetime
    end: datetime  # inclusive
    missing: int


TABLES: dict[str, Table] = {
    "candles": Candle.__table__,
    "funding": FundingRate.__table__,
    "open_interest": OpenInterest.__table__,
}
VALUE_COLUMNS: dict[str, tuple[str, ...]] = {
    "candles": ("open", "high", "low", "close", "volume"),
    "funding": ("rate",),
    "open_interest": ("amount", "value"),
}


class Repository:
    def __init__(self, engine: Engine) -> None:
        self.engine = engine

    # --- time series -----------------------------------------------------

    def write(self, series: Series, rows: Sequence[Row]) -> WriteResult:
        """Insert new rows and update changed ones, in one transaction.

        Unchanged rows are left alone, so repeating a fetch changes nothing.
        """
        if not rows:
            return WriteResult()
        table, value_columns = series.table, VALUE_COLUMNS[series.dataset]
        by_time = {row["timestamp"]: row for row in rows}
        inserted: list[Row] = []
        revised: list[Row] = []
        with self.engine.begin() as connection:
            existing = {
                row.timestamp: row
                for row in connection.execute(
                    select(table.c.timestamp, *(table.c[name] for name in value_columns)).where(
                        *series.filters(),
                        table.c.timestamp.between(min(by_time), max(by_time)),
                    )
                )
            }
            for timestamp, row in by_time.items():
                old = existing.get(timestamp)
                if old is None:
                    inserted.append(row)
                    continue
                changes = {
                    name: (str(getattr(old, name)), str(row[name]))
                    for name in value_columns
                    if getattr(old, name) != row[name]
                }
                if changes:
                    log.warning("revised %s at %s: %s", series, timestamp.isoformat(), changes)
                    revised.append(row)

            changed = inserted + revised
            for offset in range(0, len(changed), BATCH_SIZE):
                statement = pg_insert(table).values(changed[offset : offset + BATCH_SIZE])
                connection.execute(
                    statement.on_conflict_do_update(
                        index_elements=list(table.primary_key.columns),
                        # ingested_at is kept: it records when we first saved the row.
                        set_={name: statement.excluded[name] for name in value_columns}
                        | {"updated_at": func.now()},
                    )
                )
        return WriteResult(len(inserted), len(revised))

    def timestamps(self, series: Series, start: datetime, end: datetime) -> list[datetime]:
        """Saved timestamps from start to end, inclusive, in order."""
        column = series.table.c.timestamp
        query = (
            select(column).where(*series.filters(), column.between(start, end)).order_by(column)
        )
        with self.engine.connect() as connection:
            return list(connection.scalars(query))

    def bounds(self, series: Series) -> tuple[datetime | None, datetime | None, int]:
        """First timestamp, last timestamp and row count."""
        column = series.table.c.timestamp
        query = select(func.min(column), func.max(column), func.count()).where(*series.filters())
        with self.engine.connect() as connection:
            first, last, count = connection.execute(query).one()
        return first, last, count

    def open_interest_values(
        self, series: Series, start: datetime, end: datetime
    ) -> dict[datetime, tuple[Any, Any]]:
        table = OpenInterest.__table__
        query = select(table.c.timestamp, table.c.amount, table.c.value).where(
            *series.filters(), table.c.timestamp.between(start, end)
        )
        with self.engine.connect() as connection:
            return {row.timestamp: (row.amount, row.value) for row in connection.execute(query)}

    def coverage_start(self, series: Series) -> datetime | None:
        table = SeriesCoverage.__table__
        query = select(table.c.start).where(
            table.c.dataset == series.dataset,
            table.c.exchange == series.exchange,
            table.c.symbol == series.symbol,
            table.c.timeframe == series.timeframe,
            table.c.source == series.source,
        )
        with self.engine.connect() as connection:
            return connection.scalar(query)

    def extend_coverage(self, series: Series, start: datetime) -> datetime:
        """Move the expected start earlier if needed. Returns the start in use."""
        table = SeriesCoverage.__table__
        statement = pg_insert(table).values(
            dataset=series.dataset,
            exchange=series.exchange,
            symbol=series.symbol,
            timeframe=series.timeframe,
            source=series.source,
            start=start,
        )
        with self.engine.begin() as connection:
            return connection.scalar(
                statement.on_conflict_do_update(
                    index_elements=list(table.primary_key.columns),
                    set_={
                        "start": func.least(table.c.start, statement.excluded.start),
                        "updated_at": func.now(),
                    },
                ).returning(table.c.start)
            )

    def covered_series(self, exchange: str) -> list[tuple[Series, datetime]]:
        table = SeriesCoverage.__table__
        query = (
            select(table)
            .where(table.c.exchange == exchange)
            .order_by(table.c.dataset, table.c.symbol, table.c.timeframe, table.c.source)
        )
        with self.engine.connect() as connection:
            return [
                (
                    Series(row.dataset, row.exchange, row.symbol, row.timeframe, row.source),
                    row.start,
                )
                for row in connection.execute(query)
            ]

    def open_interest_amounts(self, series: Series) -> list[tuple[datetime, Any]]:
        table = OpenInterest.__table__
        query = (
            select(table.c.timestamp, table.c.amount)
            .where(*series.filters(), table.c.amount.is_not(None))
            .order_by(table.c.timestamp)
        )
        with self.engine.connect() as connection:
            return [(row.timestamp, row.amount) for row in connection.execute(query)]

    def checked_symbols(self, exchange: str) -> list[str]:
        table = OpenInterestShiftCheck.__table__
        query = (
            select(table.c.symbol)
            .where(table.c.exchange == exchange)
            .distinct()
            .order_by(table.c.symbol)
        )
        with self.engine.connect() as connection:
            return list(connection.scalars(query))

    def excluded_days(self, exchange: str) -> dict[date, str]:
        table = OpenInterestExcludedDay.__table__
        query = select(table.c.day, table.c.reason).where(table.c.exchange == exchange)
        with self.engine.connect() as connection:
            return {row.day: row.reason for row in connection.execute(query)}

    def exclude_days(self, exchange: str, source: str, days: Mapping[date, str]) -> int:
        """Permanently exclude days for every coin, in one transaction.

        Also removes the next 00:00 reading, which may come from an excluded
        day's 23:55 label. Returns how many verified readings were removed.
        """
        table = OpenInterest.__table__
        results = OpenInterestShiftCheck.__table__
        removed = 0
        with self.engine.begin() as connection:
            for day, reason in days.items():
                connection.execute(
                    pg_insert(OpenInterestExcludedDay)
                    .values(exchange=exchange, day=day, reason=reason)
                    .on_conflict_do_nothing()
                )
                connection.execute(
                    update(results)
                    .where(results.c.exchange == exchange, results.c.day == day)
                    .values(result="unclear", reason=f"excluded: {reason}")
                )
                start = datetime(day.year, day.month, day.day, tzinfo=UTC)
                removed += connection.execute(
                    delete(table).where(
                        table.c.exchange == exchange,
                        table.c.source == source,
                        table.c.timestamp.between(start, start + timedelta(days=1)),
                    )
                ).rowcount
        return removed

    def shift_results(self, exchange: str, symbol: str) -> dict[date, str]:
        table = OpenInterestShiftCheck.__table__
        query = select(table.c.day, table.c.result).where(
            table.c.exchange == exchange, table.c.symbol == symbol
        )
        with self.engine.connect() as connection:
            return {row.day: row.result for row in connection.execute(query)}

    def save_verified_open_interest(
        self,
        exchange: str,
        symbol: str,
        source: str,
        checks: Sequence[Row],
        rows: Sequence[Row],
        conflicts: Sequence[datetime],
        *,
        replace: bool,
    ) -> int:
        """Save a coin's results and corrected readings in one transaction.

        Afterwards, every corrected reading is on a day with a clear result.
        Returns how many readings are new.
        """
        table = OpenInterest.__table__
        results = OpenInterestShiftCheck.__table__
        mine = and_(
            table.c.exchange == exchange, table.c.symbol == symbol, table.c.source == source
        )
        count = select(func.count()).select_from(table).where(mine)
        with self.engine.begin() as connection:
            if replace:
                connection.execute(delete(table).where(mine))
                connection.execute(
                    delete(results).where(
                        results.c.exchange == exchange, results.c.symbol == symbol
                    )
                )
            before = connection.scalar(count)
            for check in checks:
                values = {k: v for k, v in check.items() if k != "day"}
                values["checked_at"] = func.now()
                connection.execute(
                    pg_insert(results)
                    .values(exchange=exchange, symbol=symbol, day=check["day"], **values)
                    .on_conflict_do_update(
                        index_elements=list(results.primary_key.columns), set_=values
                    )
                )
            for offset in range(0, len(rows), BATCH_SIZE):
                statement = pg_insert(table).values(list(rows[offset : offset + BATCH_SIZE]))
                connection.execute(
                    statement.on_conflict_do_update(
                        index_elements=list(table.primary_key.columns),
                        set_={
                            "amount": statement.excluded.amount,
                            "value": statement.excluded.value,
                            "updated_at": func.now(),
                        },
                        where=table.c.amount.is_distinct_from(statement.excluded.amount)
                        | table.c.value.is_distinct_from(statement.excluded.value),
                    )
                )
            if conflicts:
                connection.execute(delete(table).where(mine, table.c.timestamp.in_(conflicts)))
            clear_day = (
                select(results.c.day)
                .where(
                    results.c.exchange == exchange,
                    results.c.symbol == symbol,
                    results.c.result != "unclear",
                    results.c.day == cast(func.timezone("UTC", table.c.timestamp), Date),
                )
                .correlate(table)
                .exists()
            )
            connection.execute(delete(table).where(mine, ~clear_day))
            return connection.scalar(count) - before

    # --- instruments and watchlist ---------------------------------------

    def save_instruments(self, rows: Sequence[Row]) -> None:
        table = Instrument.__table__
        keys = {"exchange", "symbol"}
        with self.engine.begin() as connection:
            for offset in range(0, len(rows), BATCH_SIZE):
                statement = pg_insert(table).values(list(rows[offset : offset + BATCH_SIZE]))
                connection.execute(
                    statement.on_conflict_do_update(
                        index_elements=sorted(keys),
                        set_={name: statement.excluded[name] for name in rows[0] if name not in keys}
                        | {"updated_at": func.now()},
                    )
                )

    def deactivate_missing(self, exchange: str, listed: Sequence[str]) -> None:
        table = Instrument.__table__
        with self.engine.begin() as connection:
            connection.execute(
                update(table)
                .where(
                    table.c.exchange == exchange,
                    table.c.active,
                    table.c.symbol.not_in(listed),
                )
                .values(active=False, updated_at=func.now())
            )

    def active_symbols(self, exchange: str) -> set[str]:
        table = Instrument.__table__
        query = select(table.c.symbol).where(table.c.exchange == exchange, table.c.active)
        with self.engine.connect() as connection:
            return set(connection.scalars(query))

    def listed_at(self, exchange: str, symbol: str) -> datetime | None:
        table = Instrument.__table__
        query = select(table.c.listed_at).where(
            table.c.exchange == exchange, table.c.symbol == symbol
        )
        with self.engine.connect() as connection:
            return connection.scalar(query)

    def save_snapshot(
        self, exchange: str, as_of: datetime, details: Row, members: Sequence[Row]
    ) -> int:
        with self.engine.begin() as connection:
            snapshot_id = connection.scalar(
                insert(UniverseSnapshot)
                .values(exchange=exchange, as_of=as_of, details=details)
                .returning(UniverseSnapshot.id)
            )
            connection.execute(
                insert(UniverseMember), [{"snapshot_id": snapshot_id, **row} for row in members]
            )
        return snapshot_id

    def latest_snapshot(self, exchange: str) -> tuple[datetime, list[str]] | None:
        """Time and symbols of the latest watchlist: the only ones eligible for signals."""
        with self.engine.connect() as connection:
            snapshot = connection.execute(
                select(UniverseSnapshot.id, UniverseSnapshot.as_of)
                .where(UniverseSnapshot.exchange == exchange)
                .order_by(UniverseSnapshot.as_of.desc(), UniverseSnapshot.id.desc())
                .limit(1)
            ).first()
            if snapshot is None:
                return None
            members = connection.scalars(
                select(UniverseMember.symbol)
                .where(UniverseMember.snapshot_id == snapshot.id)
                .order_by(UniverseMember.rank.nulls_last(), UniverseMember.symbol)
            )
            return snapshot.as_of, list(members)

    def all_members(self, exchange: str) -> list[str]:
        """Every symbol ever selected. Collection continues after one drops out."""
        query = (
            select(UniverseMember.symbol)
            .join(UniverseSnapshot)
            .where(UniverseSnapshot.exchange == exchange)
            .distinct()
            .order_by(UniverseMember.symbol)
        )
        with self.engine.connect() as connection:
            return list(connection.scalars(query))

    # --- runs ------------------------------------------------------------

    def start_run(self, command: str, exchange: str) -> uuid.UUID:
        run_id = uuid.uuid4()
        with self.engine.begin() as connection:
            connection.execute(
                insert(CollectionRun).values(
                    id=run_id, command=command, exchange=exchange, status="running", stats={}
                )
            )
        return run_id

    def close_abandoned_runs(self) -> int:
        """Mark runs cut off by a crash as failed. Call only while holding the lock."""
        with self.engine.begin() as connection:
            result = connection.execute(
                update(CollectionRun)
                .where(CollectionRun.status == "running")
                .values(
                    status="failed",
                    finished_at=func.now(),
                    stats={"errors": {"run": "stopped before it finished"}},
                )
            )
        return result.rowcount

    def recent_runs(self, exchange: str, limit: int) -> list[Any]:
        query = (
            select(CollectionRun.__table__)
            .where(CollectionRun.exchange == exchange)
            .order_by(CollectionRun.started_at.desc())
            .limit(limit)
        )
        with self.engine.connect() as connection:
            return list(connection.execute(query))

    def finish_run(self, run_id: uuid.UUID, status: str, stats: Row) -> None:
        with self.engine.begin() as connection:
            connection.execute(
                update(CollectionRun)
                .where(CollectionRun.id == run_id)
                .values(status=status, stats=stats, finished_at=func.now())
            )

    # --- gaps ------------------------------------------------------------

    def reconcile_gaps(
        self,
        series: Series,
        found: Sequence[MissingRange],
        *,
        status: str = "open",
        attempted_run: uuid.UUID | None = None,
        attempts_before_unavailable: int | None = None,
    ) -> None:
        """Make the recorded gaps match what is missing now.

        Pass attempted_run only when the exchange answered without an error but
        the data was still missing. Each run counts once. A gap whose range
        changes is a new gap, so its attempts start again.
        """
        table = DataGap.__table__
        key = and_(
            table.c.dataset == series.dataset,
            table.c.exchange == series.exchange,
            table.c.symbol == series.symbol,
            table.c.timeframe == series.timeframe,
            table.c.source == series.source,
        )
        now = datetime.now(UTC)
        with self.engine.begin() as connection:
            old = {row.start: row for row in connection.execute(select(table).where(key))}
            current = {gap.start for gap in found}
            for start, row in old.items():
                if start not in current and row.status != "repaired":
                    connection.execute(
                        update(table)
                        .where(key, table.c.start == start)
                        .values(status="repaired", updated_at=now)
                    )
            for gap in found:
                row = old.get(gap.start)
                same = row is not None and row.end == gap.end and row.status != "repaired"
                attempts = row.attempts if same else 0
                last_run = row.last_attempt_run if same else None
                new_status = row.status if same else status
                if attempted_run is not None and attempted_run != last_run:
                    attempts, last_run = attempts + 1, attempted_run
                    if attempts_before_unavailable and attempts >= attempts_before_unavailable:
                        new_status = "unavailable"
                values = {
                    "end": gap.end,
                    "missing": gap.missing,
                    "status": new_status,
                    "attempts": attempts,
                    "last_attempt_run": last_run,
                    "updated_at": now,
                }
                statement = pg_insert(table).values(
                    dataset=series.dataset,
                    exchange=series.exchange,
                    symbol=series.symbol,
                    timeframe=series.timeframe,
                    source=series.source,
                    start=gap.start,
                    **values,
                )
                connection.execute(
                    statement.on_conflict_do_update(
                        index_elements=list(table.primary_key.columns), set_=values
                    )
                )

    def gaps(
        self, exchange: str, *, statuses: Sequence[str] = ("open", "unavailable", "review")
    ) -> list[Any]:
        table = DataGap.__table__
        query = (
            select(table)
            .where(table.c.exchange == exchange, table.c.status.in_(statuses))
            .order_by(table.c.dataset, table.c.symbol, table.c.timeframe, table.c.start)
        )
        with self.engine.connect() as connection:
            return list(connection.execute(query))

    def unavailable_ranges(self, series: Series) -> list[MissingRange]:
        table = DataGap.__table__
        query = select(table.c.start, table.c.end, table.c.missing).where(
            table.c.dataset == series.dataset,
            table.c.exchange == series.exchange,
            table.c.symbol == series.symbol,
            table.c.timeframe == series.timeframe,
            table.c.source == series.source,
            table.c.status == "unavailable",
        )
        with self.engine.connect() as connection:
            return [MissingRange(*row) for row in connection.execute(query)]
