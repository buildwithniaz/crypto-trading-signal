"""Read past watchlists, and their coins' 15m candles and funding, for backtests.

Everything is keyed by archive symbol, such as BTCUSDT. The database holds
nothing from the holdout here, and every reader also needs a development scope.
"""

import csv
from collections import defaultdict
from collections.abc import Mapping, Sequence
from datetime import date
from pathlib import Path

import pandas as pd
from sqlalchemy import Engine, text

from signalbot.config import PROJECT_ROOT
from signalbot.marketdata.candles import COLUMNS
from signalbot.marketdata.funding import FundingHistory
from signalbot.marketdata.scope import DataScope


EXCLUDED_CANDLES = PROJECT_ROOT / "config" / "excluded_candles.csv"
EVERY_COIN = "*"

# Open times for each archive symbol. EVERY_COIN applies to all of them.
Excluded = Mapping[str, frozenset[pd.Timestamp]]


def load_excluded_candles(path: Path = EXCLUDED_CANDLES) -> Excluded:
    """Damaged archive candles, which count as missing. They're never replaced.

    The original rows stay in the database.
    """
    found: dict[str, set[pd.Timestamp]] = defaultdict(set)
    with path.open(encoding="utf-8", newline="") as handle:
        for row in csv.DictReader(handle):
            time = pd.Timestamp(row["open_time"])
            if time.tzinfo is None or time != time.floor("15min") or not row["reason"]:
                raise ValueError(f"bad excluded candle: {row}")
            found[row["market_id"]].add(time.tz_convert("UTC"))
    return {market_id: frozenset(times) for market_id, times in found.items()}


def _development_only(scope: DataScope) -> None:
    if scope.purpose != "development":
        raise ValueError("past data is only for development backtests")


def load_past_watchlists(engine: Engine, scope: DataScope) -> dict[date, tuple[str, ...]]:
    """Each month's coins, in rank order. A list applies from the first day of its month."""
    _development_only(scope)
    query = text(
        "SELECT month, market_id FROM research.past_watchlists "
        "WHERE month < :end ORDER BY month, rank"
    )
    found: dict[date, list[str]] = {}
    with engine.connect() as connection:
        for month, market_id in connection.execute(query, {"end": scope.end.date()}):
            found.setdefault(month, []).append(market_id)
    return {month: tuple(coins) for month, coins in found.items()}


def load_history_candles(
    engine: Engine,
    market_ids: Sequence[str],
    scope: DataScope,
    excluded: Excluded | None = None,
) -> dict[str, pd.DataFrame]:
    """15m candles that closed at or before the scope's end, by OPEN time (UTC).

    Damaged candles are always left out. Tests can pass their own list.
    """
    _development_only(scope)
    if excluded is None:
        excluded = load_excluded_candles()
    query = text(
        """
        SELECT "timestamp", open::float8 AS open, high::float8 AS high,
               low::float8 AS low, close::float8 AS close, volume::float8 AS volume
        FROM research.candles_15m
        WHERE market_id = :market_id AND "timestamp" + interval '15 minutes' <= :end
        ORDER BY "timestamp"
        """
    )
    result = {}
    with engine.connect() as connection:
        for market_id in market_ids:
            rows = connection.execute(query, {"market_id": market_id, "end": scope.end}).all()
            frame = pd.DataFrame(rows, columns=["timestamp", *COLUMNS])
            frame["timestamp"] = pd.to_datetime(frame["timestamp"], utc=True)
            frame = frame.set_index("timestamp").astype(float)
            times = excluded.get(EVERY_COIN, frozenset()) | excluded.get(
                market_id, frozenset()
            )
            result[market_id] = frame[~frame.index.isin(list(times))]
    return result


def load_history_funding(
    engine: Engine, market_ids: Sequence[str], scope: DataScope
) -> dict[str, FundingHistory]:
    """Settlements at or before the scope's end, with recorded gaps. Gaps aren't filled."""
    _development_only(scope)
    rates_query = text(
        """
        SELECT "timestamp", rate::float8 AS rate FROM research.funding_rates
        WHERE market_id = :market_id AND "timestamp" <= :end ORDER BY "timestamp"
        """
    )
    gaps_query = text(
        """
        SELECT start, "end" FROM research.funding_gaps
        WHERE market_id = :market_id AND start <= :end ORDER BY start
        """
    )
    result = {}
    with engine.connect() as connection:
        for market_id in market_ids:
            values = {"market_id": market_id, "end": scope.end}
            rows = connection.execute(rates_query, values).all()
            gaps = connection.execute(gaps_query, values).all()
            frame = pd.DataFrame(rows, columns=["timestamp", "rate"])
            frame["timestamp"] = pd.to_datetime(frame["timestamp"], utc=True)
            result[market_id] = FundingHistory(
                frame.set_index("timestamp")["rate"].astype(float),
                tuple((pd.Timestamp(gap.start), pd.Timestamp(gap.end)) for gap in gaps),
            )
    return result


def load_symbols(engine: Engine, exchange: str) -> dict[str, str]:
    """Each archive symbol's current exchange symbol, such as BTC/USDT:USDT.

    Only used to find a coin's open interest, which covers current coins only.
    """
    query = text("SELECT market_id, symbol FROM public.instruments WHERE exchange = :exchange")
    with engine.connect() as connection:
        rows = connection.execute(query, {"exchange": exchange}).all()
    return {row.market_id: row.symbol for row in rows}
