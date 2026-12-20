"""Verified prices for tracking signals. If a check fails, there's no price.

These are closed 1m candles for the exact contract, timed by the exchange's
clock. None may be missing. They're never stored.

- Recent candles must also agree with a separate live quote.
- Older candles, such as after the bot was off, can't be compared with a live
  quote. They must match the collector's closed 15m candles exactly.
"""

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Protocol

from signalbot.config import TelegramConfig
from signalbot.exchange.capabilities import CAPABILITIES
from signalbot.exchange.client import CandleData, InvalidData, Quote
from signalbot.timeutils import TIMEFRAMES, floor_time, last_closed_open

MINUTE = TIMEFRAMES["1m"]
QUARTER = TIMEFRAMES["15m"]
# Wait this long after a candle closes, in case the exchange is still updating it.
CLOSE_DELAY = timedelta(seconds=5)
QUOTE_MAX_AGE = timedelta(seconds=30)


class Unverified(Exception):
    """There's no price that passes every check yet."""


class Exchange(Protocol):
    id: str
    source: str

    async def server_time(self) -> datetime: ...

    async def candles(
        self, symbol: str, timeframe: str, start: datetime, end: datetime
    ) -> list[CandleData]: ...

    async def quote(self, symbol: str) -> Quote: ...


# The collector's closed 15m candles that open from start to end, inclusive.
ClosedCandles = Callable[[str, datetime, datetime], Mapping[datetime, CandleData]]


@dataclass(frozen=True)
class Minutes:
    candles: list[CandleData]  # none missing, and the first one opens at `start`
    known_at: datetime
    source: str


class PriceFeed:
    def __init__(
        self, exchange: Exchange, config: TelegramConfig, collected: ClosedCandles
    ) -> None:
        self._exchange = exchange
        self._max_age = timedelta(seconds=config.price_max_age_seconds)
        self._max_difference = config.price_max_difference
        self._collected = collected
        page = CAPABILITIES[exchange.id].candle_page
        self._page = page * MINUTE // QUARTER * QUARTER  # whole 15m periods

    async def minutes(self, symbol: str, start: datetime) -> Minutes:
        """Verified candles from `start`. Empty if its candle hasn't closed yet.

        After a long gap, this returns one page at a time.
        """
        now = await self._exchange.server_time()
        source = f"{self._exchange.source} 1m"
        last = last_closed_open(now, "1m", CLOSE_DELAY)
        if last < start:
            return Minutes([], now, source)

        # Include the whole first 15m period, to compare it with the collector's.
        begin = floor_time(start, QUARTER)
        last = min(last, begin + self._page - MINUTE)
        candles = await self._exchange.candles(symbol, "1m", begin, last)
        expected = [begin + i * MINUTE for i in range((last - begin) // MINUTE + 1)]
        if [candle.timestamp for candle in candles] != expected:
            raise Unverified("a 1m candle is missing")

        oldest_recent = now - self._max_age - MINUTE
        verified_until = start
        if start < oldest_recent:
            verified_until = self._match_collected(symbol, candles)
        # Anything after that must be recent, with no unchecked candles between.
        if verified_until >= oldest_recent and last >= verified_until:
            try:
                await self._check_quote(symbol, candles[-1], now)
                verified_until = last + MINUTE
            except Unverified:
                if verified_until <= start:
                    raise
        if verified_until <= start:
            raise Unverified("waiting for the collector's 15m candle")
        found = [c for c in candles if start <= c.timestamp < verified_until]
        return Minutes(found, now, source)

    def _match_collected(self, symbol: str, candles: list[CandleData]) -> datetime:
        """The end of the last 15m period in a row that matches the collector's."""
        first, last = candles[0].timestamp, candles[-1].timestamp
        collected = self._collected(symbol, first, last)
        count = QUARTER // MINUTE
        until = first
        for position in range(0, len(candles) - count + 1, count):
            parts = candles[position : position + count]
            saved = collected.get(parts[0].timestamp)
            if saved is None:
                break
            combined = (
                parts[0].open,
                max(part.high for part in parts),
                min(part.low for part in parts),
                parts[-1].close,
            )
            if combined != (saved.open, saved.high, saved.low, saved.close):
                raise Unverified("the 1m candles don't match the collector's 15m candle")
            until = parts[0].timestamp + QUARTER
        return until

    async def _check_quote(self, symbol: str, newest: CandleData, now: datetime) -> None:
        if now - (newest.timestamp + MINUTE) > self._max_age:
            raise Unverified("the newest candle is too old")
        try:
            quote = await self._exchange.quote(symbol)
        except InvalidData as error:
            raise Unverified(f"bad quote: {error}") from error
        if abs(quote.timestamp - now) > QUOTE_MAX_AGE:
            raise Unverified("the quote is too old")
        middle = (quote.bid + quote.ask) / 2
        if abs(float(middle / newest.close) - 1) > self._max_difference:
            raise Unverified("the candle and the quote are too far apart")
