"""Run and log only the buy-and-hold baselines. No strategies, and no holdout data."""

import hashlib
import logging
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

import pandas as pd

from signalbot.backtest.market import CoinMarket
from signalbot.config import PROJECT_ROOT, AppConfig, BacktestConfig
from signalbot.marketdata.funding import FundingHistory
from signalbot.marketdata.history import (
    Excluded,
    load_excluded_candles,
    load_history_candles,
    load_history_funding,
    load_past_watchlists,
)
from signalbot.marketdata.scope import development_scope
from signalbot.research.buyhold import HoldResult, buy_and_hold
from signalbot.research.dataset import build_dataset
from signalbot.research.dev_report import HOLD_VARIANT, rule_variants
from signalbot.research.fingerprint import data_fingerprint, settings_fingerprint
from signalbot.research.report import DataSource, table
from signalbot.research.trials import TRIAL_LOG, Trial, TrialLog
from signalbot.research.walkforward import (
    DEVELOPMENT_END,
    DEVELOPMENT_START,
    Filter,
    make_folds,
)
from signalbot.version import CodeVersion

log = logging.getLogger(__name__)

HOLD_REPORT = PROJECT_ROOT / "docs" / "phase-2-buy-and-hold-report.md"
BTC = "BTCUSDT"
BTC_HOLD = "BTC"
LIST_HOLD = "Each month's watchlist, equal amounts"


class UncommittedCode(RuntimeError):
    """Real results need committed code, so they can be reproduced."""


@dataclass(frozen=True)
class History:
    """The development data, from before the holdout."""

    end: pd.Timestamp  # nothing at or after this was loaded
    lists: Mapping[date, Sequence[str]]
    coins: Sequence[str]
    bad_candles: Excluded
    candles: Mapping[str, pd.DataFrame]
    funding: Mapping[str, FundingHistory]

    def sources(self) -> list[DataSource]:
        return [
            DataSource(
                "15m candles (30m, 1h and 4h are built from them)",
                "data.binance.vision monthly klines",
                min(frame.index[0] for frame in self.candles.values()),
                max(frame.index[-1] for frame in self.candles.values()),
            ),
            DataSource(
                "Funding settlements",
                "data.binance.vision monthly fundingRate",
                min(h.rates.index[0] for h in self.funding.values()),
                max(h.rates.index[-1] for h in self.funding.values()),
            ),
        ]


def load_history(engine) -> History:  # noqa: ANN001
    """Uses only the research login."""
    scope = development_scope()
    lists = load_past_watchlists(engine, scope)
    expected = {month.date() for month in pd.date_range(
        DEVELOPMENT_START, DEVELOPMENT_END, freq="MS", inclusive="left")}  # fmt: skip
    if set(lists) != expected:
        raise RuntimeError("the saved watchlists don't cover every development month")
    coins = sorted({coin for members in lists.values() for coin in members} | {BTC})
    bad_candles = load_excluded_candles()
    candles = load_history_candles(engine, coins, scope, bad_candles)
    funding = load_history_funding(engine, coins, scope)
    empty = [coin for coin in coins if candles[coin].empty or funding[coin].rates.empty]
    if empty:
        raise RuntimeError(f"no candles or funding for {', '.join(empty)}")
    return History(pd.Timestamp(scope.end), lists, coins, bad_candles, candles, funding)


def lists_fingerprint(lists: Mapping[date, Sequence[str]]) -> str:
    content = repr([(month.isoformat(), list(lists[month])) for month in sorted(lists)])
    return hashlib.sha256(content.encode()).hexdigest()


def run_holds(
    markets: Mapping[str, CoinMarket],
    lists: Mapping[date, Sequence[str]],
    config: BacktestConfig,
    start: pd.Timestamp,
    end: pd.Timestamp,
    trials: TrialLog,
    *,
    rules: str,
    settings: str,
    details: Mapping[str, Any],
) -> dict[str, HoldResult]:
    """Each baseline is logged before it starts. They aren't rule variants."""
    first = {min(m for m in lists if pd.Timestamp(m, tz="UTC") >= start): [BTC]}
    trial = Trial("buy-and-hold", HOLD_VARIANT, Filter.NONE.value, rules, settings)
    found = {}
    for name, members in ((BTC_HOLD, first), (LIST_HOLD, lists)):
        period = {"start": start.isoformat(), "end": end.isoformat()}
        purpose = f"buy-and-hold: {name}"
        with trials.record(trial, {**details, **period, "purpose": purpose}) as result:
            hold = buy_and_hold(markets, members, config, start, end)
            result |= {
                "total_return": hold.total_return,
                "max_drawdown": hold.max_drawdown,
                "costs": hold.costs,
                "funding": hold.funding,
                "lowest_cash": hold.lowest_cash,
                "highest_exposure": hold.highest_exposure,
                "cover_sales": hold.cover_sales,
            }
        found[name] = hold
    return found


