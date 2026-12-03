"""How often do round 2's H1 and H3 tests pass when there's no edge, with grouped matching?

It uses only made-up prices. It never connects to a database or reads market data.
The cases, seeds and stop rule are fixed in
docs/phase-2-round-2-grouped-matching-draft.md, approved in commit 8800b9f.

Every market's price steps are random and don't depend on earlier ones, so
nothing can predict them. Coins share a common move, and volatility comes and
goes, as in real markets. It uses the real folds, engines and tests, with
fees, slippage and the approved settings. Signals come at random 4h closes:

- `separate`: each coin has its own times.
- `clustered`: two or three coins get the same signal at the same time.
- `nearby`: two or three coins get the same direction, each delayed by 0-5 4h steps.
- `waves`: three clusters in the same direction, each 24-72 hours after the one before.

The first two use exactly the same markets and trades as the first calibration
(`scripts/calibrate_round2_before_grouping.py`), and every market's trades are
checked against it before the new tests run. Each test trades one fixed variant
in every fold, so this doesn't cover choosing variants. H2's code is unchanged,
and its first calibration results stand.

Intended rates: random test 1%, bootstrap 5%, both together 1%, in every case.
Stop rule: a rate is above its intended rate by more than luck can explain (exact
one-sided binomial test, p below 0.05), in any case or in H1 and H3 combined for
any type. It also stops if more than 1% of a case's markets can't be tested.
Then stop and ask the user before using real data. Never change a limit or seed
without asking, and don't run it again to get a different result.

Run with: uv run python scripts/calibrate_round2.py --markets 400
"""

import argparse
import importlib.util
import json
import math
import sys
import time
from collections.abc import Callable, Mapping, Sequence
from concurrent.futures import ProcessPoolExecutor
from datetime import date
from functools import partial
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from signalbot.backtest.market import CoinMarket, build_market
from signalbot.config import load_config
from signalbot.features.timeframes import BAR
from signalbot.marketdata.funding import FundingHistory
from signalbot.regime.classifier import Regime
from signalbot.research import rotation_study, slow_walkforward
from signalbot.research.dataset import CoinResearch, Dataset
from signalbot.research.matched import matched_entries
from signalbot.research.resampling import beta, lower_alpha, sharpe
from signalbot.research.walkforward import DEVELOPMENT_END, make_folds
from signalbot.setups.base import LONG, SHORT, SIGNAL_COLUMNS
from signalbot.setups.relative_strength import ROTATIONS
from signalbot.setups.slow import SLOW_STRATEGIES

CONFIG = load_config().backtest
FOLDS = make_folds()
START = FOLDS[0].test.start - pd.Timedelta(days=31)  # enough for 30-day returns
TIMES = pd.date_range(START, DEVELOPMENT_END, freq=BAR)
BTC = "BTC"
RANDOM_RUNS = 999  # p can be exactly 0.01, so the intended rate is exactly 1%
H2_RANDOM_RUNS = 99  # slower. p at most 0.01 then also means exactly 1%
INTENDED = {"random": 0.01, "bootstrap": 0.05, "both": 0.01}
KINDS = ("separate", "clustered", "nearby", "waves")
OLD_KINDS = ("separate", "clustered")
CASES = tuple(f"{name} {kind}" for name in ("H1", "H3") for kind in KINDS)
MAX_UNTESTED = 0.01  # more than this share of a case's markets stops the run
NEARBY_DELAYS = 5  # 0-5 4h steps
WAVE_GAPS = (6, 18)  # 24-72 hours, in 4h steps
WAVE_ROOM = 36  # later closes needed for a wave's start
OLD_SCRIPT = Path(__file__).with_name("calibrate_round2_before_grouping.py")


def price_steps(random: np.random.Generator, coins: int) -> np.ndarray:
    """Independent of the past, except for how volatile they are. No drift."""
    days = len(TIMES) // 96 + 1
    level = np.zeros(days)
    for day in range(1, days):
        level[day] = 0.95 * level[day - 1] + random.normal(0, 0.15)
    volatility = 0.003 * np.repeat(np.exp(level), 96)[: len(TIMES)]
    # The t-distribution has fat tails. This scales its variance to 1.
    scale = math.sqrt(3 / 5)
    common = scale * random.standard_t(5, len(TIMES))
    found = np.empty((coins, len(TIMES)))
    for coin in range(coins):
        own = scale * random.standard_t(5, len(TIMES))
        step = volatility * (0.6 * common + 0.8 * own)
        # A fair price for both longs and shorts: the average return is 0.
        found[coin] = np.log1p(np.clip(step, -0.5, 0.5))
    return found


