# Phase 2, round 2 development report: H1 and H3

> **Survivorship bias:** The watchlists are rebuilt each month using only earlier volume, and include coins that later faded or were delisted. Some bias can remain: contract types come from today's records (plus the user's decisions on five contracts), fees and rules are today's, and it covers only Binance USDT perpetuals. BTC, used as a benchmark, was chosen with hindsight.

> **Warning:** **Some archive candles are unreliable.** 27 excluded entries count as missing. The full list is near the end.

> **Warning:** **Slippage isn't calibrated,** because there's no order-book data. Today's fees (0.05% taker) are applied to every year.

> **Warning:** **H2b's shorts have no stops, and exchange liquidations aren't modelled.** Its real risk could be higher than these results show.

> **Warning:** **Funding gaps aren't filled.** They affect these coins: AKE, BANK, BEAT, DEXE, ENA, H, HYPE, LAB, ONDO, RAVE, SIREN, SKYAI, TAO, VELVET, 币安人生. A position held during a gap pays a cautious extra cost and is flagged.

- **Purpose:** Round 2 walk-forward tests, before the holdout. Development results only.
- **Period:** 2023-09-01 00:00 to 2026-09-01 00:00 UTC, not including the end
- **Data as of:** 2026-09-01 00:00 UTC
- **Generated:** 2026-12-03 12:33 UTC
- **Code:** commit `5b63084b9d9e`, rules `00ef2dcc5b77`
- **Settings:** `af7ca9e0d7d4`. **Data:** `5fabf7026936`.
- **Variants tried so far:** 261, in 808 runs (0 failed or unfinished). **The more variants are tried, the more likely it is that one looks good by luck.** The 95% ranges below don't correct for this.

- **Approved plan:** [phase-2-round-2-plan.md](phase-2-round-2-plan.md), commit `285d99df84d9`, SHA-256 `2b58dd949d8a`. It was committed by itself, before any round 2 code.
- **Approved grouped random comparison:** [phase-2-round-2-grouped-matching-draft.md](phase-2-round-2-grouped-matching-draft.md), commit `8800b9fb60df`, SHA-256 `ddbd53a0eff4`. Its decisions were committed by themselves, before the H2 run and before any of its code.
- **The variant count above** also includes test procedures, such as random entries and buy-and-hold. The next section has the number of rule variants.

## Result

**No edge found. No strategy passed every development test, so none can use the holdout or paper trading.** No strategy backtests have been run on the holdout. Some data from those dates was used for data-quality checks and early watchlist work.

**H2a and H2b aren't in this run.** They had their one approved run earlier, under the H2-only note, and both were rejected. Their report is [phase-2-round-2-report.md](phase-2-round-2-report.md). They don't run again. **The pass limits still allow for four strategies.** H1 and H3 use the grouped random comparison, which passed its calibration on made-up data before this run.

> **On made-up data without an edge, the waves cases were 1 below their limits:** H1 and H3 combined had 13 of 800 passes for both tests (stop at 14) and 50 bootstrap passes (stop at 51), and H3 alone had 8 of 400 (stop at 9). They passed under the limits set before the calibration, so nothing was changed. **If signals come in waves, the random test may pass by luck more often than 1%, so a pass here needs the holdout or paper trading before it means anything.**

| Strategy | Decision | Folds traded | Result after costs | Failed tests |
|---|---|---|---|---|
| H1 | **Rejected** | 6 of 12 | 262 trades, -0.124R each | 9 |
| H3 | **Rejected** | 11 of 12 | 322 trades, -0.022R each | 9 |

**Rule variants: 176 before round 2, and 196 now.** With that many, some can look good just by luck, and these tests don't fully correct for it. **These dates aren't fresh:** round 1 used them, and round 2's ideas came after seeing its results.

Only training results choose a variant. If none qualifies, that fold isn't traded and counts as not positive. Variants that weren't chosen never run on test periods.

### H1 and H3: pass rules

Every rule must pass.

| Rule | H1 | H3 |
|---|---|---|
| Expectancy above 0 after all costs | **Fail**: -0.124R | **Fail**: -0.022R |
| Profit factor of at least 1.2 | **Fail**: 0.62 | **Fail**: 0.95 |
| Enough trades (H1: 100, H3: 60) | Pass: 262 | Pass: 322 |
| Positive in at least 7 of 12 folds, each with at least 3 trades | **Fail**: 1 of 12 | **Fail**: 5 of 12 |
| Random entries: p at most 0.01 | **Fail**: p = 0.6973 | **Fail**: p = 0.8911 |
| Better than its matched random trades: 5th bootstrap percentile above 0 | **Fail**: -0.118R | **Fail**: -0.203R |
| Expectancy above 0 with entry 15 minutes later | **Fail**: -0.117R | **Fail**: -0.047R |
| Expectancy above 0 with 2x slippage | **Fail**: -0.141R | **Fail**: -0.048R |
| Average above 0 without its best coin | **Fail**: -0.141R without 1000PEPEUSDT | **Fail**: -0.045R without XRPUSDT |
| Average above 0 without its best test period | **Fail**: -0.141R without 4: 2024-06 to 2024-08 | **Fail**: -0.069R without 2: 2023-12 to 2024-02 |
| A final variant qualifies using the last 6 months before the holdout | Pass: 5%-72h-top10 | Pass: 60bar-5atr-top10 |

### Compared with buy and hold

The same period, fees, slippage and funding. The baselines were run again and match the corrected round 1 results exactly. Costs and funding are in dollars, starting from $10,000. H1 and H3 risk only 0.5% per trade, so **their total returns can't be compared directly**. The strategies' own costs are below.

|  | Total return | Max drawdown | Sharpe ratio | Fees and slippage ($) | Funding ($) |
|---|---|---|---|---|---|
| BTC | +142.5% | 54.6% | 0.86 | 32 | -5,447 |
| Each month's watchlist, equal amounts | -25.4% | 82.4% | 0.24 | 433 | -816 |
| H1 | -15.2% | 16.4% | -1.32 | - | - |
| H3 | -4.7% | 20.0% | -0.17 | - | - |

## Chosen variants

To qualify in training, H1 needs at least 30 trades and H3 needs at least 20, both with an average above 0. **The final row wasn't used for any of these test results.**

| Test period | H1 | H3 |
|---|---|---|
| 1: 2023-09 to 2023-11 | 10%-72h-top20 | 120bar-5atr-top10 |
| 2: 2023-12 to 2024-02 | 10%-24h-top20 | 120bar-5atr-top10 |
| 3: 2024-03 to 2024-05 | not traded | 60bar-5atr-top10 |
| 4: 2024-06 to 2024-08 | 10%-72h-top10 | 120bar-5atr-top10 |
| 5: 2024-09 to 2024-11 | 5%-24h-top10 | 60bar-3atr-top10 |
| 6: 2024-12 to 2025-02 | 10%-72h-top20 | 60bar-3atr-top10 |
| 7: 2025-03 to 2025-05 | not traded | not traded |
| 8: 2025-06 to 2025-08 | not traded | 120bar-3atr-top10 |
| 9: 2025-09 to 2025-11 | 10%-72h-top10 | 120bar-5atr-top10 |
| 10: 2025-12 to 2026-02 | not traded | 60bar-3atr-top10 |
| 11: 2026-03 to 2026-05 | not traded | 60bar-3atr-top10 |
| 12: 2026-06 to 2026-08 | not traded | 120bar-3atr-top10 |
| **Final (Mar-Aug 2026)** | 5%-72h-top10 | 60bar-5atr-top10 |

## Calibration of the random tests on made-up data

Before H1 and H3 ran on real data, their tests ran on made-up markets without an edge: 400 for each case, with signals that are separate, clustered (2-3 coins at once), nearby (delayed by up to 20 hours) or in waves (three clusters 24-72 hours apart). Each number is how many markets passed, so luck alone. Limits: 9 for the random test and for both, and 28 for the bootstrap, or 14, 51 and 14 for H1 and H3 combined. **No limit was reached.** The first calibration, before trades were grouped, stopped at H3 clustered with 9 passes for both, and H1 clustered had 8.

