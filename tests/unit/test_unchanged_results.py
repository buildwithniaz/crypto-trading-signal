"""Results without missing candles must stay exactly the same.

The hashes were saved with the code at commit d1efd24, before the fix for
slippage after missing candles. They cover every trade, skipped signal and
equity value. If one changes, find out why. Don't just update it.

The made-up market is loaded from a saved Windows copy (unchanged_market.npz), because
make_market's np.exp and lognormal can differ by 1-2 ULP on Linux, which changes the hashes
without any change to the backtest code. test_saved_market_still_matches_make_market checks
that the saved copy and make_market still agree.
"""

import hashlib
from dataclasses import asdict, replace
from datetime import date

import numpy as np
import pandas as pd
import pytest
from lookahead import BAR, START, make_market
from unchanged_market import load as load_saved_market
from test_backtest import COSTLY, DEFAULT

from signalbot.backtest.engine import BacktestResult, RunOptions, run_backtest
from signalbot.backtest.market import CoinMarket, build_market
from signalbot.config import BacktestConfig
from signalbot.features.library import compute_features
from signalbot.research import buyhold
from signalbot.research.buyhold import buy_and_hold
from signalbot.setups.base import LONG, SHORT

COINS = ("A", "B", "C", "D", "E", "F", "G", "H")
GRID_START = START + pd.Timedelta(days=5)  # after some history
END = START + pd.Timedelta(days=40)
LAST_BEFORE_STOP = 1018  # one candle trades after this row, then none for 30 hours

OPTIONS = RunOptions(
    target_r=2.0,
    time_stop=pd.Timedelta(hours=12),
    entry_start=GRID_START,
    entry_end=END,
)
MODES: dict[str, tuple[BacktestConfig, RunOptions]] = {
    "normal": (COSTLY, OPTIONS),
    "delayed": (COSTLY, replace(OPTIONS, entry_delay_bars=1)),
    "no portfolio limits": (COSTLY, replace(OPTIONS, portfolio=False)),
    "approved cost rule": (DEFAULT, OPTIONS),
}
EXPECTED = {
    "normal": "2eb15b66769677246023ed2a866b0bf779db6ce97a6abbe1e3e4ae0ad9edfca2",
    "delayed": "0656a8c738f2103e24069b2e7dc6a6d48b2544cfea09d1e8c2e0c4de891c5716",
    "no portfolio limits": "02d885ffd9b87822834abe85bc18e7afa04e04cc9e9eb6eeff060f59108feebb",
    "approved cost rule": "7d17ce2942ad284a31d0101ece5c43e808fdf874501ceb980b796508f211b324",
}
EXPECTED_HOLD = "37de5f16bb16dbf1d29711fd2a809a7ff7b31b56f4f50134017d01e55e5dc6ab"

Inputs = tuple[dict[str, CoinMarket], dict[str, pd.DataFrame]]


@pytest.fixture(scope="module")
def inputs() -> Inputs:
    """Real features from complete made-up candles. One coin stops trading twice."""
    source = load_saved_market()  # = make_market(days=40, coins=COINS, seed=11) on Windows
    times = pd.date_range(GRID_START, END, freq=BAR)
    random = np.random.default_rng(12)
    markets, signals = {}, {}
    for name in COINS:
        if name == "H":
            # Stopped, not missing: the candles exist, but have no volume.
            candles = source.candles[name]
            stop = candles.index.get_loc(times[LAST_BEFORE_STOP]) + 1
            for first, count in ((stop, 120), (2500, 20)):
                candles.loc[candles.index[first : first + count], "volume"] = 0.0
            assert (candles["volume"] == 0).sum() == 140
        table = compute_features(source.coin(name))["15m"]
        assert table[["open", "high", "low", "close", "volume"]].notna().all().all()
        markets[name] = build_market(name, table, source.coin(name).funding, times)
        rows = random.choice(np.arange(len(times) - 2), 250, replace=False)
        if name == "H":
            rows = np.append(rows, LAST_BEFORE_STOP)
        rows = np.unique(rows)
        found = table.loc[times[rows]]
        side = random.choice([LONG, SHORT], len(rows)).astype(float)
        # From too close to far enough away for the 0.2R cost rule.
        wide = random.choice([0.2, 0.6, 1.0, 2.4], len(rows))
        if name == "H":
            wide[np.searchsorted(rows, LAST_BEFORE_STOP)] = 2.4
        atr = 1.2 * found["atr14"].to_numpy()
        signals[name] = pd.DataFrame(
            {"direction": side, "stop": found["close"] - side * wide * atr, "atr": atr},
            index=times[rows],
        )
    return markets, signals