def make_market(
    name: str, steps: np.ndarray, random: np.random.Generator
) -> tuple[CoinMarket, np.ndarray]:
    close = 100 * np.exp(np.cumsum(steps))
    first = np.concatenate([[100.0], close[:-1]])
    wick = 0.0005 * random.exponential(1, (2, len(TIMES)))
    frame = pd.DataFrame(
        {
            "open": first,
            "high": np.maximum(first, close) * (1 + wick[0]),
            "low": np.minimum(first, close) * (1 - wick[1]),
            "close": close,
            "volume": 1e6 / close * random.lognormal(0, 0.5, len(TIMES)),
        },
        index=TIMES,
    )
    frame["true_range"] = frame["high"] - frame["low"]
    frame["atr14"] = frame["true_range"].ewm(alpha=1 / 14, adjust=False).mean()
    settled = TIMES[::32]
    rates = pd.Series(random.normal(0.00005, 0.0001, len(settled)), index=settled)
    market = build_market(name, frame, FundingHistory(rates), TIMES)
    # About the size of a 4h ATR, and it uses only earlier bars.
    return market, 4 * frame["atr14"].rolling(96, min_periods=1).mean().to_numpy()


def make_coin(market: CoinMarket, atr: np.ndarray, signals: dict) -> CoinResearch:
    close = pd.Series(market.close)
    return CoinResearch(
        market=market,
        regime=np.full(len(TIMES), int(Regime.RANGE)),
        longs_blocked=np.zeros(len(TIMES), dtype=bool),
        eligible=np.ones(len(TIMES), dtype=bool),
        atr={"4h": atr},
        signals=signals,
        returns={
            f"return_{days}d": (close / close.shift(days * 96) - 1).to_numpy() for days in (7, 30)
        },
    )


def months(members: tuple[str, ...]) -> dict[date, tuple[str, ...]]:
    found = pd.date_range(START.normalize() - pd.DateOffset(months=1), DEVELOPMENT_END, freq="MS")
    return {month.date(): members for month in found}


