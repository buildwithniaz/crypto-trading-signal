"""The strategies for live observation, fixed in docs/live-observation-plan.md.

H3 is round 2's own strategy and variant, unchanged. H3-fast changes only the
channel length and the watchlist ranks. Neither may change during observation.
"""

from dataclasses import dataclass, replace
from datetime import timedelta

from signalbot.setups import slow
from signalbot.setups.base import Strategy
from signalbot.setups.slow import NO_TARGET, TREND_HOLD, SlowVariant

# Round 2's "final variant", chosen by its fixed rule before the holdout.
H3_VARIANT = "60bar-5atr-top10"
FAST_CHANNEL_BARS = 30


@dataclass(frozen=True)
class LiveStrategy:
    strategy: Strategy  # with exactly one variant
    top: int  # the watchlist ranks it can use, such as 10 for ranks 1-10
    stop_atr: float
    trail_every: timedelta  # how often the trailing stop can move
    extra_channel: int | None = None  # a channel length the features don't include

    @property
    def name(self) -> str:
        return self.strategy.name

    @property
    def variant(self) -> SlowVariant:
        found = self.strategy.variants[0]
        assert isinstance(found, SlowVariant)
        return found


def _h3() -> LiveStrategy:
    variant = next(v for v in slow.H3.variants if v.name == H3_VARIANT)
    assert isinstance(variant, SlowVariant)
    strategy = replace(slow.H3, variants=(variant,))
    return LiveStrategy(strategy, variant.top, variant.stop_atr, timedelta(hours=4))


def _h3_fast() -> LiveStrategy:
    variant = SlowVariant(
        name=f"{FAST_CHANNEL_BARS}bar-5atr-top20",
        rule=f"{FAST_CHANNEL_BARS}-5",
        target_r=NO_TARGET,
        top=20,
        stop_atr=5.0,
        hold=TREND_HOLD,
        trailing=True,
    )
    strategy = replace(slow.H3, name="H3-fast", variants=(variant,))
    return LiveStrategy(
        strategy, variant.top, variant.stop_atr, timedelta(hours=4), FAST_CHANNEL_BARS
    )


H3 = _h3()
H3_FAST = _h3_fast()
TREND_STRATEGIES: dict[str, LiveStrategy] = {item.name: item for item in (H3, H3_FAST)}