| Case | Random test | Bootstrap | Both |
|---|---|---|---|
| H1 separate | 4 | 20 | 4 |
| H1 clustered | 1 | 16 | 1 |
| H1 nearby | 1 | 17 | 1 |
| H1 waves | 5 | 24 | 5 |
| H3 separate | 4 | 15 | 4 |
| H3 clustered | 4 | 16 | 4 |
| H3 nearby | 2 | 16 | 2 |
| H3 waves | 8 | 26 | 8 |

| H1 + H3 combined | Random test | Bootstrap | Both |
|---|---|---|---|
| Separate | 8 | 35 | 8 |
| Clustered | 5 | 32 | 5 |
| Nearby | 3 | 33 | 3 |
| Waves | 13 | 50 | 13 |

> **On made-up data without an edge, the waves cases were 1 below their limits:** H1 and H3 combined had 13 of 800 passes for both tests (stop at 14) and 50 bootstrap passes (stop at 51), and H3 alone had 8 of 400 (stop at 9). They passed under the limits set before the calibration, so nothing was changed. **If signals come in waves, the random test may pass by luck more often than 1%, so a pass here needs the holdout or paper trading before it means anything.**

Made-up markets have one regime and always-allowed coins, and each case used one fixed variant. So regime matching, coin-list changes and choosing variants weren't tested.

## H1 and H3: before costs, costs and after costs

Average R per trade: `net = gross - slippage - fees + funding`. **This check passes:** the largest difference is 1.4e-17R. Negative funding means paid. Weeks without trades count too. Each strategy has its own portfolio, so running both in one would give fewer trades than the total.

| Strategy | Trades | Per week | Gross | Slippage | Fees | Funding | Net |
|---|---|---|---|---|---|---|---|
| H1 | 262 | 1.67 | -0.099R | 0.017R | 0.014R | +0.007R | -0.124R |
| H3 | 322 | 2.06 | +0.017R | 0.026R | 0.013R | +0.000R | -0.022R |
| **Both** | **584** | **3.73** | - | - | - | - | - |

### H1 and H3: training results for every variant

> **These are training results, not evidence of an edge.** Windows overlap, variants share trades and positions, and the best variant is chosen from these results. Each value is the average of 13 windows: one for each test period, and one for the final choice. The trial log has every window.

| Strategy | Variant | Trades in each window | Gross | Slippage | Fees | Funding | Net | Windows above 0 |
|---|---|---|---|---|---|---|---|---|
| H1 | 5%-24h-top10 | 16 to 68 | -0.039R | 0.015R | 0.016R | +0.005R | -0.066R | 5 of 13 |
| H1 | 5%-24h-top20 | 27 to 102 | -0.047R | 0.016R | 0.014R | +0.005R | -0.072R | 4 of 13 |
| H1 | 5%-72h-top10 | 16 to 54 | -0.053R | 0.017R | 0.016R | +0.012R | -0.074R | 5 of 13 |
| H1 | 5%-72h-top20 | 26 to 75 | -0.064R | 0.019R | 0.014R | +0.014R | -0.084R | 4 of 13 |
| H1 | 10%-24h-top10 | 43 to 96 | -0.027R | 0.016R | 0.016R | +0.004R | -0.055R | 3 of 13 |
| H1 | 10%-24h-top20 | 67 to 150 | -0.013R | 0.017R | 0.015R | +0.005R | -0.039R | 3 of 13 |
| H1 | 10%-72h-top10 | 39 to 72 | -0.029R | 0.018R | 0.016R | +0.013R | -0.051R | 6 of 13 |
| H1 | 10%-72h-top20 | 60 to 103 | -0.014R | 0.019R | 0.015R | +0.012R | -0.036R | 6 of 13 |
| H3 | 60bar-3atr-top10 | 58 to 81 | +0.134R | 0.031R | 0.015R | -0.000R | +0.087R | 8 of 13 |
| H3 | 60bar-5atr-top10 | 42 to 52 | +0.069R | 0.020R | 0.009R | -0.003R | +0.037R | 8 of 13 |
| H3 | 120bar-3atr-top10 | 43 to 59 | +0.108R | 0.031R | 0.015R | +0.001R | +0.064R | 10 of 13 |
| H3 | 120bar-5atr-top10 | 32 to 41 | +0.080R | 0.020R | 0.009R | +0.004R | +0.054R | 6 of 13 |

If H1's idea is right, 5% should usually do better than 10% before costs. This isn't a pass rule.

### H1 and H3: random entries

Trades whose signals are less than 24 hours after a group's first signal, in the same fold, form a group. **Every trade in a group moves by the same amount of time**, in 4h steps, so trades that happen together stay together. Each random trade has the same coin, fold, direction, regime, size, stop distance and exits as its real trade. **Every simulation has exactly the same number of trades.** If fewer than 30 shifts were possible, any allowed regime was used for the whole group. If there were still too few, the group is unmatched and the strategy fails both tests. The excess is each trade's R minus the average of its random trades.

| Strategy | Strategy | Random median | Random 99th percentile | p | Excess: 5th bootstrap percentile |
|---|---|---|---|---|---|
| H1 | -0.124R | -0.098R | +0.036R | 0.6973 | -0.118R |
| H3 | -0.022R | +0.056R | +0.230R | 0.8911 | -0.203R |

| Strategy | Groups | Trades per group | Largest group | Trades in groups of two or more | Fewest possible shifts | Groups that needed any regime | Unmatched groups |
|---|---|---|---|---|---|---|---|
| H1 | 135 | 1.94 | 4 | 204 | 32 | 33 | 0 |
| H3 | 218 | 1.48 | 4 | 186 | 30 | 18 | 0 |

### H1 and H3: delay, slippage and portfolio tests

Entry 15 minutes later and 2x slippage are pass rules. The others are only shown. Higher slippage changes fills, but not whether the cost limit allows an entry.

| Strategy | Test | Trades | Per week | Expectancy | Profit factor | Max drawdown |
|---|---|---|---|---|---|---|
| H1 | Normal | 262 | 1.67 | -0.124R | 0.62 | 16.4% |
| H1 | Entry 15 minutes later | 260 | 1.66 | -0.117R | 0.63 | 15.4% |
| H1 | 2x slippage | 262 | 1.67 | -0.141R | 0.58 | 18.2% |
| H1 | 3x slippage | 262 | 1.67 | -0.159R | 0.54 | 19.9% |
| H1 | Without portfolio limits | 444 | 2.84 | -0.163R | 0.54 | 37.6% |
| H3 | Normal | 322 | 2.06 | -0.022R | 0.95 | 20.0% |
| H3 | Entry 15 minutes later | 319 | 2.04 | -0.047R | 0.90 | 19.8% |
| H3 | 2x slippage | 322 | 2.06 | -0.048R | 0.90 | 21.4% |
| H3 | 3x slippage | 322 | 2.06 | -0.074R | 0.85 | 22.9% |
| H3 | Without portfolio limits | 1198 | 7.65 | -0.012R | 0.97 | 49.5% |

### H1 and H3: the coins that mattered most

Total net R, up or down. Every coin is in the detailed tables below.

| Strategy | Coin | Coin's total | Strategy's total |
|---|---|---|---|
| H1 | XRPUSDT | -8.42R | -32.46R |
| H1 | DOGEUSDT | -6.06R | -32.46R |
| H1 | SUIUSDT | -5.63R | -32.46R |
| H1 | ETHUSDT | -4.34R | -32.46R |
| H1 | SOLUSDT | -3.48R | -32.46R |
| H3 | XRPUSDT | +6.20R | -7.15R |
| H3 | WIFUSDT | -6.06R | -7.15R |
| H3 | SOLUSDT | +4.91R | -7.15R |
| H3 | LINKUSDT | -3.93R | -7.15R |
| H3 | 1000PEPEUSDT | -3.46R | -7.15R |

### H1 and H3: the worst fills and trades

Averages can hide a bad fill, so this shows the extremes. 50% is the safety limit for slippage. The equity drop is the largest in one 15m candle.

