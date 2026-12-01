"""Public market data only. Has no credentials and no trading or account methods."""

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal, InvalidOperation
from typing import Any

import ccxt.async_support as ccxt_async

from signalbot.config import RetryConfig
from signalbot.exchange.capabilities import CAPABILITIES, Capabilities
from signalbot.exchange.retry import Retrier, raise_for_limit
from signalbot.timeutils import MILLISECOND, TIMEFRAMES, from_ms, to_ms

REQUEST_TIMEOUT_MS = 20_000


class InvalidData(ValueError):
    """The exchange returned a value that cannot be right. It is never saved."""


@dataclass(frozen=True)
class Market:
    symbol: str
    market_id: str
    base: str
    quote: str
    settle: str
    contract_type: str | None
    underlying_type: str | None
    contract_size: Decimal | None
    listed_at: datetime | None
    active: bool
    is_crypto: bool


@dataclass(frozen=True)
class CandleData:
    timestamp: datetime
    open: Decimal
    high: Decimal
    low: Decimal
    close: Decimal
    volume: Decimal


@dataclass(frozen=True)
class MarkPrice:
    open: Decimal
    high: Decimal
    low: Decimal


@dataclass(frozen=True)
class Quote:
    timestamp: datetime
    bid: Decimal
    ask: Decimal


@dataclass(frozen=True)
class FundingData:
    timestamp: datetime
    rate: Decimal


@dataclass(frozen=True)
class OpenInterestData:
    timestamp: datetime
    amount: Decimal | None  # base asset
    value: Decimal | None  # quote asset


def to_decimal(value: Any) -> Decimal:
    try:
        result = Decimal(str(value))
    except InvalidOperation as error:
        raise InvalidData(f"not a number: {value!r}") from error
    if not result.is_finite():
        raise InvalidData(f"not a finite number: {value!r}")
    return result


def optional_decimal(value: Any) -> Decimal | None:
    return None if value is None else to_decimal(value)


def parse_candle(row: list[Any]) -> CandleData:
    candle = CandleData(from_ms(int(row[0])), *(to_decimal(value) for value in row[1:6]))
    if not (
        0 < candle.low <= min(candle.open, candle.close)
        and max(candle.open, candle.close) <= candle.high
        and candle.volume >= 0
    ):
        raise InvalidData(f"inconsistent candle: {row}")
    return candle


def make_api(exchange_id: str) -> Any:
    """A ccxt client without credentials that reports the real HTTP status."""
    base = getattr(ccxt_async, exchange_id)

    class PublicApi(base):  # type: ignore[misc, valid-type]
        def handle_errors(self, code, reason, url, method, headers, body, *rest):  # noqa: ANN001
            # Before ccxt, which reports Binance's 429 and 418 as the same error.
            raise_for_limit(exchange_id, code, headers)
            return super().handle_errors(code, reason, url, method, headers, body, *rest)

    # ccxt uses the class name for some lookups, so keep the original.
    PublicApi.__name__ = base.__name__
    api = PublicApi(
        {
            "enableRateLimit": True,
            "timeout": REQUEST_TIMEOUT_MS,
            "options": {
                # Retrier handles retries. ccxt's own would multiply them.
                "maxRetriesOnFailure": 0,
                "fetchCurrencies": False,
                **CAPABILITIES[exchange_id].options,
            },
        }
    )
    api.number = str  # exact values, not floats
    return api


