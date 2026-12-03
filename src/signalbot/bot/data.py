"""Reads the collector's data for freshness and price checks.

The bot's login can see when open interest was read, but not its values.
"""

from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy import Engine, func, select

from signalbot.bot.summary import FreshnessSummary
from signalbot.collector.freshness import check_symbol, watchlist_is_fresh
from signalbot.config import AppConfig
from signalbot.db.models import Candle, CollectionRun, UniverseMember, UniverseSnapshot
from signalbot.db.repository import Series
from signalbot.exchange.client import CandleData
from signalbot.timeutils import TIMEFRAMES


def load_ranked(
    engine: Engine, exchange: str
) -> tuple[datetime, list[tuple[str, int | None]]] | None:
    """The latest watchlist, with each coin's rank. None if there isn't one.

    Coins added without a rank, such as TAO, SOL, LINK and SUI, have None.
    """
    latest = (
        select(UniverseSnapshot.id, UniverseSnapshot.as_of)
        .where(UniverseSnapshot.exchange == exchange)
        .order_by(UniverseSnapshot.as_of.desc(), UniverseSnapshot.id.desc())
        .limit(1)
    )
    with engine.connect() as connection:
        snapshot = connection.execute(latest).first()
        if snapshot is None:
            return None
        rows = connection.execute(
            select(UniverseMember.symbol, UniverseMember.rank)
            .where(UniverseMember.snapshot_id == snapshot.id)
            .order_by(UniverseMember.rank.nulls_last(), UniverseMember.symbol)
        )
        return snapshot.as_of, [(row.symbol, row.rank) for row in rows]


@dataclass(frozen=True)
class CollectorRun:
    started_at: datetime
    status: str


class _Newest:
    """Finds only the newest time. `Repository.bounds` also counts every row."""

    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def bounds(self, series: Series) -> tuple[None, datetime | None, int]:
        query = select(func.max(series.table.c.timestamp)).where(*series.filters())
        with self._engine.connect() as connection:
            return None, connection.scalar(query), 0


class MarketData:
    def __init__(self, engine: Engine, config: AppConfig, exchange: str) -> None:
        self._engine = engine
        self._config = config
        self._exchange = exchange
        self._newest = _Newest(engine)

    def watchlist(self) -> tuple[datetime, list[str]] | None:
        saved = load_ranked(self._engine, self._exchange)
        if saved is None:
            return None
        return saved[0], [symbol for symbol, _ in saved[1]]

    def freshness(self, now: datetime) -> FreshnessSummary:
        saved = self.watchlist()
        if saved is None:
            return FreshnessSummary(now, False, {})
        as_of, symbols = saved
        counts: dict[str, tuple[int, int]] = {}
        for symbol in symbols:
            for item in check_symbol(
                self._newest, self._config, self._exchange, symbol, now  # type: ignore[arg-type]
            ):
                name = f"{item.series.dataset.replace('_', ' ')} {item.series.timeframe}".strip()
                fresh, total = counts.get(name, (0, 0))
                counts[name] = (fresh + item.fresh, total + 1)
        fresh_list = watchlist_is_fresh(as_of, self._config.freshness, now)
        return FreshnessSummary(now, fresh_list, counts)

    def has_candles_until(self, close: datetime) -> bool:
        """Whether every coin's 15m candle that closed at this time is saved."""
        saved = self.watchlist()
        if saved is None:
            return False
        opened = close - TIMEFRAMES["15m"]
        query = (
            select(func.count())
            .select_from(Candle)
            .where(
                Candle.exchange == self._exchange,
                Candle.symbol.in_(saved[1]),
                Candle.timeframe == "15m",
                Candle.timestamp == opened,
            )
        )
        with self._engine.connect() as connection:
            return connection.scalar(query) == len(saved[1])

    def closed_15m(
        self, symbol: str, start: datetime, end: datetime
    ) -> dict[datetime, CandleData]:
        """Closed 15m candles that open from start to end, inclusive."""
        query = select(
            Candle.timestamp, Candle.open, Candle.high, Candle.low, Candle.close, Candle.volume
        ).where(
            Candle.exchange == self._exchange,
            Candle.symbol == symbol,
            Candle.timeframe == "15m",
            Candle.timestamp.between(start, end),
        )
        with self._engine.connect() as connection:
            return {row.timestamp: CandleData(*row) for row in connection.execute(query)}

    def last_run(self) -> CollectorRun | None:
        query = (
            select(CollectionRun.started_at, CollectionRun.status)
            .where(CollectionRun.exchange == self._exchange)
            .order_by(CollectionRun.started_at.desc())
            .limit(1)
        )
        with self._engine.connect() as connection:
            row = connection.execute(query).first()
        return CollectorRun(row.started_at, row.status) if row else None


def collector_is_running(run: CollectorRun | None, now: datetime) -> bool:
    """The collector starts a run at least every 15 minutes."""
    return run is not None and now - run.started_at <= timedelta(minutes=20)