| Strategy | Test | Highest slippage in one fill | Worst trade | Largest equity drop ($) |
|---|---|---|---|---|
| H1 | Normal | 0.60% | -1.124R | 54 |
| H1 | Entry 15 minutes later | 0.47% | -1.124R | 56 |
| H1 | 2x slippage | 1.20% | -1.195R | 53 |
| H1 | 3x slippage | 1.79% | -1.287R | 52 |
| H1 | Without portfolio limits | 0.70% | -1.124R | 227 |
| H1 | Training | 2.60% | - | - |
| H1 | Random entries | 3.35% | - | - |
| H3 | Normal | 3.30% | -1.127R | 136 |
| H3 | Entry 15 minutes later | 3.30% | -1.122R | 142 |
| H3 | 2x slippage | 6.60% | -1.224R | 145 |
| H3 | 3x slippage | 9.90% | -1.321R | 154 |
| H3 | Without portfolio limits | 3.30% | -1.160R | 708 |
| H3 | Training | 3.30% | - | - |
| H3 | Random entries | 3.30% | - | - |

| Strategy | Coin | Direction | Entered | Closed | Reason | Gross | Net | Highest slippage |
|---|---|---|---|---|---|---|---|---|
| H1 | BTCUSDT | long | 2025-09-21 00:00 | 2025-09-22 06:15 | stop | -0.993R | -1.124R | 0.12% |
| H1 | ARBUSDT | long | 2023-10-09 08:00 | 2023-10-09 10:00 | stop | -0.992R | -1.104R | 0.47% |
| H1 | SOLUSDT | long | 2023-09-09 00:00 | 2023-09-10 04:30 | stop | -0.995R | -1.087R | 0.44% |
| H3 | BTCUSDT | long | 2024-12-05 04:00 | 2024-12-05 22:30 | stop | -0.990R | -1.127R | 0.48% |
| H3 | ETHUSDT | long | 2024-05-27 16:00 | 2024-06-07 18:15 | stop | -0.996R | -1.082R | 0.27% |
| H3 | BTCUSDT | long | 2024-01-02 04:00 | 2024-01-03 12:15 | stop | -0.974R | -1.076R | 0.44% |

> **The 95% ranges for H1 and H3 resample whole weeks, as in round 1.** They aren't the bootstrap used in the pass rules.

## How clustered were the real signals?

> **Added after the run, at the user's request, to help interpret it. It changes no result, rule or limit.** It describes the walk-forward test trades saved by the run (`phase-2-round-2-h1-h3-trades.csv`), and the same measures for made-up trades from the calibration (the first 40 of its 400 markets per case, made exactly as in the calibration). It was made by `scripts/describe_round2_clustering.py`.

"Near" means another coin's trade signalled less than 1 or 3 days before or after. Groups are the random comparison's 24-hour groups. The calibration's waves cases were the closest to their limits, so **if the real trades look more like waves than the made-up ones, the random test may have passed by luck more often than 1%.** Comparing these shares with the made-up cases is rough: made-up markets have only six coins and fixed signal counts, and real trades also depend on portfolio limits.

| Trades | Count | Near: 1 day | Near: 3 days | Same direction: 3 days | In groups of 2+ | Average group |
|---|---|---|---|---|---|---|
| **H1, real** | 262 | 80% | 93% | 89% | 78% | 1.94 |
| **H3, real** | 322 | 60% | 93% | 81% | 58% | 1.48 |
| H1 separate (made-up average) | 169 | 21% | 53% | 31% | 20% | 1.12 |
| H1 clustered (made-up average) | 202 | 98% | 100% | 99% | 98% | 2.45 |
| H1 nearby (made-up average) | 202 | 98% | 100% | 98% | 97% | 2.41 |
| H1 waves (made-up average) | 156 | 88% | 100% | 100% | 88% | 2.06 |
| H3 separate (made-up average) | 113 | 14% | 40% | 22% | 14% | 1.07 |
| H3 clustered (made-up average) | 135 | 98% | 99% | 98% | 98% | 2.42 |
| H3 nearby (made-up average) | 136 | 98% | 99% | 98% | 97% | 2.41 |
| H3 waves (made-up average) | 103 | 88% | 99% | 99% | 88% | 2.06 |

## Data sources

| Data | Source | First | Last |
|---|---|---|---|
| 15m candles (30m, 1h and 4h are built from them) | data.binance.vision monthly klines | 2022-11-01 00:00 | 2026-08-31 23:45 |
| Funding settlements | data.binance.vision monthly fundingRate | 2022-11-01 00:00 | 2026-08-31 20:00 |

## Results

All results are after fees, slippage and funding, unless marked as gross.

|  | Trades | Per week | Win rate | Expectancy (R) | 95% range (R) | Expectancy (% of equity) | Profit factor |
|---|---|---|---|---|---|---|---|
| H1, walk-forward | 262 | 1.67 | 43.5% | -0.124 | -0.23 to -0.02 | -0.062% | 0.62 |
| H3, walk-forward | 322 | 2.06 | 32.0% | -0.022 | -0.19 to +0.17 | -0.011% | 0.95 |

|  | Gross R | Slippage (R) | Fees (R) | Funding (R) | Max drawdown | Longest losing streak | Exposure |
|---|---|---|---|---|---|---|---|
| H1, walk-forward | -0.099 | 0.017 | 0.014 | +0.007 | 16.4% | 12 | 22.0% |
| H3, walk-forward | +0.017 | 0.026 | 0.013 | +0.000 | 20.0% | 14 | 69.9% |

## Signal frequency

The period is 156.6 weeks long. **Weeks without trades count too.** These are trades taken, so signals skipped by the cost or portfolio rules don't count. Each strategy has its own portfolio, so running them all in one portfolio would give fewer trades than the total.

| Strategy | Trades | Trades per week |
|---|---|---|
| H1, walk-forward | 262 | 1.67 |
| H3, walk-forward | 322 | 2.06 |
| **All strategies** | **584** | **3.73** |

## H1, walk-forward

![Equity and drawdown for H1, walk-forward](phase-2-round-2-h1-h3-report-charts/h1-walk-forward.png)

### Direction

|  | Trades | Per week | Win rate | Expectancy (R) | 95% range (R) | Expectancy (% of equity) | Profit factor |
|---|---|---|---|---|---|---|---|
| long | 121 | 0.77 | 43.8% | -0.123 | -0.30 to +0.06 | -0.062% | 0.64 |
| short | 141 | 0.90 | 43.3% | -0.124 | -0.27 to +0.01 | -0.062% | 0.60 |

|  | Gross R | Slippage (R) | Fees (R) | Funding (R) | Max drawdown | Longest losing streak | Exposure |
|---|---|---|---|---|---|---|---|
| long | -0.095 | 0.017 | 0.015 | +0.004 | 9.0% | 9 | 14.4% |
| short | -0.102 | 0.018 | 0.013 | +0.009 | 10.0% | 9 | 8.2% |

### Regime at the signal

|  | Trades | Per week | Win rate | Expectancy (R) | 95% range (R) | Expectancy (% of equity) | Profit factor |
|---|---|---|---|---|---|---|---|
| RANGE | 87 | 0.56 | 37.9% | -0.176 | -0.32 to -0.04 | -0.088% | 0.46 |
| TREND_DOWN | 51 | 0.33 | 43.1% | -0.113 | -0.33 to +0.16 | -0.056% | 0.69 |
| TREND_UP | 124 | 0.79 | 47.6% | -0.092 | -0.25 to +0.05 | -0.046% | 0.71 |

|  | Gross R | Slippage (R) | Fees (R) | Funding (R) | Max drawdown | Longest losing streak | Exposure |
|---|---|---|---|---|---|---|---|
| RANGE | -0.150 | 0.016 | 0.014 | +0.004 | 8.1% | 7 | 12.0% |
| TREND_DOWN | -0.077 | 0.020 | 0.015 | -0.001 | 3.4% | 6 | 8.2% |
| TREND_UP | -0.072 | 0.018 | 0.013 | +0.012 | 7.2% | 6 | 9.4% |