class PublicExchange:
    def __init__(
        self, exchange_id: str, retry: RetryConfig, *, api: Any = None, retrier: Retrier | None = None
    ) -> None:
        self.id = exchange_id
        self.capabilities: Capabilities = CAPABILITIES[exchange_id]
        self.source = f"{exchange_id}:rest"
        self.retrier = retrier or Retrier(exchange_id, retry)
        self._api = api if api is not None else make_api(exchange_id)

    async def __aenter__(self) -> "PublicExchange":
        return self

    async def __aexit__(self, *_: object) -> None:
        await self._api.close()

    async def server_time(self) -> datetime:
        return from_ms(int(await self.retrier.run("server time", self._api.fetch_time)))

    async def markets(self) -> list[Market]:
        """All USDT-settled linear perpetuals, including non-crypto ones."""
        loaded = await self.retrier.run("markets", lambda: self._api.load_markets(True))
        return [
            self._market(market)
            for market in loaded.values()
            if market["swap"] and market["linear"] and market["settle"] == "USDT"
        ]

    def _market(self, market: dict[str, Any]) -> Market:
        info = market["info"]
        return Market(
            symbol=market["symbol"],
            market_id=market["id"],
            base=market["base"],
            quote=market["quote"],
            settle=market["settle"],
            contract_type=info.get("contractType") or info.get("instType"),
            underlying_type=next(
                (
                    info[key]
                    for key in ("underlyingType", "symbolType", "instCategory")
                    if info.get(key) is not None
                ),
                None,
            ),
            contract_size=optional_decimal(market["contractSize"]),
            listed_at=from_ms(int(market["created"])) if market["created"] else None,
            active=bool(market["active"]),
            is_crypto=self.capabilities.is_crypto(info),
        )

    async def candles(
        self, symbol: str, timeframe: str, start: datetime, end: datetime
    ) -> list[CandleData]:
        """Candles that open from start to end, inclusive. At most one page."""
        limit = self._page_size(start, end, TIMEFRAMES[timeframe], self.capabilities.candle_page)
        rows = await self.retrier.run(
            f"candles {symbol} {timeframe} {start:%Y-%m-%dT%H:%M}",
            lambda: self._api.fetch_ohlcv(
                # +1 ms: OKX leaves out a candle that opens exactly at the end time.
                symbol, timeframe, to_ms(start), limit, {"until": to_ms(end + MILLISECOND)}
            ),
        )
        candles = {
            candle.timestamp: candle
            for candle in (parse_candle(row) for row in rows if start <= from_ms(int(row[0])) <= end)
        }
        return [candles[timestamp] for timestamp in sorted(candles)]

    async def funding(self, symbol: str, start: datetime, end: datetime) -> list[FundingData]:
        """Settled funding from start to end, inclusive.

        Settlement intervals vary, so a full page may be cut off. Split it and retry.
        """
        limit = self.capabilities.funding_page

        async def fetch(first: datetime, last: datetime) -> list[dict[str, Any]]:
            rows = await self.retrier.run(
                f"funding {symbol} {first:%Y-%m-%dT%H:%M}",
                lambda: self._api.fetch_funding_rate_history(
                    symbol, to_ms(first), limit, {"until": to_ms(last)}
                ),
            )
            if len(rows) < limit or last - first < timedelta(hours=2):
                return rows
            middle = first + (last - first) / 2
            return await fetch(first, middle) + await fetch(middle + MILLISECOND, last)

        rates: dict[datetime, FundingData] = {}
        window = timedelta(hours=limit - 1)  # enough for hourly funding
        while start <= end:
            last = min(end, start + window)
            for row in await fetch(start, last):
                timestamp = from_ms(int(row["timestamp"]))
                if start <= timestamp <= last:
                    rates[timestamp] = FundingData(timestamp, to_decimal(row["fundingRate"]))
            start = last + MILLISECOND
        return [rates[timestamp] for timestamp in sorted(rates)]

    async def open_interest(
        self, symbol: str, timeframe: str, start: datetime, end: datetime
    ) -> list[OpenInterestData]:
        """Open interest readings from start to end, inclusive. At most one page."""
        step = TIMEFRAMES[timeframe]
        limit = self._page_size(start, end, step, self.capabilities.oi_page)
        rows = await self.retrier.run(
            f"open interest {symbol} {timeframe} {start:%Y-%m-%dT%H:%M}",
            lambda: self._api.fetch_open_interest_history(
                symbol, timeframe, to_ms(start), limit, {"until": to_ms(end + MILLISECOND)}
            ),
        )
        readings: dict[datetime, OpenInterestData] = {}
        for row in rows:
            timestamp = from_ms(int(row["timestamp"]))
            if start <= timestamp <= end:
                amount = optional_decimal(row[self.capabilities.oi_amount_field])
                value = optional_decimal(row["openInterestValue"])
                if amount is None and value is None:
                    raise InvalidData(f"open interest without a value: {row}")
                readings[timestamp] = OpenInterestData(timestamp, amount, value)
        return [readings[timestamp] for timestamp in sorted(readings)]

    async def mark_prices_5m(
        self, symbol: str, start: datetime, end: datetime
    ) -> dict[datetime, MarkPrice]:
        """5m mark prices from start to end, inclusive.

        Used in memory to check archive times and values. Never stored.
        """
        limit = self._page_size(start, end, TIMEFRAMES["5m"], self.capabilities.candle_page)
        rows = await self.retrier.run(
            f"mark prices {symbol} {start:%Y-%m-%dT%H:%M}",
            lambda: self._api.fetch_ohlcv(
                symbol, "5m", to_ms(start), limit, {"until": to_ms(end), "price": "mark"}
            ),
        )
        prices = {
            from_ms(int(row[0])): MarkPrice(*(to_decimal(value) for value in row[1:4]))
            for row in rows
        }
        return {time: price for time, price in prices.items() if start <= time <= end}

    async def quote(self, symbol: str) -> Quote:
        """The best bid and ask now, for this exact contract. Never stored."""
        if self.id != "binanceusdm":
            raise InvalidData(f"live quotes aren't supported on {self.id}")

        async def fetch() -> tuple[dict[str, Any], dict[str, Any]]:
            await self._api.load_markets()
            market = self._api.market(symbol)
            params = {"symbol": market["id"]}
            return market, await self._api.fapiPublicGetTickerBookTicker(params)

        market, row = await self.retrier.run(f"quote {symbol}", fetch)
        if market["symbol"] != symbol or row.get("symbol") != market["id"]:
            raise InvalidData(f"a quote for another contract: {row}")
        if not (market["swap"] and market["linear"] and market["settle"] == "USDT"):
            raise InvalidData(f"{symbol} isn't a USDT perpetual")
        quote = Quote(
            from_ms(int(row["time"])),
            to_decimal(row["bidPrice"]),
            to_decimal(row["askPrice"]),
        )
        if not 0 < quote.bid <= quote.ask:
            raise InvalidData(f"inconsistent quote: {row}")
        return quote

    async def daily_quote_volumes(
        self, market: Market, start: datetime, end: datetime
    ) -> dict[datetime, Decimal]:
        """Actual USDT volume per UTC day from start to end, inclusive.

        ccxt's standard candles only include base volume, so this reads the raw
        candle data, which also has the exchange's own USDT figure.
        """
        first, last = to_ms(start), to_ms(end)
        limit = self._page_size(start, end, TIMEFRAMES["1d"], 100)
        call: Callable[[], Awaitable[Any]]
        if self.id == "binanceusdm":
            index = 7
            call = lambda: self._api.fapiPublicGetKlines(  # noqa: E731
                {"symbol": market.market_id, "interval": "1d", "startTime": first,
                 "endTime": last, "limit": limit}
            )
        elif self.id == "bybit":
            index = 6
            call = lambda: self._api.publicGetV5MarketKline(  # noqa: E731
                {"category": "linear", "symbol": market.market_id, "interval": "D",
                 "start": first, "end": last, "limit": limit}
            )
        else:
            index = 7
            call = lambda: self._api.publicGetMarketHistoryCandles(  # noqa: E731
                {"instId": market.market_id, "bar": "1Dutc", "before": first - 1,
                 "after": last + 1, "limit": limit}
            )
        response = await self.retrier.run(f"daily volume {market.symbol}", call)
        if self.id == "bybit":
            response = response["result"]["list"]
        elif self.id == "okx":
            response = response["data"]
        volumes = {from_ms(int(row[0])): to_decimal(row[index]) for row in response}
        return {day: volume for day, volume in volumes.items() if start <= day <= end}

    @staticmethod
    def _page_size(start: datetime, end: datetime, step: timedelta, maximum: int) -> int:
        count = (end - start) // step + 1
        if not 1 <= count <= maximum:
            raise ValueError(f"request needs {count} rows; allowed: 1 to {maximum}")
        return count
