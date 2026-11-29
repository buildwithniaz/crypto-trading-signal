"""Read closed candles for features, the scanner and backtests."""

from collections.abc import Sequence
from datetime import datetime

import pandas as pd
from sqlalchemy import Engine, text

from signalbot.marketdata.scope import DataScope

COLUMNS = ["open", "high", "low", "close", "volume"]


def load_candles(
    engine: Engine,
    exchange: str,
    symbols: Sequence[str],
    timeframe: str,
    scope: DataScope,
    start: datetime | None = None,
) -> dict[str, pd.DataFrame]:
    """Candles that closed at or before the scope's end, indexed by OPEN time (UTC)."""
    if start is not None and start.tzinfo is None:
        raise ValueError("times must have a timezone")
    query = text(
        """
        SELECT "timestamp", open::float8 AS open, high::float8 AS high,
               low::float8 AS low, close::float8 AS close, volume::float8 AS volume
        FROM public.candles
        WHERE exchange = :exchange AND symbol = :symbol AND timeframe = :timeframe
          AND close_time <= :end
          AND (CAST(:start AS timestamptz) IS NULL OR "timestamp" >= :start)
        ORDER BY "timestamp"
        """
    )
    result: dict[str, pd.DataFrame] = {}
    with engine.connect() as connection:
        for symbol in symbols:
            rows = connection.execute(
                query,
                {
                    "exchange": exchange,
                    "symbol": symbol,
                    "timeframe": timeframe,
                    "end": scope.end,
                    "start": start,
                },
            ).all()
            frame = pd.DataFrame(rows, columns=["timestamp", *COLUMNS])
            frame["timestamp"] = pd.to_datetime(frame["timestamp"], utc=True)
            result[symbol] = frame.set_index("timestamp").astype(float)
    return result