### Coin

|  | Trades | Per week | Win rate | Expectancy (R) | 95% range (R) | Expectancy (% of equity) | Profit factor |
|---|---|---|---|---|---|---|---|
| 1000BONKUSDT (small sample) | 1 | 0.01 | 100.0% | +0.555 | - | +0.278% | undefined |
| 1000PEPEUSDT (small sample) | 19 | 0.12 | 47.4% | +0.090 | -0.31 to +0.61 | +0.045% | 1.36 |
| 1000SHIBUSDT (small sample) | 2 | 0.01 | 0.0% | -0.362 | -0.42 to -0.31 | -0.181% | 0.00 |
| ADAUSDT (small sample) | 7 | 0.04 | 57.1% | +0.068 | -0.46 to +0.60 | +0.034% | 1.36 |
| ARBUSDT (small sample) | 7 | 0.04 | 71.4% | -0.150 | -0.57 to +0.18 | -0.075% | 0.38 |
| AVAXUSDT (small sample) | 7 | 0.04 | 28.6% | -0.167 | -0.81 to +0.41 | -0.084% | 0.53 |
| BCHUSDT (small sample) | 3 | 0.02 | 66.7% | +0.135 | +0.11 to +0.19 | +0.068% | 2.10 |
| BLURUSDT (small sample) | 5 | 0.03 | 60.0% | +0.208 | +0.00 to +0.80 | +0.104% | 4.24 |
| BLZUSDT (small sample) | 1 | 0.01 | 0.0% | -1.028 | - | -0.514% | 0.00 |
| BNBUSDT (small sample) | 27 | 0.17 | 48.1% | +0.029 | -0.19 to +0.24 | +0.014% | 1.13 |
| BTCUSDT | 30 | 0.19 | 60.0% | +0.049 | -0.20 to +0.27 | +0.025% | 1.22 |
| DOGEUSDT (small sample) | 10 | 0.06 | 20.0% | -0.606 | -0.91 to -0.28 | -0.303% | 0.02 |
| DOTUSDT (small sample) | 3 | 0.02 | 100.0% | +0.489 | +0.26 to +0.94 | +0.244% | undefined |
| DYDXUSDT (small sample) | 4 | 0.03 | 50.0% | +0.097 | -0.17 to +0.26 | +0.048% | 2.18 |
| ENAUSDT (small sample) | 2 | 0.01 | 0.0% | -0.740 | -1.01 to -0.47 | -0.370% | 0.00 |
| ENSUSDT (small sample) | 1 | 0.01 | 100.0% | +0.601 | - | +0.300% | undefined |
| ETCUSDT (small sample) | 2 | 0.01 | 50.0% | +0.048 | -0.27 to +0.36 | +0.024% | 1.36 |
| ETHUSDT (small sample) | 17 | 0.11 | 41.2% | -0.255 | -0.49 to -0.02 | -0.128% | 0.28 |
| FILUSDT (small sample) | 1 | 0.01 | 0.0% | -0.324 | - | -0.162% | 0.00 |
| GALAUSDT (small sample) | 4 | 0.03 | 50.0% | -0.076 | -1.01 to +0.57 | -0.038% | 0.75 |
| HBARUSDT (small sample) | 1 | 0.01 | 100.0% | +0.431 | - | +0.215% | undefined |
| INJUSDT (small sample) | 3 | 0.02 | 66.7% | +0.039 | -0.68 to +0.41 | +0.019% | 1.17 |
| LINKUSDT (small sample) | 10 | 0.06 | 60.0% | +0.058 | -0.43 to +0.50 | +0.029% | 1.19 |
| LTCUSDT (small sample) | 5 | 0.03 | 40.0% | -0.038 | -0.69 to +0.76 | -0.019% | 0.89 |
| MATICUSDT (small sample) | 6 | 0.04 | 16.7% | -0.238 | -0.54 to +0.19 | -0.119% | 0.24 |
| NEARUSDT (small sample) | 4 | 0.03 | 0.0% | -0.679 | -1.03 to -0.33 | -0.339% | 0.00 |
| OPUSDT (small sample) | 2 | 0.01 | 50.0% | -0.147 | -0.48 to +0.19 | -0.074% | 0.39 |
| ORDIUSDT (small sample) | 2 | 0.01 | 0.0% | -0.567 | -1.02 to -0.11 | -0.283% | 0.00 |
| PEOPLEUSDT (small sample) | 1 | 0.01 | 100.0% | +0.716 | - | +0.358% | undefined |
| PERPUSDT (small sample) | 1 | 0.01 | 100.0% | +0.712 | - | +0.356% | undefined |
| REEFUSDT (small sample) | 2 | 0.01 | 50.0% | -0.344 | -1.05 to +0.37 | -0.172% | 0.35 |
| RUNEUSDT (small sample) | 1 | 0.01 | 100.0% | +0.226 | - | +0.113% | undefined |
| SEIUSDT (small sample) | 2 | 0.01 | 0.0% | -0.544 | -0.75 to -0.33 | -0.272% | 0.00 |
| SOLUSDT (small sample) | 26 | 0.17 | 38.5% | -0.134 | -0.45 to +0.18 | -0.067% | 0.66 |
| STMXUSDT (small sample) | 1 | 0.01 | 0.0% | -1.018 | - | -0.509% | 0.00 |
| STORJUSDT (small sample) | 1 | 0.01 | 0.0% | -0.168 | - | -0.084% | 0.00 |
| SUIUSDT (small sample) | 11 | 0.07 | 18.2% | -0.512 | -0.87 to -0.12 | -0.256% | 0.07 |
| TIAUSDT (small sample) | 1 | 0.01 | 0.0% | -0.383 | - | -0.192% | 0.00 |
| TRBUSDT (small sample) | 6 | 0.04 | 50.0% | -0.097 | -0.58 to +0.34 | -0.048% | 0.64 |
| UXLINKUSDT (small sample) | 1 | 0.01 | 0.0% | -0.516 | - | -0.258% | 0.00 |
| WIFUSDT (small sample) | 2 | 0.01 | 100.0% | +0.213 | +0.13 to +0.29 | +0.107% | undefined |
| WLDUSDT (small sample) | 4 | 0.03 | 50.0% | -0.047 | -0.65 to +0.26 | -0.024% | 0.73 |
| XLMUSDT (small sample) | 1 | 0.01 | 0.0% | -0.490 | - | -0.245% | 0.00 |
| XRPUSDT (small sample) | 14 | 0.09 | 14.3% | -0.602 | -0.86 to -0.29 | -0.301% | 0.09 |
| ZECUSDT (small sample) | 1 | 0.01 | 100.0% | +0.247 | - | +0.124% | undefined |

