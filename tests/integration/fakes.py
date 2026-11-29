"""A fake exchange with predictable data and configurable failures."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal
from types import SimpleNamespace

import ccxt

from signalbot.exchange.capabilities import CAPABILITIES
from signalbot.exchange.client import CandleData, FundingData, Market, OpenInterestData
from signalbot.timeutils import TIMEFRAMES, ceil_time

NOW = datetime(2026, 3, 1, 12, 5, tzinfo=UTC)
BTC = "BTC/USDT:USDT"
TAO = "TAO/USDT:USDT"


def make_market(symbol: str, listed_at: datetime) -> Market:
    base = symbol.split("/")[0]
    return Market(
        symbol, f"{base}USDT", base, "USDT", "USDT", "PERPETUAL", "COIN",
        Decimal(1), listed_at, True, True,
    )


class FakeExchange:
    def __init__(self, exchange_id: str = "binanceusdm") -> None:
        self.id = exchange_id
        self.source = f"{exchange_id}:rest"
        self.capabilities = CAPABILITIES[exchange_id]
        self.retrier = SimpleNamespace(retries=0)
        self.now = NOW
        self.listed = {
            BTC: datetime(2020, 1, 1, tzinfo=UTC),
            TAO: datetime(2026, 2, 27, 3, 7, tzinfo=UTC),
        }
        self.missing: set[datetime] = set()  # times the exchange has no data for
        self.close_prices: dict[datetime, Decimal] = {}
        self.failing_symbols: set[str] = set()
        self.fail_after: int | None = None  # fail every request after this many
        self.requests: list[tuple[str, str, str, datetime, datetime]] = []
        self.funding_times: list[datetime] = []

    def _request(self, kind: str, symbol: str, tf: str, start: datetime, end: datetime) -> None:
        if symbol in self.failing_symbols:
            raise ccxt.NetworkError("down")
        if self.fail_after is not None and len(self.requests) >= self.fail_after:
            raise ccxt.NetworkError("connection lost")
        self.requests.append((kind, symbol, tf, start, end))

    def _times(self, symbol: str, tf: str, start: datetime, end: datetime) -> list[datetime]:
        step = TIMEFRAMES[tf]
        time = max(start, ceil_time(self.listed[symbol], step))
        times = []
        while time <= end:
            if time not in self.missing:
                times.append(time)
            time += step
        return times

    async def server_time(self) -> datetime:
        return self.now

    async def markets(self) -> list[Market]:
        return [make_market(symbol, listed) for symbol, listed in self.listed.items()]

    async def candles(self, symbol, timeframe, start, end) -> list[CandleData]:
        self._request("candles", symbol, timeframe, start, end)
        one, two = Decimal(1), Decimal(1000)
        return [
            CandleData(t, one, two, one, self.close_prices.get(t, Decimal(2)), one)
            for t in self._times(symbol, timeframe, start, end)
        ]

    async def funding(self, symbol, start, end) -> list[FundingData]:
        self._request("funding", symbol, "", start, end)
        return [
            FundingData(t, Decimal("0.0001")) for t in self.funding_times if start <= t <= end
        ]

    async def open_interest(self, symbol, timeframe, start, end) -> list[OpenInterestData]:
        self._request("open_interest", symbol, timeframe, start, end)
        assert start >= self.now - timedelta(days=30), "the real API rejects older requests"
        return [
            OpenInterestData(t, Decimal(100), Decimal(5000))
            for t in self._times(symbol, timeframe, start, end)
        ]
