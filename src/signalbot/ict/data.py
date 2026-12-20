"""Public Binance USDT-M futures data via ccxt. No API keys, so no trading is possible."""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta

import ccxt
import pandas as pd

log = logging.getLogger(__name__)

SOURCE = "binanceusdm (public REST via ccxt)"
TF_MINUTES = {"1m": 1, "5m": 5, "15m": 15, "1h": 60, "2h": 120, "4h": 240, "1d": 1440, "1w": 10080}
STABLES = {"XAUT", "PAXG", "USDC", "FDUSD", "TUSD", "USDP", "DAI", "BUSD", "USDE", "USD1", "RLUSD", "PYUSD"}
ALWAYS = ("BTC/USDT:USDT", "ETH/USDT:USDT")


class StaleData(RuntimeError):
    pass


def new_exchange() -> ccxt.binanceusdm:
    # No apiKey/secret: ccxt can only call public endpoints.
    return ccxt.binanceusdm({"enableRateLimit": True, "timeout": 20_000})


def closed_only(rows: list[list[float]], tf: str, now: datetime) -> pd.DataFrame:
    """Drop the candle that is still forming, so features never see an open bar."""
    df = pd.DataFrame(rows, columns=["ms", "open", "high", "low", "close", "volume"])
    df["ts"] = pd.to_datetime(df["ms"], unit="ms", utc=True)
    end = df["ts"] + pd.Timedelta(minutes=TF_MINUTES[tf])
    df = df[end <= pd.Timestamp(now)].drop(columns="ms").reset_index(drop=True)
    return df.astype({c: float for c in ("open", "high", "low", "close", "volume")})


def check_fresh(df: pd.DataFrame, tf: str, now: datetime, symbol: str) -> None:
    """The newest closed candle must be the one that closed most recently."""
    if df.empty:
        raise StaleData(f"{symbol} {tf}: no candles")
    minutes = TF_MINUTES[tf]
    last_close = df["ts"].iat[-1] + pd.Timedelta(minutes=minutes)
    if pd.Timestamp(now) - last_close > pd.Timedelta(minutes=minutes):
        raise StaleData(f"{symbol} {tf}: last close {last_close} is stale")


@dataclass
class Snapshot:
    symbol: str
    fetched_at: datetime
    frames: dict[str, pd.DataFrame]
    funding: float | None = None
    oi_change_4h: float | None = None  # fraction, from readings at or before t-15m
    oi_ts: datetime | None = None
    last_price: float | None = None
    notes: list[str] = field(default_factory=list)


