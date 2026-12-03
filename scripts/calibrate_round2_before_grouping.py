"""How often do round 2's random and bootstrap tests pass when there's no edge?

It uses only made-up prices. It never connects to a database or reads market data.

Every market's price steps are random and don't depend on earlier ones, so
nothing can predict them. Coins share a common move, and volatility comes and
goes, as in real markets. It uses the real folds, engines and tests, with
fees, slippage and the approved settings.

- `H1` and `H3`: signals at random 4h closes. With `clustered`, two or three
  coins get the same signal at the same time. With `separate`, each coin has
  its own times.
- `H2a` and `H2b`: the real scores and choices, which can't predict anything here.

Each test trades one fixed variant in every fold, so this doesn't cover
choosing variants.

Intended rates, set before running this:

- Random test: 1%. Alone, it's expected to pass more often for trades that happen
  together, as the plan says. The bootstrap is there to catch that, so for
  `clustered` the random test's own rate is only shown.
- Bootstrap: 5%
- Both together: 1%, in every case

Stop rule: if a rate is above its intended rate by more than luck can explain
(exact one-sided binomial test, p below 0.05), stop and ask the user before
using real data. Never change a limit without asking.

Run with: uv run python scripts/calibrate_round2.py --markets 400
"""

import argparse
import json
import math
import time
from collections.abc import Callable
from concurrent.futures import ProcessPoolExecutor
from datetime import date
from functools import partial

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
CASES = ("H1 separate", "H1 clustered", "H3 separate", "H3 clustered", "H2a", "H2b")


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


def trade_case(name: str, clustered: bool, seed: int) -> tuple[bool, bool, int] | None:
    random = np.random.default_rng([seed, 1, name == "H3", clustered])
    strategy = SLOW_STRATEGIES[name]
    # H1's longest hold, and H3's usual 3 ATR stop.
    variant = strategy.variants[2 if name == "H1" else 0]
    coins = tuple(f"C{number}" for number in range(6))
    steps = price_steps(random, len(coins))
    made = {c: make_market(c, steps[n], random) for n, c in enumerate(coins)}
    closes = np.flatnonzero(
        np.asarray((TIMES.hour % 4 == 0) & (TIMES.minute == 0) & (TIMES >= FOLDS[0].test.start))
    )
    wanted: dict[str, dict[int, int]] = {coin: {} for coin in coins}
    events = 90 if name == "H1" else 60
    if clustered:
        for row in random.choice(closes, events, replace=False):
            direction = int(random.choice([LONG, SHORT]))
            for coin in random.choice(coins, int(random.integers(2, 4)), replace=False):
                wanted[str(coin)][int(row)] = direction
    else:
        for row in random.choice(closes, 2 * events, replace=False):
            wanted[str(random.choice(coins))][int(row)] = int(random.choice([LONG, SHORT]))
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
    result = matched_entries(
        data, strategy, trades, {fold.name: variant for fold in FOLDS}, allowed, FOLDS,
        last_entry, CONFIG, runs=RANDOM_RUNS, seed=seed,
    )  # fmt: skip
    if result.p is None:
        return None
    lower = result.lower_excess
    return result.p <= 0.01, lower is not None and lower > 0, len(trades)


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


def case_function(case: str) -> Callable[[int], tuple[bool, bool, int] | None]:
    if case.startswith("H2"):
        return partial(rotation_case, case)
    name, kind = case.split()
    return partial(trade_case, name, kind == "clustered")


def chance_of_at_least(passes: int, markets: int, rate: float) -> float:
    """The chance of this many passes or more, if the true rate is the intended one."""
    below = sum(
        math.comb(markets, count) * rate**count * (1 - rate) ** (markets - count)
        for count in range(passes)
    )
    return max(0.0, 1 - below)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--markets", type=int, default=400, help="for each case")
    parser.add_argument("--workers", type=int, default=7)
    parser.add_argument("--cases", nargs="+", choices=CASES, default=CASES)
    args = parser.parse_args()
    stop = False
    with ProcessPoolExecutor(args.workers) as pool:
        for case in args.cases:
            began = time.monotonic()
            results = list(pool.map(case_function(case), range(args.markets)))
            found = [result for result in results if result is not None]
            # A market that can't be tested counts as not passing.
            counts = {
                "random": sum(random for random, _, _ in found),
                "bootstrap": sum(bootstrap for _, bootstrap, _ in found),
                "both": sum(random and bootstrap for random, bootstrap, _ in found),
            }
            report: dict[str, object] = {
                "case": case,
                "markets": args.markets,
                "not tested": args.markets - len(found),
                "average trades or active days": round(
                    sum(size for _, _, size in found) / max(len(found), 1), 1
                ),
                "minutes": round((time.monotonic() - began) / 60, 1),
            }
            for test, passes in counts.items():
                chance = chance_of_at_least(passes, args.markets, INTENDED[test])
                only_shown = test == "random" and "clustered" in case
                too_high = chance < 0.05 and not only_shown
                stop |= too_high
                report[test] = {
                    "passes": passes,
                    "rate": round(passes / args.markets, 4),
                    "intended": INTENDED[test],
                    "chance": round(chance, 4),
                    "too high": too_high,
                    **({"only shown": True} if only_shown else {}),
                }
            print(json.dumps(report), flush=True)
    print("STOP: a rate is too high, so ask the user." if stop else "No rate is too high.")


if __name__ == "__main__":
    main()
