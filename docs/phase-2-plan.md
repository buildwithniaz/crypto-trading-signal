# Phase 2 plan: scanner and backtester

**Status:** approved on 30 November 2026, with the recommended default for all
six decisions, 0.05% taker / 0.02% maker fees, and two additions:

1. Reports also show signal frequency: trades per week, for each strategy and overall.
2. After each build step, a short progress note is saved and committed in
   [phase-2-progress.md](phase-2-progress.md): what's done, what's next and any open issues.

**Still needs separate approval:** the 15m download and opening the holdout.

This plan is based on read-only database queries and archive file listings. No
strategy returns have been calculated.

## What I found

1. **The current watchlist would bias the holdout.** It was ranked on volume from 30 Oct to 28 Nov 2026, inside the holdout period. The always-included coins (TAO, SOL, LINK, SUI) were also chosen with hindsight. The final test needs past watchlists.
2. **Two years gives a weak test.** After reserving the holdout, 6-month train and 3-month test windows leave only 5 folds. If each fold were a coin flip, 3 or more would be positive half the time.
3. **Funding timestamps need care.** Of 53,092 settlements, 25,374 are up to 26 ms past the hour and the rest are exactly on it. A plain `<= t` check would treat them differently, so features will use only settlements **at or before t - 1 minute**.
4. **Volume may help catch bad OI.** I checked hourly data for five coins from Oct 2025 to Aug 2026, about 7,900 changes per coin:

   | | Result |
   |---|---|
   | Largest OI change compared with that hour's volume | 0.54x (EVAA); 0.41x or less for the others |
   | Changes over 10% | 44, so a size limit alone would block many readings that passed verification |

   This is only evidence from those five coins. The same query across all 21 coins timed out. I'd also need to confirm that OI and volume count contracts the same way.
5. **Archive files don't show when a coin was delisted.** 892 symbols have files since Nov 2024, and only 5 stop before Oct 2026. But 137 contracts in our database are inactive. Small recent files suggest some continue after trading stops, though new listings also have small files. I haven't checked their contents.
6. **Entering at the next bar's open is optimistic.** It's the same moment the signal candle closes, but the collector took 13.6-19.2 seconds to save candles. A person acting on Telegram would be slower, so I'll also test a 15-minute delay.

## Decisions for you

