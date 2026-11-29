"""Read settled funding rates and the recorded gaps. Gaps are never filled."""

from collections.abc import Sequence
from dataclasses import dataclass, field

import pandas as pd
from sqlalchemy import Engine, text

from signalbot.marketdata.scope import DataScope


@dataclass(frozen=True)
class FundingHistory:
    """Rates by exact settlement time, which can be a few ms past the hour.

    Each gap is a (start, end) period in which at least one settlement is
    missing. Gaps were recorded using later data. They can only make funding
    unavailable and never change a rate.
    """

    rates: pd.Series
    gaps: tuple[tuple[pd.Timestamp, pd.Timestamp], ...] = field(default=())


def empty_funding() -> FundingHistory:
    return FundingHistory(pd.Series(dtype=float, index=pd.DatetimeIndex([], tz="UTC")))


def load_funding(
    engine: Engine, exchange: str, symbols: Sequence[str], scope: DataScope
) -> dict[str, FundingHistory]:
    """Settlements at or before the scope's end. Features add their own 1-minute lag."""
    rates_query = text(
        """
        SELECT "timestamp", rate::float8 AS rate FROM public.funding_rates
        WHERE exchange = :exchange AND symbol = :symbol AND "timestamp" <= :end
        ORDER BY "timestamp"
        """
    )
    gaps_query = text(
        """
        SELECT start, "end" FROM public.data_gaps
        WHERE dataset = 'funding' AND exchange = :exchange AND symbol = :symbol
          AND status <> 'repaired' AND start <= :end
        ORDER BY start
        """
    )
    result: dict[str, FundingHistory] = {}
    with engine.connect() as connection:
        for symbol in symbols:
            values = {"exchange": exchange, "symbol": symbol, "end": scope.end}
            rows = connection.execute(rates_query, values).all()
            gaps = connection.execute(gaps_query, values).all()
            frame = pd.DataFrame(rows, columns=["timestamp", "rate"])
            frame["timestamp"] = pd.to_datetime(frame["timestamp"], utc=True)
            result[symbol] = FundingHistory(
                frame.set_index("timestamp")["rate"].astype(float),
                tuple((pd.Timestamp(gap.start), pd.Timestamp(gap.end)) for gap in gaps),
            )
    return result