|  | Gross R | Slippage (R) | Fees (R) | Funding (R) | Max drawdown | Longest losing streak | Exposure |
|---|---|---|---|---|---|---|---|
| 1000BONKUSDT (small sample) | +0.550 | 0.015 | 0.008 | +0.029 | 0.3% | 0 | 0.3% |
| 1000PEPEUSDT (small sample) | +0.112 | 0.013 | 0.009 | +0.000 | 1.2% | 4 | 4.5% |
| 1000SHIBUSDT (small sample) | -0.355 | 0.010 | 0.006 | +0.009 | 0.6% | 2 | 0.5% |
| ADAUSDT (small sample) | +0.091 | 0.016 | 0.012 | +0.004 | 1.1% | 2 | 1.0% |
| ARBUSDT (small sample) | -0.119 | 0.025 | 0.013 | +0.008 | 0.7% | 1 | 0.9% |
| AVAXUSDT (small sample) | -0.142 | 0.018 | 0.009 | +0.002 | 1.3% | 3 | 1.0% |
| BCHUSDT (small sample) | +0.166 | 0.016 | 0.015 | -0.000 | 0.4% | 1 | 0.8% |
| BLURUSDT (small sample) | +0.225 | 0.011 | 0.008 | +0.002 | 0.3% | 1 | 0.5% |
| BLZUSDT (small sample) | -0.996 | 0.031 | 0.006 | +0.004 | 0.6% | 1 | 0.1% |
| BNBUSDT (small sample) | +0.056 | 0.019 | 0.022 | +0.013 | 1.6% | 5 | 4.0% |
| BTCUSDT | +0.087 | 0.018 | 0.024 | +0.005 | 1.1% | 2 | 5.5% |
| DOGEUSDT (small sample) | -0.574 | 0.019 | 0.014 | +0.000 | 3.0% | 6 | 1.6% |
| DOTUSDT (small sample) | +0.509 | 0.014 | 0.009 | +0.003 | 0.2% | 0 | 0.3% |
| DYDXUSDT (small sample) | +0.115 | 0.015 | 0.009 | +0.006 | 0.4% | 2 | 0.4% |
| ENAUSDT (small sample) | -0.737 | 0.014 | 0.007 | +0.018 | 0.8% | 2 | 0.3% |
| ENSUSDT (small sample) | +0.615 | 0.013 | 0.009 | +0.008 | 0.1% | 0 | 0.1% |
| ETCUSDT (small sample) | +0.070 | 0.018 | 0.014 | +0.011 | 0.3% | 1 | 0.2% |
| ETHUSDT (small sample) | -0.229 | 0.014 | 0.018 | +0.006 | 2.5% | 3 | 3.0% |
| FILUSDT (small sample) | -0.305 | 0.017 | 0.008 | +0.006 | 0.3% | 1 | 0.1% |
| GALAUSDT (small sample) | -0.062 | 0.016 | 0.008 | +0.010 | 1.0% | 1 | 0.4% |
| HBARUSDT (small sample) | +0.453 | 0.012 | 0.008 | -0.003 | 0.2% | 0 | 0.3% |
| INJUSDT (small sample) | +0.056 | 0.015 | 0.009 | +0.006 | 0.5% | 1 | 0.3% |
| LINKUSDT (small sample) | +0.089 | 0.016 | 0.013 | -0.002 | 1.1% | 2 | 2.1% |
| LTCUSDT (small sample) | -0.006 | 0.022 | 0.017 | +0.007 | 1.1% | 3 | 0.8% |
| MATICUSDT (small sample) | -0.214 | 0.017 | 0.012 | +0.004 | 1.2% | 5 | 0.7% |
| NEARUSDT (small sample) | -0.653 | 0.017 | 0.009 | -0.000 | 1.5% | 4 | 1.0% |
| OPUSDT (small sample) | -0.123 | 0.015 | 0.012 | +0.003 | 0.7% | 1 | 0.4% |
| ORDIUSDT (small sample) | -0.556 | 0.015 | 0.007 | +0.011 | 0.6% | 2 | 0.5% |
| PEOPLEUSDT (small sample) | +0.749 | 0.023 | 0.007 | -0.002 | 0.4% | 0 | 0.3% |
| PERPUSDT (small sample) | +0.725 | 0.027 | 0.012 | +0.027 | 0.6% | 0 | 0.3% |
| REEFUSDT (small sample) | -0.342 | 0.039 | 0.005 | +0.042 | 0.8% | 1 | 0.1% |
| RUNEUSDT (small sample) | +0.265 | 0.031 | 0.010 | +0.002 | 0.3% | 0 | 0.1% |
| SEIUSDT (small sample) | -0.521 | 0.018 | 0.007 | +0.001 | 0.9% | 2 | 0.2% |
| SOLUSDT (small sample) | -0.109 | 0.017 | 0.013 | +0.005 | 3.3% | 6 | 3.8% |
| STMXUSDT (small sample) | -0.993 | 0.034 | 0.012 | +0.021 | 0.6% | 1 | 0.2% |
| STORJUSDT (small sample) | -0.155 | 0.008 | 0.007 | +0.002 | 0.2% | 1 | 0.3% |
| SUIUSDT (small sample) | -0.489 | 0.017 | 0.009 | +0.003 | 2.7% | 4 | 1.5% |
| TIAUSDT (small sample) | -0.358 | 0.014 | 0.011 | -0.000 | 0.3% | 1 | 0.1% |
| TRBUSDT (small sample) | -0.115 | 0.025 | 0.008 | +0.052 | 1.2% | 3 | 0.9% |
| UXLINKUSDT (small sample) | -0.548 | 0.008 | 0.006 | +0.045 | 0.3% | 1 | 0.3% |
| WIFUSDT (small sample) | +0.245 | 0.017 | 0.009 | -0.005 | 0.7% | 0 | 0.4% |
| WLDUSDT (small sample) | -0.031 | 0.012 | 0.007 | +0.003 | 0.4% | 1 | 0.4% |
| XLMUSDT (small sample) | -0.481 | 0.012 | 0.005 | +0.008 | 0.4% | 1 | 0.3% |
| XRPUSDT (small sample) | -0.569 | 0.021 | 0.017 | +0.006 | 4.0% | 7 | 2.1% |
| ZECUSDT (small sample) | +0.210 | 0.013 | 0.005 | +0.055 | 0.5% | 0 | 0.3% |

*Small sample means under 30 trades. Don't draw conclusions from it.*

### Year of entry

|  | Trades | Per week | Win rate | Expectancy (R) | 95% range (R) | Expectancy (% of equity) | Profit factor |
|---|---|---|---|---|---|---|---|
| 2023 | 111 | 0.71 | 50.5% | -0.064 | -0.23 to +0.09 | -0.032% | 0.78 |
| 2024 | 108 | 0.69 | 40.7% | -0.139 | -0.30 to +0.04 | -0.069% | 0.56 |
| 2025 | 43 | 0.27 | 32.6% | -0.242 | -0.54 to +0.08 | -0.121% | 0.46 |

|  | Gross R | Slippage (R) | Fees (R) | Funding (R) | Max drawdown | Longest losing streak | Exposure |
|---|---|---|---|---|---|---|---|
| 2023 | -0.039 | 0.019 | 0.015 | +0.009 | 6.3% | 7 | 8.0% |
| 2024 | -0.115 | 0.017 | 0.013 | +0.006 | 8.0% | 12 | 8.3% |
| 2025 | -0.213 | 0.016 | 0.014 | +0.001 | 5.2% | 7 | 5.7% |

### Walk-forward fold

|  | Trades | Per week | Win rate | Expectancy (R) | 95% range (R) | Expectancy (% of equity) | Profit factor |
|---|---|---|---|---|---|---|---|
| 1: 2023-09 to 2023-11 | 49 | 3.77 | 51.0% | -0.110 | -0.40 to +0.21 | -0.055% | 0.72 |
| 2: 2023-12 to 2024-02 | 91 | 7.00 | 46.2% | -0.080 | -0.23 to +0.04 | -0.040% | 0.69 |
| 3: 2024-03 to 2024-05 (small sample) | 0 | 0.00 | - | - | - | - | - |
| 4: 2024-06 to 2024-08 (small sample) | 19 | 1.45 | 47.4% | +0.099 | -0.42 to +0.92 | +0.050% | 1.45 |
| 5: 2024-09 to 2024-11 | 38 | 2.92 | 52.6% | -0.037 | -0.29 to +0.25 | -0.019% | 0.83 |
| 6: 2024-12 to 2025-02 | 36 | 2.80 | 25.0% | -0.304 | -0.45 to -0.06 | -0.152% | 0.25 |
| 7: 2025-03 to 2025-05 (small sample) | 0 | 0.00 | - | - | - | - | - |
| 8: 2025-06 to 2025-08 (small sample) | 0 | 0.00 | - | - | - | - | - |
| 9: 2025-09 to 2025-11 (small sample) | 29 | 2.23 | 31.0% | -0.320 | -0.62 to +0.06 | -0.160% | 0.40 |
| 10: 2025-12 to 2026-02 (small sample) | 0 | 0.00 | - | - | - | - | - |
| 11: 2026-03 to 2026-05 (small sample) | 0 | 0.00 | - | - | - | - | - |
| 12: 2026-06 to 2026-08 (small sample) | 0 | 0.00 | - | - | - | - | - |