def digest(value: object) -> str:
    # Python's hash() changes each time it starts. repr() keeps every float digit.
    return hashlib.sha256(repr(value).encode()).hexdigest()


def plain(value: object) -> object:
    """The same text for numpy and Python numbers."""
    if isinstance(value, dict):
        return {key: plain(item) for key, item in value.items()}
    if isinstance(value, tuple | list):
        return [plain(item) for item in value]
    if isinstance(value, np.generic):
        return value.item()
    return value.isoformat() if isinstance(value, pd.Timestamp) else value


def result_digest(result: BacktestResult) -> str:
    return digest(
        [
            plain([asdict(trade) for trade in result.trades]),
            plain([asdict(skipped) for skipped in result.skipped]),
            [time.isoformat() for time in result.equity.index],
            [float(value).hex() for value in result.equity],
        ]
    )


@pytest.mark.parametrize("mode", MODES)
def test_backtests_without_missing_candles_never_change(inputs: Inputs, mode: str) -> None:
    markets, signals = inputs
    result = run_backtest(signals, markets, *MODES[mode])
    assert len(result.trades) >= 50
    assert len(result.skipped) >= 20
    assert any(item.reason == "costs too high" for item in result.skipped) == (
        mode == "approved cost rule"
    )
    if mode == "no portfolio limits":
        reasons = {trade.exit_reason for trade in result.trades}
        assert reasons == {"stop", "target", "time", "halted", "end_of_data"}
    assert any(trade.funding for trade in result.trades)
    assert result_digest(result) == EXPECTED[mode]


def test_buy_and_hold_changes_only_when_it_sells_to_cover_funding(
    inputs: Inputs, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Without those sales, it must still match the hash from before that fix."""
    monkeypatch.setattr(buyhold._Account, "cover", lambda self, row: None)
    markets, _ = inputs
    lists = {date(2026, 2, 1): list("ABCH")}
    start = pd.Timestamp("2026-02-01", tz="UTC")
    result = buy_and_hold(markets, lists, DEFAULT, start, END)
    values = [float(value).hex() for value in [*result.equity, result.costs, result.funding]]
    assert digest(values) == EXPECTED_HOLD
    # Otherwise, this wouldn't test anything.
    assert result.lowest_cash < 0
    assert result.highest_exposure > 1
    monkeypatch.undo()
    fixed = buy_and_hold(markets, lists, DEFAULT, start, END)
    assert fixed.lowest_cash >= 0
    assert fixed.highest_exposure <= 1
    assert fixed.cover_sales > 0


def test_saved_market_still_matches_make_market() -> None:
    """The saved copy must be what make_market makes, apart from last-digit float differences."""
    saved, fresh = load_saved_market(), make_market(days=40, coins=COINS, seed=11)
    assert saved.end == fresh.end
    for name in COINS:
        for kind in ("candles", "funding", "oi"):
            a, b = getattr(saved, kind)[name], getattr(fresh, kind)[name]
            assert a.index.equals(b.index)
            pd.testing.assert_frame_equal(
                pd.DataFrame(a), pd.DataFrame(b), check_exact=False, rtol=1e-12, atol=0
            )
