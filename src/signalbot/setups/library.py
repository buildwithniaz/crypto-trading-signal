"""Every strategy and variant, in a fixed order. All must pass the look-ahead tests."""

import pandas as pd

from signalbot.regime.classifier import Regime
from signalbot.setups.base import Strategy, Variant
from signalbot.setups.pullback import ANCHORS, find_pullbacks

TARGETS = (1.5, 2.5)


def _variants(rules: tuple[str, ...]) -> tuple[Variant, ...]:
    return tuple(
        Variant(f"{rule}-{target}R", rule, target) for rule in rules for target in TARGETS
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
    )
}