|  | Gross R | Slippage (R) | Fees (R) | Funding (R) | Max drawdown | Longest losing streak | Exposure |
|---|---|---|---|---|---|---|---|
| 1: 2023-09 to 2023-11 | -0.075 | 0.024 | 0.017 | +0.005 | 5.9% | 5 | 68.6% |
| 2: 2023-12 to 2024-02 | -0.063 | 0.017 | 0.014 | +0.012 | 4.0% | 7 | 46.7% |
| 3: 2024-03 to 2024-05 (small sample) | - | - | - | - | - | 0 | 0.0% |
| 4: 2024-06 to 2024-08 (small sample) | +0.129 | 0.013 | 0.014 | -0.003 | 2.2% | 5 | 30.1% |
| 5: 2024-09 to 2024-11 | -0.013 | 0.016 | 0.014 | +0.005 | 3.0% | 5 | 25.7% |
| 6: 2024-12 to 2025-02 | -0.286 | 0.014 | 0.010 | +0.006 | 5.8% | 12 | 47.0% |
| 7: 2025-03 to 2025-05 (small sample) | - | - | - | - | - | 0 | 0.0% |
| 8: 2025-06 to 2025-08 (small sample) | - | - | - | - | - | 0 | 0.0% |
| 9: 2025-09 to 2025-11 (small sample) | -0.286 | 0.018 | 0.016 | +0.000 | 4.3% | 7 | 47.0% |
| 10: 2025-12 to 2026-02 (small sample) | - | - | - | - | - | 0 | 0.0% |
| 11: 2026-03 to 2026-05 (small sample) | - | - | - | - | - | 0 | 0.0% |
| 12: 2026-06 to 2026-08 (small sample) | - | - | - | - | - | 0 | 0.0% |

*Small sample means under 30 trades. Don't draw conclusions from it.*

### Skipped signals

| Reason | Signals |
|---|---|
| too many positions in this direction | 164 |
| already in this coin | 18 |

### Trades to check

None.

## H3, walk-forward

![Equity and drawdown for H3, walk-forward](phase-2-round-2-h1-h3-report-charts/h3-walk-forward.png)

### Direction

|  | Trades | Per week | Win rate | Expectancy (R) | 95% range (R) | Expectancy (% of equity) | Profit factor |
|---|---|---|---|---|---|---|---|
| long | 174 | 1.11 | 32.8% | +0.042 | -0.20 to +0.29 | +0.021% | 1.09 |
| short | 148 | 0.95 | 31.1% | -0.097 | -0.33 to +0.19 | -0.049% | 0.78 |

|  | Gross R | Slippage (R) | Fees (R) | Funding (R) | Max drawdown | Longest losing streak | Exposure |
|---|---|---|---|---|---|---|---|
| long | +0.083 | 0.029 | 0.014 | +0.001 | 12.7% | 15 | 41.3% |
| short | -0.061 | 0.023 | 0.012 | -0.001 | 16.2% | 15 | 44.7% |

### Regime at the signal

|  | Trades | Per week | Win rate | Expectancy (R) | 95% range (R) | Expectancy (% of equity) | Profit factor |
|---|---|---|---|---|---|---|---|
| RANGE | 103 | 0.66 | 25.2% | -0.224 | -0.45 to +0.01 | -0.112% | 0.55 |
| TREND_DOWN | 98 | 0.63 | 32.7% | -0.064 | -0.37 to +0.34 | -0.032% | 0.85 |
| TREND_UP | 121 | 0.77 | 37.2% | +0.183 | -0.11 to +0.51 | +0.092% | 1.40 |

|  | Gross R | Slippage (R) | Fees (R) | Funding (R) | Max drawdown | Longest losing streak | Exposure |
|---|---|---|---|---|---|---|---|
| RANGE | -0.182 | 0.024 | 0.013 | -0.004 | 14.5% | 11 | 33.2% |
| TREND_DOWN | -0.028 | 0.023 | 0.012 | -0.000 | 9.7% | 8 | 33.4% |
| TREND_UP | +0.223 | 0.030 | 0.014 | +0.004 | 7.7% | 8 | 35.4% |

### Coin

|  | Trades | Per week | Win rate | Expectancy (R) | 95% range (R) | Expectancy (% of equity) | Profit factor |
|---|---|---|---|---|---|---|---|
| 1000BONKUSDT (small sample) | 1 | 0.01 | 100.0% | +1.086 | - | +0.543% | undefined |
| 1000PEPEUSDT (small sample) | 21 | 0.13 | 33.3% | -0.165 | -0.53 to +0.27 | -0.082% | 0.63 |
| 1000SATSUSDT (small sample) | 2 | 0.01 | 0.0% | -0.981 | -1.06 to -0.90 | -0.491% | 0.00 |
| ADAUSDT (small sample) | 4 | 0.03 | 25.0% | -0.409 | -1.01 to +0.56 | -0.204% | 0.25 |
| ARBUSDT (small sample) | 1 | 0.01 | 100.0% | +0.380 | - | +0.190% | undefined |
| AVAXUSDT (small sample) | 5 | 0.03 | 20.0% | -0.310 | -0.86 to +0.54 | -0.155% | 0.42 |
| BANKUSDT (small sample) | 1 | 0.01 | 100.0% | +0.041 | - | +0.020% | undefined |
| BCHUSDT (small sample) | 3 | 0.02 | 33.3% | -0.434 | -0.80 to +0.01 | -0.217% | 0.01 |
| BLZUSDT (small sample) | 3 | 0.02 | 66.7% | +0.886 | -0.11 to +1.66 | +0.443% | 24.95 |
| BNBUSDT (small sample) | 22 | 0.14 | 22.7% | -0.064 | -0.56 to +0.58 | -0.032% | 0.87 |
| BTCUSDT | 45 | 0.29 | 26.7% | +0.047 | -0.38 to +0.54 | +0.024% | 1.10 |
| DOGEUSDT (small sample) | 19 | 0.12 | 47.4% | +0.117 | -0.27 to +0.54 | +0.058% | 1.38 |
| ENAUSDT (small sample) | 4 | 0.03 | 0.0% | -0.682 | -0.99 to -0.48 | -0.341% | 0.00 |
| ETHUSDT | 36 | 0.23 | 30.6% | -0.007 | -0.40 to +0.45 | -0.004% | 0.99 |
| FARTCOINUSDT (small sample) | 1 | 0.01 | 0.0% | -0.192 | - | -0.096% | 0.00 |
| HYPEUSDT (small sample) | 11 | 0.07 | 27.3% | -0.145 | -0.62 to +0.37 | -0.072% | 0.70 |
| LABUSDT (small sample) | 2 | 0.01 | 50.0% | -0.296 | -0.75 to +0.15 | -0.148% | 0.21 |
| LINKUSDT (small sample) | 5 | 0.03 | 0.0% | -0.785 | -1.04 to -0.50 | -0.393% | 0.00 |
| LTCUSDT (small sample) | 1 | 0.01 | 0.0% | -0.907 | - | -0.453% | 0.00 |
| MATICUSDT (small sample) | 1 | 0.01 | 0.0% | -0.501 | - | -0.250% | 0.00 |
| MOODENGUSDT (small sample) | 1 | 0.01 | 100.0% | +0.654 | - | +0.327% | undefined |
| NOTUSDT (small sample) | 1 | 0.01 | 0.0% | -1.031 | - | -0.515% | 0.00 |
| OPUSDT (small sample) | 2 | 0.01 | 0.0% | -0.696 | -0.70 to -0.69 | -0.348% | 0.00 |
| ORDIUSDT (small sample) | 2 | 0.01 | 0.0% | -1.015 | -1.02 to -1.01 | -0.508% | 0.00 |
| PENGUUSDT (small sample) | 1 | 0.01 | 0.0% | -1.028 | - | -0.514% | 0.00 |
| PEOPLEUSDT (small sample) | 1 | 0.01 | 100.0% | +0.070 | - | +0.035% | undefined |
| PIPPINUSDT (small sample) | 4 | 0.03 | 50.0% | +0.556 | -0.82 to +2.24 | +0.278% | 2.75 |
| RAVEUSDT (small sample) | 1 | 0.01 | 0.0% | -0.781 | - | -0.391% | 0.00 |
| REEFUSDT (small sample) | 1 | 0.01 | 100.0% | +1.851 | - | +0.926% | undefined |
| RIVERUSDT (small sample) | 4 | 0.03 | 0.0% | -0.560 | -1.01 to -0.22 | -0.280% | 0.00 |
| SOLUSDT | 33 | 0.21 | 45.5% | +0.149 | -0.24 to +0.64 | +0.074% | 1.48 |
| STORJUSDT (small sample) | 1 | 0.01 | 0.0% | -0.917 | - | -0.459% | 0.00 |
| SUIUSDT (small sample) | 16 | 0.10 | 18.8% | -0.110 | -0.70 to +0.68 | -0.055% | 0.80 |
| TAOUSDT (small sample) | 1 | 0.01 | 100.0% | +0.574 | - | +0.287% | undefined |
| TIAUSDT (small sample) | 2 | 0.01 | 50.0% | +0.785 | -0.24 to +1.81 | +0.393% | 7.45 |
| TRBUSDT (small sample) | 5 | 0.03 | 60.0% | +0.467 | -1.03 to +2.47 | +0.234% | 2.13 |
| WIFUSDT (small sample) | 14 | 0.09 | 21.4% | -0.433 | -0.75 to -0.04 | -0.216% | 0.25 |
| WLDUSDT (small sample) | 4 | 0.03 | 100.0% | +0.727 | +0.35 to +1.53 | +0.363% | undefined |
| XRPUSDT (small sample) | 25 | 0.16 | 32.0% | +0.248 | -0.42 to +1.06 | +0.124% | 1.51 |
| ZECUSDT (small sample) | 15 | 0.10 | 26.7% | +0.019 | -0.69 to +1.03 | +0.009% | 1.03 |