def trade_signals(
    random: np.random.Generator, kind: str, name: str, closes: np.ndarray, coins: Sequence[str]
) -> dict[str, dict[int, int]]:
    """Each coin's signal rows and directions. A later signal replaces an earlier one."""
    wanted: dict[str, dict[int, int]] = {coin: {} for coin in coins}
    events = 90 if name == "H1" else 60
    if kind == "clustered":
        for row in random.choice(closes, events, replace=False):
            direction = int(random.choice([LONG, SHORT]))
            for coin in random.choice(coins, int(random.integers(2, 4)), replace=False):
                wanted[str(coin)][int(row)] = direction
    elif kind == "separate":
        for row in random.choice(closes, 2 * events, replace=False):
            wanted[str(random.choice(coins))][int(row)] = int(random.choice([LONG, SHORT]))
    elif kind == "nearby":
        for row in random.choice(closes[:-NEARBY_DELAYS], events, replace=False):
            first = int(np.searchsorted(closes, row))
            direction = int(random.choice([LONG, SHORT]))
            chosen = random.choice(coins, int(random.integers(2, 4)), replace=False)
            delays = random.integers(0, NEARBY_DELAYS + 1, size=len(chosen))
            for coin, delay in zip(chosen, delays, strict=True):
                wanted[str(coin)][int(closes[first + delay])] = direction
    elif kind == "waves":
        for row in random.choice(closes[:-WAVE_ROOM], events // 3, replace=False):
            first = int(np.searchsorted(closes, row))
            direction = int(random.choice([LONG, SHORT]))
            gaps = random.integers(WAVE_GAPS[0], WAVE_GAPS[1] + 1, size=2)
            for position in (first, first + int(gaps[0]), first + int(gaps.sum())):
                for coin in random.choice(coins, int(random.integers(2, 4)), replace=False):
                    wanted[str(coin)][int(closes[position])] = direction
    else:
        raise ValueError(f"unknown kind: {kind}")
    return wanted


def market_random(name: str, kind: str, seed: int) -> np.random.Generator:
    """The old cases keep the first calibration's seeds. The new ones get their own."""
    if kind in OLD_KINDS:
        return np.random.default_rng([seed, 1, name == "H3", kind == "clustered"])
    return np.random.default_rng([seed, 3, int(name == "H3"), KINDS.index(kind) - 2])


def make_trades(name: str, kind: str, seed: int) -> dict[str, Any]:
    """The made-up markets, signals and the strategy's real trades."""
    random = market_random(name, kind, seed)
    strategy = SLOW_STRATEGIES[name]
    # H1's longest hold, and H3's usual 3 ATR stop.
    variant = strategy.variants[2 if name == "H1" else 0]
    coins = tuple(f"C{number}" for number in range(6))
    steps = price_steps(random, len(coins))
    made = {c: make_market(c, steps[n], random) for n, c in enumerate(coins)}
    closes = np.flatnonzero(
        np.asarray((TIMES.hour % 4 == 0) & (TIMES.minute == 0) & (TIMES >= FOLDS[0].test.start))
    )
    wanted = trade_signals(random, kind, name, closes, coins)
    data_coins = {}
    for coin, (market, atr) in made.items():
        rows = np.array(sorted(wanted[coin]), dtype=int)
        table = pd.DataFrame(0.0, index=TIMES[rows], columns=list(SIGNAL_COLUMNS))
        direction = np.array([wanted[coin][int(row)] for row in rows], dtype=float)
        price, size = market.close[rows], atr[rows]
        table["direction"], table["price"], table["atr"] = direction, price, size
        table["stop"] = direction * (direction * price - variant.stop_atr * size)
        table["regime"] = float(Regime.RANGE)
        data_coins[coin] = make_coin(market, atr, {(name, variant.rule): table})
    data = Dataset(TIMES, data_coins)
    members = coins + tuple(f"unused{number}" for number in range(14))
    allowed = slow_walkforward.allowed_rows(data, months(members))
    choices = [slow_walkforward.SlowChoice(fold, (), variant) for fold in FOLDS]
    last_entry = FOLDS[-1].test.end - slow_walkforward.margin(strategy)
    signals = slow_walkforward.chosen_signals(data, strategy, allowed, choices, last_entry)
    trades = slow_walkforward.run_test(data, strategy, signals, FOLDS, CONFIG).trades
    return {
        "data": data, "strategy": strategy, "variant": variant, "allowed": allowed,
        "last_entry": last_entry, "trades": tuple(trades),
    }  # fmt: skip


class _Captured(Exception):
    pass


def old_trades(name: str, kind: str, seed: int) -> tuple:
    """The first calibration's trades for this market, from its unchanged script."""
    old = sys.modules.get("calibrate_before_grouping")
    if old is None:
        spec = importlib.util.spec_from_file_location("calibrate_before_grouping", OLD_SCRIPT)
        old = importlib.util.module_from_spec(spec)  # type: ignore[arg-type]
        sys.modules["calibrate_before_grouping"] = old
        spec.loader.exec_module(old)  # type: ignore[union-attr]
    found: dict[str, tuple] = {}

    def capture(data, strategy, trades, *_, **__):  # noqa: ANN001, ANN002, ANN003, ANN202
        found["trades"] = tuple(trades)
        raise _Captured

    old.matched_entries = capture
    try:
        old.trade_case(name, kind == "clustered", seed)
    except _Captured:
        pass
    return found["trades"]


def trade_case(name: str, kind: str, seed: int) -> dict[str, Any] | None:
    made = make_trades(name, kind, seed)
    trades = made["trades"]
    if kind in OLD_KINDS and repr(old_trades(name, kind, seed)) != repr(trades):
        raise RuntimeError(f"{name} {kind}, market {seed}: the trades changed")
    variant = made["variant"]
    result = matched_entries(
        made["data"], made["strategy"], trades, {fold.name: variant for fold in FOLDS},
        made["allowed"], FOLDS, made["last_entry"], CONFIG, runs=RANDOM_RUNS, seed=seed,
    )  # fmt: skip
    if result.p is None:
        return None
    lower = result.lower_excess
    return {
        "random": result.p <= 0.01,
        "bootstrap": lower is not None and lower > 0,
        "trades": len(trades),
        "groups": result.groups,
        "largest": result.largest_group,
        "grouped": result.grouped_trades,
        "wider": result.any_regime,
    }


def rotation_case(name: str, seed: int) -> tuple[bool, bool, int] | None:
    random = np.random.default_rng([seed, 2, name == "H2b"])
    strategy = ROTATIONS[name]
    variant = strategy.variants[1]  # 7 days, top 20
    members = (BTC, *(f"C{number}" for number in range(19)))
    steps = price_steps(random, len(members))
    coins = {}
    for number, coin in enumerate(members):
        market, atr = make_market(coin, steps[number], random)
        coins[coin] = make_coin(market, atr, {})
    data = Dataset(TIMES, coins)
    choices = [rotation_study.RotationChoice(fold, (), variant) for fold in FOLDS]
    test = rotation_study.run_test(data, months(members), strategy, choices, BTC, CONFIG)
    result = rotation_study.random_portfolios(
        data, strategy, test, CONFIG, runs=H2_RANDOM_RUNS, seed=seed
    )
    if result is None:
        return None
    first, last = data.times.get_indexer([FOLDS[0].test.start, FOLDS[-1].test.end])
    btc = coins[BTC].market.last_close[first : last + 1 : 96]
    own = test.daily.returns
    market_returns = btc[1:] / btc[:-1] - 1
    if sharpe(own) is None or beta(own, market_returns) is None:
        return None
    lower = lower_alpha(own, market_returns)
    passed = result.p <= 0.01 and result.p_before_costs <= 0.01
    return passed, lower is not None and lower > 0, int(test.daily.active.sum())


def chance_of_at_least(passes: int, markets: int, rate: float) -> float:
    """The chance of this many passes or more, if the true rate is the intended one."""
    below = sum(
        math.comb(markets, count) * rate**count * (1 - rate) ** (markets - count)
        for count in range(passes)
    )
    return max(0.0, 1 - below)


def case_function(case: str) -> Callable[[int], Any]:
    if case.startswith("H2"):
        return partial(rotation_case, case)
    name, kind = case.split()
    return partial(trade_case, name, kind)


def stop_limit(markets: int, rate: float) -> int:
    """The fewest passes that are more than luck can explain."""
    return next(k for k in range(markets + 1) if chance_of_at_least(k, markets, rate) < 0.05)


def summarise(case: str, markets: int, results: Sequence[Mapping[str, Any] | None]) -> dict:
    """One case's passes. A market that can't be tested counts as not passing."""
    found = [result for result in results if result is not None]
    report: dict[str, Any] = {
        "case": case,
        "markets": markets,
        "not tested": markets - len(found),
        "untested limit": int(markets * MAX_UNTESTED) + 1,
    }
    report["untested too high"] = report["not tested"] >= report["untested limit"]
    for key in ("trades", "groups", "largest", "grouped", "wider"):
        values = [result[key] for result in found]
        report[f"average {key}"] = round(sum(values) / max(len(values), 1), 2)
    passes = {
        "random": sum(r["random"] for r in found),
        "bootstrap": sum(r["bootstrap"] for r in found),
        "both": sum(r["random"] and r["bootstrap"] for r in found),
    }
    for test, count in passes.items():
        report[test] = check(count, markets, INTENDED[test])
    return report


def check(passes: int, markets: int, rate: float) -> dict[str, Any]:
    chance = chance_of_at_least(passes, markets, rate)
    return {
        "passes": passes,
        "rate": round(passes / markets, 4),
        "intended": rate,
        "stop at": stop_limit(markets, rate),
        "chance": round(chance, 4),
        "too high": chance < 0.05,
    }


def combined(reports: Mapping[str, Mapping[str, Any]]) -> list[dict[str, Any]]:
    """H1 and H3 together, for each type that has both."""
    found = []
    for kind in KINDS:
        pair = [reports.get(f"{name} {kind}") for name in ("H1", "H3")]
        if None in pair:
            continue
        markets = sum(report["markets"] for report in pair)  # type: ignore[index]
        found.append(
            {
                "combined": f"H1 + H3 {kind}",
                "markets": markets,
                **{
                    test: check(
                        sum(r[test]["passes"] for r in pair), markets, INTENDED[test]  # type: ignore[index]
                    )
                    for test in INTENDED
                },
            }
        )
    return found


def verdict(reports: Mapping[str, Mapping[str, Any]], pairs: Sequence[Mapping[str, Any]]) -> str:
    stop = any(
        report["untested too high"] or any(report[test]["too high"] for test in INTENDED)
        for report in reports.values()
    ) or any(pair[test]["too high"] for pair in pairs for test in INTENDED)
    if stop:
        return "STOP: a limit was reached, so ask the user."
    if set(reports) != set(CASES) or len(pairs) != len(KINDS):
        return "INCOMPLETE: not every case ran, so this isn't a pass."
    return "No limit was reached."


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--markets", type=int, default=400, help="for each case")
    parser.add_argument("--workers", type=int, default=6)
    parser.add_argument("--cases", nargs="+", choices=CASES, default=CASES)
    args = parser.parse_args()
    reports: dict[str, dict[str, Any]] = {}
    with ProcessPoolExecutor(args.workers) as pool:
        for case in args.cases:
            began = time.monotonic()
            results = list(pool.map(case_function(case), range(args.markets)))
            report = summarise(case, args.markets, results)
            report["minutes"] = round((time.monotonic() - began) / 60, 1)
            reports[case] = report
            print(json.dumps(report), flush=True)
    pairs = combined(reports)
    for pair in pairs:
        print(json.dumps(pair), flush=True)
    print(verdict(reports, pairs), flush=True)


if __name__ == "__main__":
    main()
