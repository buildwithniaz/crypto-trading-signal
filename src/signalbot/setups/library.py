"""Every strategy and variant, in a fixed order. All must pass the look-ahead tests."""

from collections.abc import Iterable

import pandas as pd

from signalbot.features.timeframes import STEPS
from signalbot.regime.classifier import Regime
from signalbot.setups import breakout, sweep
from signalbot.setups.base import Strategy, Variant
from signalbot.setups.pullback import ANCHORS, find_pullbacks

TARGETS = (1.5, 2.5)
TIME_STOP_BARS = 24  # for B and C


def _variants(rules: Iterable[str]) -> tuple[Variant, ...]:
    return tuple(
        Variant(f"{rule}-{target}R", rule, target) for rule in rules for target in TARGETS
    )


def _breakout(timeframe: str) -> Strategy:
    return Strategy(
        name=f"B-{timeframe}",
        timeframe=timeframe,
        time_stop=TIME_STOP_BARS * STEPS[timeframe],
        long_regimes=frozenset({Regime.RANGE}),
        short_regimes=frozenset({Regime.RANGE}),
        variants=_variants(breakout.RULES),
        find=breakout.breakout_finder(timeframe),
    )


def _sweep(timeframe: str) -> Strategy:
    return Strategy(
        name=f"C-{timeframe}",
        timeframe=timeframe,
        time_stop=TIME_STOP_BARS * STEPS[timeframe],
        long_regimes=frozenset({Regime.RANGE, Regime.TREND_UP}),
        short_regimes=frozenset({Regime.RANGE, Regime.TREND_DOWN}),
        variants=_variants(sweep.RULES),
        find=sweep.sweep_finder(timeframe),
    )


STRATEGIES: dict[str, Strategy] = {
    strategy.name: strategy
    for strategy in (
        Strategy(
            name="A-1h",
            timeframe="1h",
            time_stop=pd.Timedelta(hours=24),
            long_regimes=frozenset({Regime.TREND_UP}),
            short_regimes=frozenset({Regime.TREND_DOWN}),
            variants=_variants(ANCHORS),
            find=find_pullbacks,
        ),
        _breakout("30m"),
        _breakout("1h"),
        _sweep("30m"),
        _sweep("1h"),
    )
}