class Market:
    def __init__(self, exchange: ccxt.binanceusdm | None = None) -> None:
        self.ex = exchange or new_exchange()
        self._cache: dict[tuple[str, str], tuple[datetime, pd.DataFrame]] = {}
        self._markets_loaded_at: datetime | None = None

    def _markets(self) -> dict:
        now = datetime.now(UTC)
        if self._markets_loaded_at is None or now - self._markets_loaded_at > timedelta(hours=6):
            self.ex.load_markets(reload=True)
            self._markets_loaded_at = now
        return self.ex.markets

    def universe(self, size: int = 50) -> list[str]:
        """Top `size` crypto USDT perpetuals by 24h quote volume, plus BTC and ETH."""
        markets = self._markets()
        ok = {
            s
            for s, m in markets.items()
            if m.get("swap")
            and m.get("linear")
            and m.get("quote") == "USDT"
            and m.get("active")
            and m["info"].get("underlyingType") == "COIN"
            and m["info"].get("contractType") == "PERPETUAL"
            and m.get("base") not in STABLES
        }
        tickers = self.ex.fetch_tickers()
        ranked = sorted(
            (t.get("quoteVolume") or 0.0, s) for s, t in tickers.items() if s in ok
        )[::-1]
        out = list(ALWAYS)
        for _, s in ranked:
            if s not in out:
                out.append(s)
            if len(out) >= size + len(ALWAYS):
                break
        return out

    def candles(self, symbol: str, tf: str, limit: int, now: datetime) -> pd.DataFrame:
        """Closed candles. Higher timeframes are cached until their next close."""
        key = (symbol, tf)
        cached = self._cache.get(key)
        if cached and tf not in ("1m", "5m", "15m"):
            df = cached[1]
            nxt = df["ts"].iat[-1] + pd.Timedelta(minutes=2 * TF_MINUTES[tf])
            if pd.Timestamp(now) < nxt and len(df) >= limit - 1:
                return df
        try:
            rows = self.ex.fetch_ohlcv(symbol, tf, limit=limit + 1)
        except ccxt.NetworkError:
            time.sleep(2)  # one retry: short network blips are common
            rows = self.ex.fetch_ohlcv(symbol, tf, limit=limit + 1)
        df = closed_only(rows, tf, now)
        check_fresh(df, tf, now, symbol)
        self._cache[key] = (now, df)
        return df

    def candles_uncached(self, symbol: str, tf: str, limit: int, now: datetime) -> pd.DataFrame:
        """Closed candles fetched fresh and never cached, so other strategies' frames are not changed."""
        try:
            rows = self.ex.fetch_ohlcv(symbol, tf, limit=limit + 1)
        except ccxt.NetworkError:
            time.sleep(2)
            rows = self.ex.fetch_ohlcv(symbol, tf, limit=limit + 1)
        df = closed_only(rows, tf, now)
        check_fresh(df, tf, now, symbol)
        return df

    def open_at(self, symbol: str, t: datetime) -> float | None:
        """Open price of the 1m candle that starts at t (known even while that candle is still forming)."""
        rows = self.ex.fetch_ohlcv(symbol, "1m", since=int(t.timestamp() * 1000), limit=1)
        if rows and int(rows[0][0]) == int(t.timestamp() * 1000):
            return float(rows[0][1])
        return None

    def candles_since(self, symbol: str, tf: str, since: datetime, now: datetime) -> pd.DataFrame:
        rows: list[list[float]] = []
        cursor = int(since.timestamp() * 1000)
        for _ in range(20):
            batch = self.ex.fetch_ohlcv(symbol, tf, since=cursor, limit=1000)
            if not batch:
                break
            rows.extend(batch)
            cursor = int(batch[-1][0]) + 60_000 * TF_MINUTES[tf]
            if len(batch) < 1000:
                break
        if not rows:
            return closed_only([], tf, now)
        dedup = {int(r[0]): r for r in rows}
        return closed_only([dedup[k] for k in sorted(dedup)], tf, now)

    def snapshot(self, symbol: str, now: datetime) -> Snapshot:
        frames = {
            "1d": self.candles(symbol, "1d", 120, now),
            "4h": self.candles(symbol, "4h", 200, now),
            "trigger": self.candles(symbol, "1h", 300, now),
        }
        frames["1h"] = frames["trigger"].iloc[-200:].reset_index(drop=True)
        snap = Snapshot(symbol, now, frames)
        try:
            snap.funding = float(self.ex.fetch_funding_rate(symbol)["fundingRate"])
        except Exception as error:  # noqa: BLE001 - optional context, recorded as missing
            snap.notes.append(f"funding unavailable ({type(error).__name__})")
        try:
            oi = self.ex.fetch_open_interest_history(symbol, "15m", limit=30)
            cutoff = now - timedelta(minutes=15)
            usable = [x for x in oi if x["timestamp"] / 1000 <= cutoff.timestamp()]
            if len(usable) >= 17 and usable[-17]["openInterestAmount"]:
                a, b = usable[-17]["openInterestAmount"], usable[-1]["openInterestAmount"]
                snap.oi_change_4h = float(b) / float(a) - 1
                snap.oi_ts = datetime.fromtimestamp(usable[-1]["timestamp"] / 1000, UTC)
        except Exception as error:  # noqa: BLE001
            snap.notes.append(f"OI unavailable ({type(error).__name__})")
        return snap

    def daily_history(self, symbol: str, now: datetime, limit: int = 1000) -> pd.DataFrame:
        """Long daily history for weekly/monthly structure. Not cached, so the 120-day frame the setups use
        is never replaced by it."""
        return closed_only(self.ex.fetch_ohlcv(symbol, "1d", limit=limit), "1d", now)

    def taker_volume(self, symbol: str, now: datetime, limit: int = 48) -> pd.DataFrame:
        """Closed 1h candles with the base volume bought by takers (Binance kline field 9), for CVD."""
        rows = self.ex.fapiPublicGetKlines({"symbol": self.ex.market(symbol)["id"], "interval": "1h", "limit": limit + 1})
        df = closed_only([[int(r[0]), *map(float, r[1:6])] for r in rows], "1h", now)
        taker = {int(r[0]): float(r[9]) for r in rows}
        df["taker_buy"] = [taker[int(t.timestamp() * 1000)] for t in df["ts"]]
        return df

    def last_price(self, symbol: str) -> float:
        return float(self.ex.fetch_ticker(symbol)["last"])


def utcnow() -> datetime:
    return datetime.now(UTC)


def polite_sleep(seconds: float) -> None:
    time.sleep(seconds)
