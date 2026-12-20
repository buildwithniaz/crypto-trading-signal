"""A made-up exchange. Every price is 100 unless a test changes it."""

from collections.abc import Mapping
from datetime import datetime
from decimal import Decimal
from typing import Any

from bot_helpers import MINUTE

from signalbot.exchange.client import CandleData, FundingData, Quote

Number = Decimal | float | int | str


def candle(
    time: datetime,
    open: Number = 100,  # noqa: A002
    high: Number | None = None,
    low: Number | None = None,
    close: Number | None = None,
    volume: Number = 1,
) -> CandleData:
    first = Decimal(str(open))
    last = first if close is None else Decimal(str(close))
    return CandleData(
        timestamp=time,
        open=first,
        high=max(first, last) if high is None else Decimal(str(high)),
        low=min(first, last) if low is None else Decimal(str(low)),
        close=last,
        volume=Decimal(str(volume)),
    )


class FakeExchange:
    id = "binanceusdm"
    source = "binanceusdm:rest"

    def __init__(self, now: datetime) -> None:
        self.now = now
        self.changed: dict[datetime, CandleData] = {}
        self.missing: set[datetime] = set()
        self.saved: dict[datetime, CandleData] = {}  # the collector's 15m candles
        self.quoted: Quote | Exception | None = None  # None matches the latest candle
        self.settled: list[FundingData] = []
        self.requested: list[int] = []

    def at(self, time: datetime) -> CandleData:
        return self.changed.get(time) or candle(time)

    def set(self, time: datetime, **values: Any) -> None:
        self.changed[time] = candle(time, **values)

    async def server_time(self) -> datetime:
        return self.now

    async def candles(
        self, symbol: str, timeframe: str, start: datetime, end: datetime
    ) -> list[CandleData]:
        assert timeframe == "1m"
        times = [start + i * MINUTE for i in range((end - start) // MINUTE + 1)]
        self.requested.append(len(times))
        return [self.at(time) for time in times if time not in self.missing]

    async def quote(self, symbol: str) -> Quote:
        if isinstance(self.quoted, Exception):
            raise self.quoted
        if self.quoted is not None:
            return self.quoted
        newest = self.now.replace(second=0, microsecond=0) - MINUTE
        price = self.at(newest).close
        return Quote(self.now, price, price)

    async def funding(
        self, symbol: str, start: datetime, end: datetime
    ) -> list[FundingData]:
        return [item for item in self.settled if start <= item.timestamp <= end]

    def collected(
        self, symbol: str, start: datetime, end: datetime
    ) -> Mapping[datetime, CandleData]:
        return {time: item for time, item in self.saved.items() if start <= time <= end}


def quarter(exchange: FakeExchange, start: datetime) -> CandleData:
    """The 15m candle that the collector should have saved."""
    parts = [exchange.at(start + i * MINUTE) for i in range(15)]
    return candle(
        start,
        parts[0].open,
        max(part.high for part in parts),
        min(part.low for part in parts),
        parts[-1].close,
    )
