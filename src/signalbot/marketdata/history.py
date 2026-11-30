"""Read past watchlists, and their coins' 15m candles and funding, for backtests.

Everything is keyed by archive symbol, such as BTCUSDT. The database holds
nothing from the holdout here, and every reader also needs a development scope.
"""

from collections.abc import Sequence
from datetime import date

import pandas as pd
from sqlalchemy import Engine, text

from signalbot.marketdata.candles import COLUMNS
from signalbot.marketdata.funding import FundingHistory
from signalbot.marketdata.scope import DataScope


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
    engine: Engine, market_ids: Sequence[str], scope: DataScope
) -> dict[str, pd.DataFrame]:
    """15m candles that closed at or before the scope's end, by OPEN time (UTC)."""
    _development_only(scope)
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
            result[market_id] = frame.set_index("timestamp").astype(float)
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
