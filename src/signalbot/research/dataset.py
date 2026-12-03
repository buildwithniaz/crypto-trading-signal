"""Everything the backtests need, for every coin, on one 15m time grid.

Coins are processed one at a time. Their full feature tables are too large to
keep in memory, so only prices, conditions, regimes and signals are kept.
"""

import logging
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date

import numpy as np
import pandas as pd

from signalbot.backtest.market import CoinMarket, build_market
from signalbot.features.library import RETURN_DAYS, CoinData, compute_features
from signalbot.features.timeframes import BAR, latest_known
from signalbot.marketdata.funding import FundingHistory
from signalbot.marketdata.oi import OpenInterestHistory
from signalbot.regime.classifier import classify
from signalbot.setups.base import SetupInput, Strategy, find_signals

log = logging.getLogger(__name__)

# (strategy, rule). The target doesn't change the signals, so it isn't included.
SignalKey = tuple[str, str]


@dataclass(frozen=True)
class CoinResearch:
    market: CoinMarket
    # On the same rows as the market:
    regime: np.ndarray
    longs_blocked: np.ndarray
    eligible: np.ndarray  # on the watchlist at that time
    atr: Mapping[str, np.ndarray]  # the setup timeframes' ATR, as known at each row
    signals: Mapping[SignalKey, pd.DataFrame]  # only while on the watchlist
    # The registered return features, such as return_7d, as known at each row.
    returns: Mapping[str, np.ndarray] = field(default_factory=dict)


@dataclass(frozen=True)
class Dataset:
    times: pd.DatetimeIndex
    coins: Mapping[str, CoinResearch]

    @property
    def markets(self) -> dict[str, CoinMarket]:
        return {name: coin.market for name, coin in self.coins.items()}

    def signals(self, strategy: str, rule: str) -> dict[str, pd.DataFrame]:
        return {name: coin.signals[strategy, rule] for name, coin in self.coins.items()}


def eligible_rows(
    times: pd.DatetimeIndex, coin: str, lists: Mapping[date, Sequence[str]]
) -> np.ndarray:
    """Whether the coin is on the list for each time's month.

    A list applies from 00:00 UTC on the first day of its month. A month without
    a list has no eligible coins. An older list is never used instead.
    """
    listed = {
        (month.year, month.month) for month, members in lists.items() if coin in members
    }
    keys = zip(times.year, times.month, strict=True)
    return np.fromiter((key in listed for key in keys), dtype=bool, count=len(times))


def build_dataset(
    candles: Mapping[str, pd.DataFrame],
    funding: Mapping[str, FundingHistory],
    lists: Mapping[date, Sequence[str]],
    strategies: Sequence[Strategy],
    *,
    start: pd.Timestamp,
    end: pd.Timestamp,
    btc: str,
    block_alt_longs: bool,
    open_interest: OpenInterestHistory | None = None,
    oi_symbols: Mapping[str, str] | None = None,
) -> Dataset:
    """Candles before `start` are used only for warm-up.

    `oi_symbols` gives each coin's name in the OI data. Other coins have no OI.
    """
    times = pd.date_range(start, end, freq=BAR)
    timeframes = sorted({strategy.timeframe for strategy in strategies})
    names = oi_symbols or {}

    def features(coin: str) -> dict[str, pd.DataFrame]:
        symbol = names.get(coin)
        return compute_features(
            CoinData(
                symbol or coin,
                candles[coin],
                end,
                funding[coin],
                open_interest if symbol else None,
            )
        )

    btc_table = features(btc)["4h"]
    coins: dict[str, CoinResearch] = {}
    for number, coin in enumerate(sorted(candles), start=1):
        tables = features(coin)
        regime = classify(
            tables["4h"],
            btc_table,
            tables["15m"].index,
            is_btc=coin == btc,
            block_alt_longs=block_alt_longs,
        )
        eligible = eligible_rows(times, coin, lists)
        on_list = pd.Series(eligible, index=times)
        signals: dict[SignalKey, pd.DataFrame] = {}
        for strategy in strategies:
            for variant in strategy.variants:
                key = (strategy.name, variant.rule)
                if key not in signals:
                    found = find_signals(strategy, variant, SetupInput(tables, regime))
                    keep = on_list.reindex(found.index).eq(True).to_numpy()
                    signals[key] = found[keep]
        on_grid = regime.reindex(times)
        coins[coin] = CoinResearch(
            market=build_market(coin, tables["15m"], funding[coin], times),
            regime=on_grid["regime"].fillna(0).to_numpy(int),
            # Missing counts as blocked.
            longs_blocked=~on_grid["longs_blocked"].eq(False).to_numpy(),
            eligible=eligible,
            atr={
                name: latest_known(tables[name][["atr14"]], times, name)["atr14"].to_numpy()
                for name in timeframes
            },
            signals=signals,
            returns={
                name: tables["15m"][name].reindex(times).to_numpy(float)
                for name in (f"return_{days}d" for days in RETURN_DAYS)
            },
        )
        if number % 10 == 0:
            log.info("prepared %d of %d coins", number, len(candles))
    return Dataset(times, coins)