def hold_baselines(engine, config: AppConfig, code: CodeVersion) -> Path:  # noqa: ANN001
    """The `signalbot buy-and-hold` command. It uses the same data as `develop`."""
    if code.uncommitted_changes:
        raise UncommittedCode("commit the code before running real backtests")
    trials = TrialLog(TRIAL_LOG)
    trials.entries()  # stop now if the log was changed
    history = load_history(engine)
    details = {
        "commit": code.commit,
        "data": data_fingerprint(history.candles, history.funding),
        "watchlists": lists_fingerprint(history.lists),
        "data_until": history.end.isoformat(),
    }
    settings = settings_fingerprint(config.backtest, config.regime)
    sources = history.sources()
    # No strategies, so no signals are calculated. Prices and conditions are the same.
    data = build_dataset(
        history.candles, history.funding, history.lists, [],
        start=DEVELOPMENT_START, end=DEVELOPMENT_END, btc=BTC,
        block_alt_longs=config.regime.block_alt_longs_in_btc_downtrend,
    )  # fmt: skip
    folds = make_folds()
    start, end = folds[0].test.start, folds[-1].test.end
    holds = run_holds(
        data.markets, history.lists, config.backtest, start, end, trials,
        rules=code.rules, settings=settings, details=details,
    )  # fmt: skip
    lines = report(holds, sources, code, settings, details, start, end, trials)
    HOLD_REPORT.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    return HOLD_REPORT


def report(
    holds: Mapping[str, HoldResult],
    sources: Sequence[DataSource],
    code: CodeVersion,
    settings: str,
    details: Mapping[str, Any],
    start: pd.Timestamp,
    end: pd.Timestamp,
    trials: TrialLog,
) -> list[str]:
    counts = trials.counts()
    return [
        "# Phase 2 buy-and-hold baselines",
        "",
        "> **Survivorship bias:** BTC was chosen with hindsight, as a market that survived. The "
        "watchlists are rebuilt each month using only earlier volume, and include coins that "
        "later faded or were delisted. Contract types come from today's records, plus the "
        "user's decisions on five contracts. Today's fees are used for every year. It "
        "covers only Binance USDT perpetuals.",
        "",
        "> **These are only baselines.** They don't affect any strategy result or promotion "
        "rule. They replace the invalid buy-and-hold results in the "
        "[development report](phase-2-development-report.md). No strategies were run, and the "
        "holdout hasn't been opened. Slippage isn't calibrated, because there's no "
        "order-book data. Candles that aren't reliable count as missing, and missing funding "
        "isn't filled in, so it costs nothing here.",
        "",
        f"- **Period:** {start:%Y-%m-%d %H:%M} to {end:%Y-%m-%d %H:%M} UTC",
        f"- **Data as of:** {pd.Timestamp(details['data_until']):%Y-%m-%d %H:%M} UTC",
        f"- **Generated:** {datetime.now(UTC):%Y-%m-%d %H:%M} UTC",
        f"- **Code:** commit `{code.commit[:12]}`, rules `{code.rules[:12]}`",
        f"- **Settings:** `{settings[:12]}`. **Data:** `{details['data'][:12]}`. "
        f"**Watchlists:** `{details['watchlists'][:12]}`.",
        f"- **Trial log:** {rule_variants(trials)} rule variants, in {counts.runs} runs "
        f"({counts.failed} failed or unfinished). Baselines are logged, but they aren't rule "
        "variants.",
        "",
        "## Results",
        "",
        "Results include fees, slippage and funding. Costs, funding and cash are in dollars, "
        "starting from $10,000. Negative funding means paid.",
        "",
        *table(
            ["", "Total return", "Max drawdown", "Fees and slippage ($)", "Funding ($)"],
            [
                [
                    name,
                    f"{100 * hold.total_return:+.1f}%",
                    f"{100 * hold.max_drawdown:.1f}%",
                    f"{hold.costs:,.0f}",
                    f"{hold.funding:+,.0f}",
                ]
                for name, hold in holds.items()
            ],
        ),
        "## Leverage check",
        "",
        "If funding makes cash negative, it sells just enough at the next open to bring cash "
        "back to zero, **after that sale's slippage and fee**. It sells the largest holding "
        "first. Each sale is at least the $10 minimum order, or the whole holding if that's "
        "smaller. Any extra cash pays later funding. It never shorts, so exposure (value held / "
        "equity) can't be above 1x unless cash is negative. The table uses cash and exposure "
        "after any orders at each 15m candle. If no coin it holds is trading, it can't sell, so "
        "exposure can be above 1x until one trades again. **If that happens, the last column "
        "says No.**",
        "",
        *table(
            ["", "Lowest cash ($)", "Highest exposure", "Sales to cover funding",
             "Never above 1x?"],
            [
                [
                    name,
                    f"{hold.lowest_cash:,.2f}",
                    f"{hold.highest_exposure:.4f}x",
                    str(hold.cover_sales),
                    "Yes" if hold.highest_exposure <= 1 and hold.lowest_cash >= 0 else "**No**",
                ]
                for name, hold in holds.items()
            ],
        ),
        "## Data sources",
        "",
        *table(
            ["Data", "Source", "First", "Last"],
            [
                [s.name, s.source, f"{s.first:%Y-%m-%d %H:%M}", f"{s.last:%Y-%m-%d %H:%M}"]
                for s in sources
            ],
        ),
    ][:-1]  # fmt: skip