| # | Decision | Recommended default |
|---|---|---|
| 1 | History | Use archive candles and funding from **Sep 2022**. This gives **12 folds**; OI comparisons still start in Dec 2024. |
| 2 | Build order | Rebuild past watchlists **before** walk-forward. Otherwise, we'd see biased results and then have to rerun everything. |
| 3 | Holdout | Open it only if a setup passes every earlier test. If none does, report "no edge found" and **keep it unused**. This changes the "run it once at the end" rule. |
| 4 | Delayed entry | Add a promotion rule: expectancy must still be above 0 when entry is **15 minutes later**. |
| 5 | Indicators | Write the few we need ourselves instead of using `pandas-ta`, and update the Stack line in CLAUDE.md. Its [PyPI page](https://pypi.org/project/pandas-ta) warned it could be archived after 1 Jul 2026, and I couldn't confirm pandas 3 support. This also lets us check every formula for look-ahead. |
| 6 | Account and limits | $10,000 starting equity, 0.5% risk per trade and no more than 1x equity per position. Allow 5 open positions, with **3 in the same direction, including BTC**. |

I'd also add `matplotlib` for the charts, after checking its current docs. I'll check the docs for any other library before writing code that connects to it.

## Code layout

New packages go in `src/signalbot/`:

- **`marketdata/`:** candle, funding and OI readers, including `oi.py`, plus the holdout guard
- **`features/`, `regime/`, `setups/`:** calculations with no database access
- **`scanner/`:** a `signalbot scan` command that prints candidates and sends nothing
- **`backtest/`, `research/`:** simulated trades and costs; walk-forward, baselines, trial log and reports

The scanner and backtester will **use the same setup code**, and a test will check that their signals match. Every signal and report will store data times and sources. Reports will also include the code version, settings and a data fingerprint. Stale or missing candles, or stale funding, mean no signal. Stale OI only turns off OI conditions. The current freshness check groups all three, so the scanner will handle them separately.

## 0. OI access

### Reading OI

- `marketdata/oi.py` will be the only OI reader for features, the scanner and backtests. Callers can't choose the source or the lag.
- It uses 30m readings only. For each decision time, it returns only readings at or before `t - 15 min`. If the latest is over 60 minutes old, OI is unavailable. Nothing is filled forward.
- Verified archive data comes first, then API data. If the sources disagree on a reading, it's dropped. A coin that fails the existing `compatible` check can't combine them: backtests use only the verified archive, and live OI is blocked.
- Excluded and unclear days are removed from **both** sources. For excluded days, that includes the following 00:00 reading.
- **Remaining hindsight:** day exclusions were decided using later data. They're fixed inputs that can remove readings but never change values. Reports will say this, and future-data tests will keep the list fixed.

### Enforcement

- **Database:** a new research user can read OI only through a filtered view, not the original table. I won't reuse the MCP user because it can read every table.
- **Code:** a test fails if a research package imports the collector, `Repository` or OI tables, or uses OI SQL outside `oi.py`.
- **Tests:** raw OI gets obviously wrong marker values that must never appear. Others cover `t-15m` exactly, 1 ms later, bad days, midnight, source conflicts and denied database access.
- **Limit:** these tests cover supported code paths. They can't stop someone deliberately using the database owner's login. The view blocks raw data; the Python reader enforces the lag.

### Live check (past data only)

- **Invalid:** block missing, zero or negative values. Also block a price (`value / amount`) more than 5% outside the surrounding 15m candle range. Those candles must have closed by t.
- **Suspicious:** block a change that's at least 5% **and** 10 times the coin's normal variation over the past 7 days, if price and volume don't support it. "Don't support" means the OI change exceeds the period's volume, or exceeds half of it while price moves less than 1 ATR. Also block any change larger than the period's volume, whatever its percentage size.
- **Across coins:** if at least 5 coins have extreme changes at the same reading, block OI for **all** coins, even if price and volume support the changes. This may also block OI during real crashes, but price-only signals will still work.
- **Unblocking:** require **12 clean 30m readings in a row (6 hours)**. A missing reading restarts the count, and a gap over 1 hour also triggers a block.
    - If the new level holds, accept it from then on, never retroactively.
    - If OI returns to its old level, never use the bad readings. Features that need them stay unavailable.
- **Same check everywhere:** backtests run it in time order. I won't adjust its limits using trading results or the holdout. Tests will use made-up faults similar to 15 October, not raw archive data.
- **Limit:** it can miss gradual errors, or small ones that volume could explain. It also can't prove that a confirmed level is correct.

## 1. Features

- **Timing:** each value is stored by when it became known (`known_at`), not when its candle opened. Timeframes are joined using only values already known. A 4h candle needs all four 1h candles, aligned to UTC.
- **Indicators:** EMA 20/50/200, RSI 14, MACD 12/26/9, ATR 14, and volume compared with the previous 20 bars, excluding the current one.
- **VWAP:** one version resets at 00:00 UTC. The other starts from a swing point, but isn't available until that swing is confirmed. Both are estimates from 15m typical prices.
- **Structure:** a swing needs 2 later closed bars, and is **known only after the second closes**. HH/HL/LH/LL labels and 0.5 ATR support/resistance zones use confirmed swings only.
- **Candlesticks:** engulfing, pin bar and inside bar are features only.
- **Funding:** use actual settlements and the actual time between them. Comparisons across the 24 June 2026 gap are unavailable. **The gap stays unfilled even if the archive has the missing value.**
- **Warm-up:** 600 4h bars (about 100 days). Until then, the regime is `unknown` and there are no trades.

**Look-ahead tests:** every feature, regime and signal must be registered, or the tests fail. At several cutoff times, including period boundaries, the tests will change, remove and add later candles, funding and OI. They'll also compare full-history results with results from data ending at t. **Everything at or before t must match exactly.** A deliberately cheating feature must fail these tests.

## 2. Regime

Use the latest completed 4h candle and apply these rules in order:

1. **Unknown:** required data is missing, so no trades.
2. **Chaos:** the coin's or BTC's ATR/price is at or above the 95th percentile of its previous 90 days. No trades.
3. **Trend-up:** EMA50 is above EMA200, the close is above EMA50, and EMA50 is higher than 6 bars ago. **Trend-down** is the reverse.
4. **Range:** everything else.

Altcoin longs are blocked when BTC is in trend-down, and this can be configured. I won't optimize the regime settings.

## 3. Setups

I'd start with A, B and C. I'd leave D out for now because it adds more variants to test and overlaps with C.

### Rules for every setup

- Use 1h for A. Test B and C separately on 30m and 1h. ATR uses the setup's timeframe, and short rules mirror long rules.
- Set the stop when the signal appears, and the target from the actual entry price. Exit the whole position at the target, stop or time limit.
- Targets are **1.5R or 2.5R before costs**. Results are reported after costs.
- Skip trades where:
    - the stop is less than 0.5 or more than 2.5 ATR away;
    - the expected round-trip cost is over 0.2R; or
    - the entry price opens beyond the stop.
- Check the stop distance again at the actual entry price.

| | Setup rules | Stop | Time limit | Allowed regimes | Choices to test |
|---|---|---|---|---|---|
| **A. Trend pullback** | In the last 3 closed 1h bars, at least one low is within 0.1 ATR of the anchor or below it, and no close is more than 0.5 ATR below it. Within four 15m bars of the latest 1h touch becoming known, a bullish 15m candle closes above the previous three highs. One signal per pullback, until a 1h close is at least 1 ATR above the anchor. | 0.25 ATR below the lowest low since the first touch | 24 hours | Longs: trend-up; shorts: trend-down | EMA20, EMA50 or anchored VWAP × 2 targets = **6** |
| **B. Range breakout** | The previous 24 bars form a range no more than 5 ATR wide. Price closes at least 0.1 ATR above it, with volume at least 1.5x the average of the previous 20 bars. For a retest, within 6 bars a low must come within 0.1 ATR of the range high or go below it, and that bar must close above the high. Cancel if any bar closes more than 0.5 ATR below the range high. | 0.25 ATR below the breakout or retest low | 24 setup bars | Range | Immediate or retest × 2 targets = **4 per timeframe** |
| **C. Failed breakout** | Use the latest unbroken swing low confirmed 12 bars to 5 days ago. Price goes 0.1-1.0 ATR below it, then closes back above it. Cancel if it goes deeper. | 0.25 ATR below the lowest point of the move | 24 setup bars | Range; also longs in trend-up and shorts in trend-down | Recover on the same bar or within 3 bars × 2 targets = **4 per timeframe** |

That's **22 price-only variants** across five strategies: A-1h, B-30m, B-1h, C-30m and C-1h. Each strategy is judged separately, with long and short results also shown separately.

### Funding and OI comparison

Test every variant with neither filter, funding only, OI only and both. That makes **88 planned variants**.

- **Funding:** convert rates to an 8-hour equivalent. Skip longs when the latest rate is positive and in the top 10% of the coin's previous 90 days. Skip shorts when it's negative and in the bottom 10%.
- **OI:** for B, OI must have risen over the past 4 hours. For A and C, it must have fallen.
- **Missing data:** if either input is unavailable or OI is blocked, skip only that filter and record why.
- **Fair comparison:** show results for all trades, and for signals where the inputs were available. Use the same coins and dates for each comparison.
- **Promotion:** only price-only versions can be promoted in this phase. Funding/OI versions are comparisons only. A promising one would need a new test on unused data.

## 4. Backtester

- **Timing:** use 15m bars throughout. At each time, process exits in the bar that just closed, then time exits, then new signals and entries. Both the stop and target are active from entry. **If one 15m bar reaches both, count the stop first.** If price gaps past the stop, use the worse opening price.
- **Delisting:** exits can't use later knowledge of a delisting. If trading stops during a trade, use the last traded price with extra slippage and flag the result.
- **Fees:** default to 0.05% taker on every fill, including targets. The configurable maker rate is 0.02%. These rates come from [Finder](https://www.finder.com/cryptocurrency/trading/binance-futures-fees), not Binance's official table. **Please check them against your account.** Reports will say that today's fees are applied to past trades.
- **Starting slippage formula, per fill:** `1 bp + 5% of 15m ATR (bp) + ATR (bp) × √(order value / median 15m dollar volume)`.
    - **Simulated fills:** use the worse of past conditions and the fill bar's conditions.
    - **Signals and position sizes:** use only past conditions.
    - **Order size:** no more than 5% of median 15m dollar volume over the past 24 hours.
    - **Limits:** this formula isn't calibrated, so I'll also test 2x and 3x slippage. Binance also lists `bookDepth` files that might help check it, but I haven't checked their contents.
- **Funding:** use actual settlements and the 15m opening price, because we don't store mark prices. If entry or exit is at the settlement time, charge any cost but don't credit any payment. Ignore the millisecond offset when checking this.
- **Missing June settlement:** flag affected trades. As a cautious cost, charge the larger absolute rate from the settlements on either side. **Stored data stays unchanged.**
- **Portfolio:** allow one position per coin and no more than 2.5% total open risk. If there are too many signals, choose the coins with the highest past volume, then sort by symbol. Test each strategy in its own portfolio, and also report its signals without portfolio limits.

## 5. Validation

**Dates**, assuming you approve decision 1:

| Period | Dates (UTC, end date excluded) |
|---|---|
| Warm-up | 2022-09-01 to 2023-03-01 |
| Development | 2023-03-01 to 2026-09-01 |
| Walk-forward tests | 2023-09-01 to 2026-09-01: **12 folds**, each with 6 months of training and 3 months of testing, moving forward 3 months each time |
| Holdout | 2026-09-01 to 2026-11-29 |

- **Separating periods:** remove training trades that could still be open when testing starts. Stop new entries early enough for every trade to finish inside its test period or the holdout, including delayed-entry tests.
- **Choosing variants:** for each strategy and fold, choose the variant with the best average R after costs, using training data only. It needs at least 30 training trades and a result above 0. Otherwise, **don't trade that fold, and count it as not positive**. Ties go to the earlier variant in a list fixed before testing. After walk-forward, use the same rule on the last 6 months before the holdout to choose each final variant. If none qualifies, reject the strategy.
- **Holdout lock:** normal readers reject holdout dates. Earlier data-quality work has already looked at this period, so it isn't completely unseen. But we won't use it for strategy returns or tuning.
- **Opening the holdout:** this needs your approval, committed code and fixed settings, rules and data. The attempt is recorded before any data loads, and a second run is refused. If it crashes, I'll ask you before retrying, and only if no results were shown and nothing changed. This prevents accidents, not deliberate bypassing.
- **Trial log:** save every run in a log that's only added to and kept in git, including failed and exploratory runs. Count both unique variants and reruns. Any change after seeing results counts as a new trial.
- **Uncertainty:** calculate 95% confidence ranges by resampling whole weeks, because trades that overlap across coins aren't independent. These ranges don't correct for testing many variants, so reports will show that risk separately.
- **Random entries:** run 1,000 repeatable simulations. Match the coin, fold, direction, regime and number of trades. Draw stop distances (in ATR) from the strategy's trades, and use the same exits, costs and portfolio limits. Report any simulation that can't match the trade count.
- **Buy-and-hold:** compare with BTC and an equal-weight portfolio of each month's watchlist, including fees, slippage, rebalancing and funding.

## 6. Survivorship bias

Rebuilding past watchlists **looks feasible for candles and funding**, if checks on the file contents pass.

1. Download daily candles for all candidate coins. **On the first day of each month**, choose the top 20 by median dollar volume over the previous 30 complete days. Use the existing 90-day listing-age, stablecoin and excluded-coin rules.
2. Don't use today's active status or the always-included list for the main results. Report the always-included coins separately.
3. Detect when trading stopped using actual trading activity, not whether files exist. Keep coins that later faded. Once chosen, a coin stays for the month unless past data shows it stopped trading. Check renamed coins and reused symbols. If it's unclear whether a contract is crypto, ask for a manual review instead of guessing.
4. Download 15m candles and funding **only for coins that made a monthly list**, including the history needed for warm-up. Use daily candle files for November 2026. Check whether funding is available for that month; if not, ask you before using another source. Build 30m and 1h candles from 15m data.
5. Check every checksum. Keep this data in separate research tables, and compare shared coins with our API data. Record each download's time and source, and read ZIPs in memory.

| Download size, Sep 2022 to Oct 2026 | Monthly files | Compressed size |
|---|---|---|
| Daily candles, all 906 coins | 20,049 | 34 MB |
| 15m candles, if all 906 were needed (maximum) | 20,049 | 2.13 GB |
| 15m candles, **if** 150 coins make the lists | About 7,500 or fewer | Roughly 0.8 GB or less |

- **Not included:** the table leaves out checksums, funding and November's daily files. For comparison, the two-year candle history, including warm-up, would be up to 1.57 GB.
- **Database space:** for 150 coins with full history, a rough estimate is **up to 7-8 GB**, based on the current database's average of about 330 bytes per row. D: has 196 GB free, and Docker's data is already there.
- **Checkpoint:** after step 1, I'll show you the actual coin count, unclear contracts and storage estimate. **I'll wait for your approval before the 15m download.**
- **OI is still biased:** verified OI covers only today's 21 coins. The current verifier rejects delisted coins and gets mark prices from the API. The archive also lists OI and mark-price files, but using them would be separate work. OI results will cover only those 21 coins and carry a clear bias warning.
- **If the rebuild fails:** every report will start with a survivorship-bias warning. I recommend **not promoting any setup** from a biased list.

## 7. Reports and promotion

Reports will include all these metrics by setup, regime, coin, year and walk-forward fold:

- trade count and win rate
- signal frequency: trades per week, for each strategy and overall. Weeks without
  trades count too.
- average R, and expectancy in R and as a percentage of equity, after costs
- profit factor and maximum drawdown
- longest losing streak and exposure

They'll also show long and short results, gross and net results, each type of cost, skipped trades, data warnings and cost tests. Maximum drawdown will include open positions, using 15m closing prices. Small groups will be labeled, and a profit factor with no losing trades will be shown as undefined. Markdown reports and PNG charts, including equity curves, go in `docs/`.

To pass, a price-only strategy must meet **every** rule:

| Test | Requirement |
|---|---|
| Combined walk-forward tests | Expectancy above 0 after all costs, profit factor at least 1.2, and at least 100 trades |
| Folds | Positive in at least **7 of 12**; folds without trades count as not positive |
| Random entries | Expectancy above the **95th percentile** of the 1,000 random results |
| 15-minute delay (decision 4) | Walk-forward expectancy above 0 |
| Holdout | Expectancy above 0, profit factor at least 1.0, and **at least 30 trades** |

The specific fold, random-entry and holdout limits are my proposed definitions of your rules. With fewer than 30 holdout trades, the result is **inconclusive and not approved**. If decision 1 isn't approved, we'd use 5 folds and require at least 3 to be positive. The 2x and 3x slippage tests are reported but aren't pass/fail rules. Passing only approves a setup for **paper trading**. Every rejected setup will be documented with its reason.

## Build order

After approval, create `feat/phase-2-scanner-backtester`. **After each step, run `uv run pytest` and commit only if it passes.** Required database tests must run, not be skipped.
Update and commit `docs/phase-2-progress.md` after every step.

1. OI access, live check and enforcement tests
2. Features, candle and funding readers, the holdout guard and look-ahead tests. The guard comes early so later steps can't read holdout data by accident.
3. Regime filter
4. Setup A, from data to scanner signal, using made-up test data
5. Backtester and costs, with hand-calculated examples for fees, gaps, funding and bars that hit both stop and target
6. Metrics, trial log and report, using made-up results
7. Setups B and C
8. **Past watchlists, moved earlier (decision 2):** first the daily data and your checkpoint, then the 15m and funding downloads
9. Walk-forward, baselines, funding/OI comparison and cost tests, followed by the development report
10. **Stop for your review.** If a strategy qualifies and you approve, run the holdout once (decision 3). Then write the final report.

Until step 8 is done, only made-up data will be used to check strategy performance. Real data will be used only for data, feature and signal-matching checks, **without calculating returns**. This keeps biased results from influencing the rules.

## Approval

Approving with defaults accepts all six decisions and the rules above. It doesn't approve the 15m download or opening the holdout. Each needs separate approval. Changes can be listed by decision number.