|  | Gross R | Slippage (R) | Fees (R) | Funding (R) | Max drawdown | Longest losing streak | Exposure |
|---|---|---|---|---|---|---|---|
| 1000BONKUSDT (small sample) | +1.080 | 0.009 | 0.006 | +0.021 | 0.5% | 0 | 1.8% |
| 1000PEPEUSDT (small sample) | -0.126 | 0.023 | 0.008 | -0.008 | 3.5% | 5 | 12.9% |
| 1000SATSUSDT (small sample) | -0.933 | 0.038 | 0.007 | -0.003 | 1.1% | 2 | 0.4% |
| ADAUSDT (small sample) | -0.362 | 0.036 | 0.008 | -0.003 | 1.2% | 3 | 0.7% |
| ARBUSDT (small sample) | +0.311 | 0.005 | 0.004 | +0.079 | 0.4% | 0 | 1.8% |
| AVAXUSDT (small sample) | -0.272 | 0.021 | 0.006 | -0.011 | 2.0% | 4 | 2.8% |
| BANKUSDT (small sample) | +0.073 | 0.002 | 0.001 | -0.029 | 0.3% | 0 | 1.8% |
| BCHUSDT (small sample) | -0.426 | 0.012 | 0.009 | +0.014 | 1.2% | 2 | 2.3% |
| BLZUSDT (small sample) | +0.664 | 0.024 | 0.005 | +0.251 | 0.8% | 1 | 2.3% |
| BNBUSDT (small sample) | -0.018 | 0.033 | 0.021 | +0.009 | 4.6% | 10 | 10.0% |
| BTCUSDT | +0.114 | 0.026 | 0.022 | -0.019 | 5.4% | 9 | 24.7% |
| DOGEUSDT (small sample) | +0.176 | 0.038 | 0.014 | -0.006 | 1.4% | 3 | 7.1% |
| ENAUSDT (small sample) | -0.647 | 0.016 | 0.006 | -0.013 | 1.5% | 4 | 2.0% |
| ETHUSDT | +0.054 | 0.028 | 0.017 | -0.016 | 5.2% | 8 | 18.2% |
| FARTCOINUSDT (small sample) | -0.190 | 0.013 | 0.006 | +0.016 | 0.5% | 1 | 0.9% |
| HYPEUSDT (small sample) | -0.111 | 0.026 | 0.013 | +0.005 | 1.8% | 4 | 4.2% |
| LABUSDT (small sample) | -0.281 | 0.009 | 0.001 | -0.005 | 0.6% | 1 | 1.9% |
| LINKUSDT (small sample) | -0.730 | 0.028 | 0.009 | -0.019 | 2.1% | 5 | 2.3% |
| LTCUSDT (small sample) | -0.847 | 0.051 | 0.016 | +0.007 | 0.5% | 1 | 0.4% |
| MATICUSDT (small sample) | -0.348 | 0.089 | 0.005 | -0.059 | 0.7% | 1 | 0.7% |
| MOODENGUSDT (small sample) | +0.680 | 0.033 | 0.006 | +0.013 | 0.5% | 0 | 1.0% |
| NOTUSDT (small sample) | -0.992 | 0.028 | 0.012 | +0.001 | 0.5% | 1 | 0.0% |
| OPUSDT (small sample) | -0.671 | 0.022 | 0.010 | +0.007 | 0.9% | 2 | 0.8% |
| ORDIUSDT (small sample) | -0.996 | 0.018 | 0.006 | +0.004 | 1.1% | 2 | 0.7% |
| PENGUUSDT (small sample) | -0.995 | 0.030 | 0.008 | +0.004 | 0.6% | 1 | 0.2% |
| PEOPLEUSDT (small sample) | +0.107 | 0.018 | 0.003 | -0.015 | 0.6% | 0 | 1.0% |
| PIPPINUSDT (small sample) | +0.697 | 0.017 | 0.003 | -0.121 | 0.9% | 2 | 4.2% |
| RAVEUSDT (small sample) | -0.771 | 0.028 | 0.003 | +0.021 | 0.5% | 1 | 0.3% |
| REEFUSDT (small sample) | +1.338 | 0.048 | 0.006 | +0.567 | 0.5% | 0 | 1.0% |
| RIVERUSDT (small sample) | -0.483 | 0.016 | 0.004 | -0.057 | 1.6% | 4 | 1.2% |
| SOLUSDT | +0.192 | 0.022 | 0.012 | -0.009 | 2.4% | 5 | 20.8% |
| STORJUSDT (small sample) | -0.934 | 0.014 | 0.004 | +0.035 | 0.5% | 1 | 0.2% |
| SUIUSDT (small sample) | -0.075 | 0.020 | 0.009 | -0.006 | 4.3% | 6 | 7.7% |
| TAOUSDT (small sample) | +0.630 | 0.012 | 0.006 | -0.037 | 0.4% | 0 | 1.8% |
| TIAUSDT (small sample) | +0.689 | 0.015 | 0.007 | +0.119 | 0.6% | 1 | 1.9% |
| TRBUSDT (small sample) | +0.268 | 0.064 | 0.004 | +0.268 | 1.7% | 2 | 3.0% |
| WIFUSDT (small sample) | -0.400 | 0.023 | 0.007 | -0.003 | 3.1% | 4 | 4.2% |
| WLDUSDT (small sample) | +0.766 | 0.020 | 0.006 | -0.013 | 0.7% | 0 | 5.0% |
| XRPUSDT (small sample) | +0.295 | 0.026 | 0.016 | -0.006 | 3.4% | 6 | 11.6% |
| ZECUSDT (small sample) | +0.048 | 0.023 | 0.009 | +0.003 | 2.0% | 4 | 3.5% |

*Small sample means under 30 trades. Don't draw conclusions from it.*

### Year of entry

|  | Trades | Per week | Win rate | Expectancy (R) | 95% range (R) | Expectancy (% of equity) | Profit factor |
|---|---|---|---|---|---|---|---|
| 2023 (small sample) | 25 | 0.16 | 52.0% | +0.482 | -0.19 to +1.38 | +0.241% | 2.49 |
| 2024 | 123 | 0.79 | 26.0% | -0.195 | -0.41 to +0.07 | -0.098% | 0.62 |
| 2025 | 77 | 0.49 | 35.1% | -0.073 | -0.35 to +0.25 | -0.036% | 0.84 |
| 2026 | 97 | 0.62 | 32.0% | +0.107 | -0.25 to +0.56 | +0.053% | 1.24 |

