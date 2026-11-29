"""Shared look-ahead check: later data must never change earlier results.

Each step's tests use this. `compute` turns a Market into tables indexed by
when their rows became known.
"""

from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass, replace

import numpy as np
import pandas as pd

from signalbot.features.library import CoinData
from signalbot.marketdata.funding import FundingHistory
from signalbot.marketdata.oi import OpenInterestHistory
from signalbot.marketdata.oi_check import run_checks

BAR = pd.Timedelta(minutes=15)
OI_LAG = pd.Timedelta(minutes=15)
FUNDING_LAG = pd.Timedelta(minutes=1)
START = pd.Timestamp("2026-01-01", tz="UTC")


@dataclass(frozen=True)
class Market:
    """Every input, for every coin."""

    candles: Mapping[str, pd.DataFrame]  # 15m, by open time
    funding: Mapping[str, pd.Series]
    oi: Mapping[str, pd.DataFrame]
    end: pd.Timestamp

    def coin(self, symbol: str) -> CoinData:
        history = OpenInterestHistory(
            self.oi, run_checks(self.oi, self.candles), self.end.to_pydatetime()
        )
        return CoinData(
            symbol,
            self.candles[symbol],
            self.end,
            FundingHistory(self.funding[symbol]),
            history,
        )


Compute = Callable[[Market], Mapping[str, pd.DataFrame]]


def make_market(
    days: int = 100, coins: tuple[str, ...] = ("A",), seed: int = 0, volume_spread: float = 0.5
) -> Market:
    random = np.random.default_rng(seed)
    end = START + pd.Timedelta(days=days)
    candles, funding, oi = {}, {}, {}
    for symbol in coins:
        opens = pd.date_range(START, end - BAR, freq="15min")
        close = 100 * np.exp(np.cumsum(random.normal(0, 0.004, len(opens))))
        first = np.concatenate([[100.0], close[:-1]])
        candles[symbol] = pd.DataFrame(
            {
                "open": first,
                "high": np.maximum(first, close) * (1 + random.exponential(0.001, len(opens))),
                "low": np.minimum(first, close) * (1 - random.exponential(0.001, len(opens))),
                "close": close,
                "volume": random.lognormal(10, volume_spread, len(opens)),
            },
            index=opens,
        )
        # Some settlements are exactly on the hour; others are a few ms late.
        settled = pd.date_range(START, end, freq="4h")
        late = pd.to_timedelta(random.choice([0, 2, 26], len(settled)), unit="ms")
        funding[symbol] = pd.Series(
            random.normal(0.0001, 0.0002, len(settled)), index=settled + late
        )
        times = pd.date_range(START, end, freq="30min")
        amount = 1_000_000 * np.exp(np.cumsum(random.normal(0, 0.001, len(times))))
        price = candles[symbol]["open"].reindex(times).ffill().to_numpy()
        oi[symbol] = pd.DataFrame(
            {"amount": amount, "value": amount * price, "source": "test"}, index=times
        )
    return Market(candles, funding, oi, end)


def _is_later(market: Market, t: pd.Timestamp) -> Iterator[tuple[str, str, np.ndarray]]:
    """Which rows weren't known at t."""
    for symbol in market.candles:
        # A candle is known once it closes, 15 minutes after its open time.
        yield "candles", symbol, np.asarray(market.candles[symbol].index + BAR > t)
        yield "funding", symbol, np.asarray(market.funding[symbol].index + FUNDING_LAG > t)
        yield "oi", symbol, np.asarray(market.oi[symbol].index + OI_LAG > t)


def _apply(market: Market, t: pd.Timestamp, edit: Callable) -> Market:
    tables = {
        "candles": dict(market.candles),
        "funding": dict(market.funding),
        "oi": dict(market.oi),
    }
    for kind, symbol, later in _is_later(market, t):
        tables[kind][symbol] = edit(kind, tables[kind][symbol].copy(), later)
    return replace(market, **tables)


def _change(kind: str, data, later: np.ndarray):
    if kind == "funding":
        data[later] = -data[later] * 50 + 0.01
    elif kind == "oi":
        data.loc[later, ["amount", "value"]] *= 9.0
    else:
        # Turn the later path upside down, with huge moves and volume.
        prices = ["open", "high", "low", "close"]
        flipped = 10_000 / data.loc[later, ["open", "low", "high", "close"]]
        data.loc[later, prices] = flipped.to_numpy()
        data.loc[later, "volume"] *= 1_000
    return data


def _remove_some(kind: str, data, later: np.ndarray):
    """Remove every third later row, starting with the very next one."""
    positions = np.flatnonzero(later)
    return data.drop(data.index[positions[::3]])


def _remove_all(kind: str, data, later: np.ndarray):
    return data[~later]


def variations(market: Market, t: pd.Timestamp) -> dict[str, Market]:
    """Markets that are the same up to t and different afterwards."""
    ended = _apply(market, t, _remove_all)
    return {
        "changed": _apply(market, t, _change),
        "some removed": _apply(market, t, _remove_some),
        "all removed": ended,
        "data ends at t": replace(ended, end=t),
    }


def find_lookahead(
    compute: Compute, market: Market, cutoffs: list[pd.Timestamp]
) -> list[str]:
    """Every place where later data changed an earlier result. Exact comparison.

    It starts from the changed market too, so adding later data is also tested:
    "all removed" and "data ends at t" compared with the original add it back.
    """
    original = compute(market)
    problems = []
    for t in cutoffs:
        for name, varied in variations(market, t).items():
            result = compute(varied)
            if set(result) != set(original):
                problems.append(f"{t} {name}: different tables")
                continue
            for table, expected in original.items():
                expected = expected[expected.index <= t]
                found = result[table]
                found = found[found.index <= t]
                try:
                    pd.testing.assert_frame_equal(
                        found, expected, check_exact=True, check_freq=False
                    )
                except AssertionError as error:
                    detail = " ".join(str(error).split())[:200]
                    problems.append(f"{t} {name} {table}: {detail}")
    return problems


def boundary_cutoffs(market: Market, day: int) -> list[pd.Timestamp]:
    """Cutoffs on, and just before or after, the 15m, 1h, 4h and day boundaries."""
    midnight = START + pd.Timedelta(days=day)
    offsets = ["0min", "15min", "30min", "60min", "225min", "240min", "255min", "1425min"]
    cutoffs = [midnight + pd.Timedelta(offset) for offset in offsets]
    assert max(cutoffs) < market.end
    return cutoffs