|  | Gross R | Slippage (R) | Fees (R) | Funding (R) | Max drawdown | Longest losing streak | Exposure |
|---|---|---|---|---|---|---|---|
| 2023 (small sample) | +0.465 | 0.041 | 0.009 | +0.068 | 2.9% | 4 | 8.0% |
| 2024 | -0.156 | 0.024 | 0.011 | -0.004 | 17.6% | 11 | 27.5% |
| 2025 | -0.031 | 0.025 | 0.013 | -0.003 | 6.8% | 9 | 17.3% |
| 2026 | +0.160 | 0.027 | 0.016 | -0.010 | 7.6% | 14 | 17.8% |

*Small sample means under 30 trades. Don't draw conclusions from it.*

### Walk-forward fold

|  | Trades | Per week | Win rate | Expectancy (R) | 95% range (R) | Expectancy (% of equity) | Profit factor |
|---|---|---|---|---|---|---|---|
| 1: 2023-09 to 2023-11 (small sample) | 16 | 1.23 | 50.0% | +0.491 | -0.31 to +1.93 | +0.246% | 2.58 |
| 2: 2023-12 to 2024-02 (small sample) | 21 | 1.62 | 42.9% | +0.643 | -0.39 to +1.98 | +0.322% | 2.47 |
| 3: 2024-03 to 2024-05 | 33 | 2.51 | 15.2% | -0.525 | -0.72 to -0.33 | -0.262% | 0.16 |
| 4: 2024-06 to 2024-08 (small sample) | 20 | 1.52 | 35.0% | -0.207 | -0.61 to +0.13 | -0.103% | 0.49 |
| 5: 2024-09 to 2024-11 | 41 | 3.15 | 26.8% | -0.220 | -0.42 to -0.00 | -0.110% | 0.52 |
| 6: 2024-12 to 2025-02 | 33 | 2.57 | 36.4% | -0.113 | -0.46 to +0.19 | -0.057% | 0.75 |
| 7: 2025-03 to 2025-05 (small sample) | 0 | 0.00 | - | - | - | - | - |
| 8: 2025-06 to 2025-08 (small sample) | 28 | 2.13 | 39.3% | +0.174 | -0.43 to +0.98 | +0.087% | 1.36 |
| 9: 2025-09 to 2025-11 (small sample) | 18 | 1.38 | 38.9% | -0.028 | -0.57 to +0.46 | -0.014% | 0.93 |
| 10: 2025-12 to 2026-02 | 43 | 3.34 | 30.2% | +0.086 | -0.46 to +0.98 | +0.043% | 1.17 |
| 11: 2026-03 to 2026-05 | 50 | 3.80 | 30.0% | +0.120 | -0.22 to +0.61 | +0.060% | 1.27 |
| 12: 2026-06 to 2026-08 (small sample) | 19 | 1.45 | 26.3% | -0.442 | -0.66 to -0.22 | -0.221% | 0.11 |

|  | Gross R | Slippage (R) | Fees (R) | Funding (R) | Max drawdown | Longest losing streak | Exposure |
|---|---|---|---|---|---|---|---|
| 1: 2023-09 to 2023-11 (small sample) | +0.465 | 0.030 | 0.011 | +0.067 | 2.9% | 4 | 63.8% |
| 2: 2023-12 to 2024-02 (small sample) | +0.659 | 0.043 | 0.009 | +0.037 | 4.6% | 10 | 69.9% |
| 3: 2024-03 to 2024-05 | -0.479 | 0.022 | 0.008 | -0.016 | 9.5% | 11 | 95.7% |
| 4: 2024-06 to 2024-08 (small sample) | -0.180 | 0.018 | 0.008 | -0.000 | 4.5% | 10 | 75.6% |
| 5: 2024-09 to 2024-11 | -0.184 | 0.024 | 0.015 | +0.002 | 6.5% | 8 | 80.6% |
| 6: 2024-12 to 2025-02 | -0.067 | 0.028 | 0.012 | -0.006 | 5.1% | 6 | 58.4% |
| 7: 2025-03 to 2025-05 (small sample) | - | - | - | - | - | 0 | 0.0% |
| 8: 2025-06 to 2025-08 (small sample) | +0.223 | 0.027 | 0.015 | -0.007 | 3.3% | 6 | 79.2% |
| 9: 2025-09 to 2025-11 (small sample) | -0.000 | 0.016 | 0.011 | -0.001 | 2.7% | 5 | 72.9% |
| 10: 2025-12 to 2026-02 | +0.146 | 0.032 | 0.015 | -0.013 | 5.1% | 10 | 69.0% |
| 11: 2026-03 to 2026-05 | +0.168 | 0.026 | 0.017 | -0.005 | 4.8% | 9 | 98.5% |
| 12: 2026-06 to 2026-08 (small sample) | -0.398 | 0.020 | 0.017 | -0.007 | 5.1% | 13 | 60.3% |

*Small sample means under 30 trades. Don't draw conclusions from it.*

### Skipped signals

| Reason | Signals |
|---|---|
| too many positions in this direction | 477 |
| already in this coin | 383 |
| too much open risk | 10 |
| too many positions | 6 |
| no trading at entry | 2 |

### Trades to check

None.

## December 2023 list: DOT or SUI

Archive and API volumes differ on a few days. Using API volume would swap DOT and SUI at the bottom of this list. The saved list was kept, as in round 1. This shows how often each coin was used that month. A coin that isn't on the saved list is never used, so this doesn't show the results it could have had.

| Strategy | Coin | Used |
|---|---|---|
| H1 | DOT | 3 trades |
| H3 | DOT | 0 trades |
| H1 | SUI | 0 trades |
| H3 | SUI | 0 trades |

## Excluded archive candles

The archive and the API differ at these times, and it isn't always clear which is right. They count as missing for every timeframe and aren't replaced. If at least 5 coins differ at the same time, that time is excluded for every coin. The rule was set before any backtest. 15 inactive coins couldn't be compared, so faults that affect only them, or that are in both sources, could remain.

| Candle opens (UTC) | Coin |
|---|---|
| 2023-09-19 16:00 | ARBUSDT |
| 2023-09-20 13:15 | XRPUSDT |
| 2023-11-10 08:15 | every coin |
| 2023-11-10 15:00 | every coin |
| 2023-11-10 15:15 | BTCUSDT |
| 2023-11-10 15:30 | BTCUSDT |
| 2023-11-10 15:45 | BTCUSDT |
| 2023-11-10 16:00 | BTCUSDT |
| 2023-11-10 16:15 | BTCUSDT |
| 2023-11-10 16:30 | every coin |
| 2023-11-14 11:15 | every coin |
| 2024-03-27 12:15 | every coin |
| 2024-03-27 12:30 | every coin |
| 2024-03-28 10:30 | every coin |
| 2024-03-28 11:00 | every coin |
| 2024-03-28 11:45 | every coin |
| 2024-03-28 12:30 | every coin |
| 2024-10-28 20:00 | every coin |
| 2024-10-28 20:15 | every coin |
| 2024-10-28 20:30 | every coin |
| 2024-10-28 20:45 | every coin |
| 2024-10-28 21:00 | every coin |
| 2025-01-14 13:30 | every coin |
| 2025-01-14 15:00 | every coin |
| 2025-01-28 23:45 | TRUMPUSDT |
| 2025-01-29 01:15 | every coin |
| 2025-01-29 02:30 | every coin |

## Other fingerprints

- **Watchlists:** `844a2078fc74`
- **Plan:** `2b58dd949d8aa4d963ff5b8b30493d207afa08eed1a0d3cf6585a57dbdf56885`
- **Grouped matching:** `ddbd53a0eff44d1dc9a50788696269ee6a7a1727eb15b173997b8e70cfc46ab4`
