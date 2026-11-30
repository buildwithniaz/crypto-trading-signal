# Phase 2 development report

> **The "Buy and hold" table below is INVALID. Use the
> [corrected baselines](phase-2-buy-and-hold-report.md) instead.**
> These notices and "Checks after the run" at the end were added by hand. The
> rest of the report is exactly what run 2 (commit `15ba070`) created.
>
> **The bug:** buy-and-hold was meant to avoid leverage, but funding made its
> cash negative and nothing was sold to cover it. BTC reached 1.35x exposure.
> The bug is fixed (commit `8af8508`), and **only buy-and-hold was run again**.
> Now its cash never goes below zero, and its exposure never goes above 1x.
>
> **Strategy results and decisions don't use this code.** They passed every
> check at the end, and step 9 wasn't run again. The user confirmed that **all
> five strategies stay rejected and the holdout stays locked.**

> **Survivorship bias:** The main results use past watchlists, rebuilt each month using only earlier volume. They include coins that later faded or were delisted. Some bias can remain: contract types come from today's records (plus the user's decisions on five contracts), fees and rules are today's, and it covers only Binance USDT perpetuals. **The open interest groups cover only today's 21 coins, so they're still biased.** The always-included coins were chosen with hindsight, so they're reported separately.

> **Warning:** **Some archive candles are unreliable.** 19 times are excluded for every coin, and 8 more candles for single coins. They count as missing. The full list is near the end.

> **Warning:** **Slippage isn't calibrated,** because there's no order-book data. Today's fees (0.05% taker) are applied to every year.

> **Warning:** **Funding gaps aren't filled.** They affect these coins: AKE, BANK, BEAT, DEXE, ENA, H, HYPE, LAB, ONDO, RAVE, SIREN, SKYAI, TAO, VELVET, 币安人生. A trade held during a gap pays a cautious extra cost and is flagged.

> **Warning:** **Some random simulations couldn't match the number of trades.** The random entries table shows how many.

- **Purpose:** Walk-forward tests before the holdout. Development results only.
- **Period:** 2023-09-01 00:00 to 2026-09-01 00:00 UTC, not including the end
- **Data as of:** 2026-09-01 00:00 UTC
- **Generated:** 2026-11-30 11:19 UTC
- **Code:** commit `15ba070f0fae`, rules `4f6ff7b6cc4f`
- **Settings:** `af7ca9e0d7d4`. **Data:** `5fabf7026936`.
- **Variants tried so far:** 230, in 757 runs (0 failed or unfinished). **The more variants are tried, the more likely it is that one looks good by luck.** The 95% ranges below don't correct for this.

## This is the second run

**The first run was invalid** (commit `d1efd24`). [Its report](phase-2-development-report-run1-invalid.md) is kept, with a notice. It had two bugs:

1. **Slippage after missing candles:** on the first candle after a missing one, conditions just before the fill were unknown. The code then used its 50% safety limit as if it were real slippage. One B-1h trade lost 15.8R, including 14.6R from slippage. Training, variant choices and random entries could also be affected.
2. **Buy-and-hold:** funding for coins it didn't hold could turn the whole result into `nan`. No strategy backtest uses that code.

**The fixes:** for fills only, unknown conditions now use their latest known values from before the fill. If the fill candle's range is unknown, it's measured from the last traded close before that candle. If no ATR has ever been known, the range isn't estimated, so a fill that had the 50% limit for that reason still does. **Entry decisions haven't changed:** unknown conditions still stop an entry. Buy-and-hold now ignores funding for coins it doesn't hold, and refuses any result that isn't a finite number. It also uses the same slippage fix.

**These fixes were made after seeing the first run's results, and the slippage fix could improve them.** So all 88 rule variants were counted again, for 176 in total. No setups, filters, settings or promotion rules changed. "Comparing the two runs", near the end, shows both runs' results.

## Result

**No edge found. No strategy passed every development test, so none can be used for paper trading.** The holdout hasn't been opened, so it's still unused.

| Strategy | Decision | Trades | Expectancy | Failed tests |
|---|---|---|---|---|
| A-1h | **Rejected** | 0 | - | Expectancy above 0 after all costs; Profit factor of at least 1.2; At least 100 trades; Positive in at least 7 of 12 folds; Beats the 95th percentile of random entries; Expectancy above 0 with entry 15 minutes later; A final variant qualifies using the last 6 months before the holdout |
| B-30m | **Rejected** | 95 | -0.295R | Expectancy above 0 after all costs; Profit factor of at least 1.2; At least 100 trades; Positive in at least 7 of 12 folds; Beats the 95th percentile of random entries; Expectancy above 0 with entry 15 minutes later; A final variant qualifies using the last 6 months before the holdout |
| B-1h | **Rejected** | 390 | -0.096R | Expectancy above 0 after all costs; Profit factor of at least 1.2; Positive in at least 7 of 12 folds; Beats the 95th percentile of random entries; Expectancy above 0 with entry 15 minutes later; A final variant qualifies using the last 6 months before the holdout |
| C-30m | **Rejected** | 0 | - | Expectancy above 0 after all costs; Profit factor of at least 1.2; At least 100 trades; Positive in at least 7 of 12 folds; Beats the 95th percentile of random entries; Expectancy above 0 with entry 15 minutes later; A final variant qualifies using the last 6 months before the holdout |
| C-1h | **Rejected** | 0 | - | Expectancy above 0 after all costs; Profit factor of at least 1.2; At least 100 trades; Positive in at least 7 of 12 folds; Beats the 95th percentile of random entries; Expectancy above 0 with entry 15 minutes later; A final variant qualifies using the last 6 months before the holdout |

**176 rule variants** were tried, including the funding and OI filters. With that many, some can look good just by luck. The variant count at the top is higher, because it also counts test procedures: walk-forward selection, random entries and always-included coins. Those aren't rule variants.

### Promotion tests

Every test must pass. The holdout test comes later, if it's approved.

| Test | A-1h | B-30m | B-1h | C-30m | C-1h |
|---|---|---|---|---|---|
| Expectancy above 0 after all costs | **Fail**: none | **Fail**: -0.295R | **Fail**: -0.096R | **Fail**: none | **Fail**: none |
| Profit factor of at least 1.2 | **Fail**: none | **Fail**: 0.62 | **Fail**: 0.86 | **Fail**: none | **Fail**: none |
| At least 100 trades | **Fail**: 0 | **Fail**: 95 | Pass: 390 | **Fail**: 0 | **Fail**: 0 |
| Positive in at least 7 of 12 folds | **Fail**: 0 of 12 | **Fail**: 0 of 12 | **Fail**: 0 of 12 | **Fail**: 0 of 12 | **Fail**: 0 of 12 |
| Beats the 95th percentile of random entries | **Fail**: none compared with none | **Fail**: -0.295R compared with +0.035R | **Fail**: -0.096R compared with -0.001R | **Fail**: none compared with none | **Fail**: none compared with none |
| Expectancy above 0 with entry 15 minutes later | **Fail**: none | **Fail**: -0.585R | **Fail**: -0.061R | **Fail**: none | **Fail**: none |
| A final variant qualifies using the last 6 months before the holdout | **Fail**: none | **Fail**: none | **Fail**: none | **Fail**: none | **Fail**: none |

### Random entries

Each simulation uses the same coins, folds, directions, regimes and number of trades where possible, with the same exits, costs and portfolio limits. Entry times are random. Stop distances come from the strategy's own trades. "Different trade count" shows how many simulations couldn't match the strategy's number of trades. **They're still included.** If there are many, the percentile comes partly from runs with different trade counts, so it's only an approximate comparison.

| Strategy | Strategy expectancy | Random median | Random 95th percentile | Random runs it beat | Different trade count |
|---|---|---|---|---|---|
| A-1h | - | - | - | - | - |
| B-30m | -0.295R | -0.189R | +0.035R | 20.8% | 635 of 1000 |
| B-1h | -0.096R | -0.098R | -0.001R | 51.1% | 797 of 1000 |
| C-30m | - | - | - | - | - |
| C-1h | - | - | - | - | - |

### Buy and hold

> **INVALID, added by hand:** the first two rows used leverage. Use the
> [corrected baselines](phase-2-buy-and-hold-report.md) instead. The strategy
> rows are still valid.

This uses the same period, fees, slippage and funding, without leverage. Costs and funding are in dollars, starting from $10,000. Strategies only risk 0.5% per trade, so **returns aren't directly comparable**. Compare drawdowns too. Each strategy's costs are in its own tables.

|  | Total return | Max drawdown | Fees and slippage ($) | Funding ($) |
|---|---|---|---|---|
| BTC | +140.1% | 61.7% | 33 | -6,155 |
| Each month's watchlist, equal amounts | -25.1% | 82.4% | 437 | -795 |
| A-1h | +0.0% | - | - | - |
| B-30m | -13.5% | 14.5% | - | - |
| B-1h | -18.5% | 27.7% | - | - |
| C-30m | +0.0% | - | - | - |
| C-1h | +0.0% | - | - | - |

## Do costs remove a raw edge?

This section is only a diagnostic. **Nothing here chooses a variant or affects a promotion rule.**

`net = gross - slippage - fees + funding`. Every value is the average R per trade. Negative funding means paid, and positive means received.

**Check:** **Pass**. The formula was checked on all 288 test and training results with trades. The largest difference was 1.1e-16R.

How to read it:

- **This isn't a separate backtest without costs.** It only uses trades that were taken after the approved 0.2R cost rule and the position limits. Trades that were skipped because of costs aren't included.
- **Costs still affect gross R.** Targets depend on the actual entry price, which includes slippage. So changing costs can change when a trade exits.
- **A positive gross result isn't an edge that can be traded.** With this many variants, some will look good by luck. Only the net result counts.

### Test trades

These are the main walk-forward results. The costs are averages per trade.

| Strategy | Trades | Gross R | Slippage (R) | Fees (R) | Funding (R) | Net R | Before and after costs |
|---|---|---|---|---|---|---|---|
| A-1h | 0 (no test trades) | - | - | - | - | - | - |
| B-30m | 95 | -0.054R | 0.184 | 0.058 | +0.001 | -0.295R | Not above 0 even before costs |
| B-1h | 390 | +0.038R | 0.090 | 0.044 | -0.000 | -0.096R | Above 0 before costs only |
| C-30m | 0 (no test trades) | - | - | - | - | - | - |
| C-1h | 0 (no test trades) | - | - | - | - | - | - |

### Training trades

> **These are training results, not evidence of an edge.** They only give strategies without test trades something to show. Windows overlap and variants can share trades, so the same trade can be counted many times. Trades are never added up across windows, and there are no 95% ranges.

Each variant has 13 training windows: one for each of the 12 test periods, and one for the final choice. Each value is the average of its windows' results, so every window counts equally, however many trades it has. Windows without trades are left out, and the number of windows shows this. Funding and OI filters aren't used. The trial log has every window's values.

**Summary for each strategy,** across every variant and window. Each variant in a window counts as one result:

| Strategy | Results with trades | Trades in each window | Gross R | Slippage (R) | Fees (R) | Funding (R) | Net R |
|---|---|---|---|---|---|---|---|
| A-1h | 78 of 78 | 441 to 890 | +0.014R | 0.106 | 0.055 | -0.001 | -0.148R |
| B-30m | 52 of 52 | 92 to 749 | +0.004R | 0.135 | 0.060 | -0.001 | -0.192R |
| B-1h | 52 of 52 | 103 to 427 | +0.017R | 0.115 | 0.055 | -0.003 | -0.156R |
| C-30m | 52 of 52 | 445 to 1216 | -0.012R | 0.134 | 0.062 | -0.001 | -0.209R |
| C-1h | 52 of 52 | 417 to 881 | -0.020R | 0.121 | 0.059 | -0.001 | -0.201R |

| Strategy | Gross R range | Gross above 0 | Net R range | Net above 0 |
|---|---|---|---|---|
| A-1h | -0.093 to +0.127 | 45 of 78 | -0.275 to -0.028 | 0 of 78 |
| B-30m | -0.164 to +0.215 | 31 of 52 | -0.370 to +0.013 | 1 of 52 |
| B-1h | -0.258 to +0.237 | 30 of 52 | -0.461 to +0.096 | 5 of 52 |
| C-30m | -0.115 to +0.146 | 18 of 52 | -0.312 to -0.049 | 0 of 52 |
| C-1h | -0.129 to +0.130 | 17 of 52 | -0.317 to -0.068 | 0 of 52 |

**Each variant:**

| Strategy | Variant | Windows with trades | Trades in each window | Gross R | Slippage (R) | Fees (R) | Funding (R) | Net R |
|---|---|---|---|---|---|---|---|---|
| A-1h | ema20-1.5R | 13 of 13 | 612 to 762 | +0.001R | 0.105 | 0.054 | -0.001 | -0.160R |
| A-1h | ema20-2.5R | 13 of 13 | 560 to 660 | +0.023R | 0.107 | 0.054 | -0.001 | -0.140R |
| A-1h | ema50-1.5R | 13 of 13 | 476 to 632 | +0.001R | 0.106 | 0.056 | -0.001 | -0.161R |
| A-1h | ema50-2.5R | 13 of 13 | 441 to 587 | +0.029R | 0.108 | 0.056 | -0.001 | -0.136R |
| A-1h | vwap-1.5R | 13 of 13 | 715 to 890 | +0.005R | 0.105 | 0.054 | -0.001 | -0.155R |
| A-1h | vwap-2.5R | 13 of 13 | 624 to 760 | +0.025R | 0.106 | 0.054 | -0.002 | -0.137R |
| B-30m | immediate-1.5R | 13 of 13 | 492 to 749 | -0.008R | 0.124 | 0.061 | -0.001 | -0.195R |
| B-30m | immediate-2.5R | 13 of 13 | 464 to 689 | -0.020R | 0.122 | 0.062 | -0.001 | -0.205R |
| B-30m | retest-1.5R | 13 of 13 | 92 to 237 | +0.012R | 0.148 | 0.059 | +0.000 | -0.195R |
| B-30m | retest-2.5R | 13 of 13 | 92 to 230 | +0.033R | 0.146 | 0.059 | -0.001 | -0.172R |
| B-1h | immediate-1.5R | 13 of 13 | 318 to 427 | +0.026R | 0.102 | 0.051 | -0.002 | -0.129R |
| B-1h | immediate-2.5R | 13 of 13 | 298 to 396 | +0.051R | 0.102 | 0.050 | -0.003 | -0.104R |
| B-1h | retest-1.5R | 13 of 13 | 104 to 213 | +0.006R | 0.128 | 0.058 | -0.003 | -0.183R |
| B-1h | retest-2.5R | 13 of 13 | 103 to 208 | -0.016R | 0.128 | 0.059 | -0.003 | -0.206R |
| C-30m | same-bar-1.5R | 13 of 13 | 457 to 790 | -0.021R | 0.136 | 0.062 | -0.001 | -0.220R |
| C-30m | same-bar-2.5R | 13 of 13 | 445 to 772 | -0.028R | 0.138 | 0.062 | -0.001 | -0.230R |
| C-30m | within-3-1.5R | 13 of 13 | 630 to 1216 | -0.002R | 0.130 | 0.062 | -0.001 | -0.195R |
| C-30m | within-3-2.5R | 13 of 13 | 580 to 1172 | +0.004R | 0.132 | 0.062 | -0.001 | -0.191R |
| C-1h | same-bar-1.5R | 13 of 13 | 424 to 619 | -0.024R | 0.122 | 0.059 | -0.001 | -0.206R |
| C-1h | same-bar-2.5R | 13 of 13 | 417 to 612 | -0.052R | 0.123 | 0.059 | -0.001 | -0.235R |
| C-1h | within-3-1.5R | 13 of 13 | 581 to 881 | +0.002R | 0.118 | 0.059 | -0.001 | -0.175R |
| C-1h | within-3-2.5R | 13 of 13 | 551 to 817 | -0.008R | 0.120 | 0.059 | -0.001 | -0.188R |

| Strategy | Variant | Gross R range | Gross above 0 | Net R range | Net above 0 |
|---|---|---|---|---|---|
| A-1h | ema20-1.5R | -0.090 to +0.089 | 6 of 13 | -0.274 to -0.063 | 0 of 13 |
| A-1h | ema20-2.5R | -0.053 to +0.127 | 8 of 13 | -0.240 to -0.028 | 0 of 13 |
| A-1h | ema50-1.5R | -0.077 to +0.065 | 6 of 13 | -0.220 to -0.104 | 0 of 13 |
| A-1h | ema50-2.5R | -0.093 to +0.127 | 9 of 13 | -0.236 to -0.055 | 0 of 13 |
| A-1h | vwap-1.5R | -0.085 to +0.106 | 7 of 13 | -0.266 to -0.043 | 0 of 13 |
| A-1h | vwap-2.5R | -0.088 to +0.107 | 9 of 13 | -0.275 to -0.044 | 0 of 13 |
| B-30m | immediate-1.5R | -0.123 to +0.110 | 7 of 13 | -0.298 to -0.073 | 0 of 13 |
| B-30m | immediate-2.5R | -0.142 to +0.113 | 4 of 13 | -0.316 to -0.066 | 0 of 13 |
| B-30m | retest-1.5R | -0.164 to +0.130 | 9 of 13 | -0.370 to -0.080 | 0 of 13 |
| B-30m | retest-2.5R | -0.125 to +0.215 | 11 of 13 | -0.332 to +0.013 | 1 of 13 |
| B-1h | immediate-1.5R | -0.131 to +0.149 | 7 of 13 | -0.291 to +0.002 | 1 of 13 |
| B-1h | immediate-2.5R | -0.149 to +0.237 | 9 of 13 | -0.312 to +0.096 | 2 of 13 |
| B-1h | retest-1.5R | -0.176 to +0.194 | 8 of 13 | -0.369 to +0.009 | 1 of 13 |
| B-1h | retest-2.5R | -0.258 to +0.229 | 6 of 13 | -0.461 to +0.045 | 1 of 13 |
| C-30m | same-bar-1.5R | -0.115 to +0.146 | 3 of 13 | -0.312 to -0.049 | 0 of 13 |
| C-30m | same-bar-2.5R | -0.103 to +0.132 | 2 of 13 | -0.301 to -0.064 | 0 of 13 |
| C-30m | within-3-1.5R | -0.055 to +0.106 | 5 of 13 | -0.244 to -0.089 | 0 of 13 |
| C-30m | within-3-2.5R | -0.072 to +0.065 | 8 of 13 | -0.257 to -0.146 | 0 of 13 |
| C-1h | same-bar-1.5R | -0.084 to +0.087 | 3 of 13 | -0.259 to -0.095 | 0 of 13 |
| C-1h | same-bar-2.5R | -0.129 to +0.066 | 3 of 13 | -0.317 to -0.120 | 0 of 13 |
| C-1h | within-3-1.5R | -0.073 to +0.088 | 6 of 13 | -0.245 to -0.093 | 0 of 13 |
| C-1h | within-3-2.5R | -0.102 to +0.130 | 5 of 13 | -0.275 to -0.068 | 0 of 13 |

## Data sources

| Data | Source | First | Last |
|---|---|---|---|
| 15m candles (30m, 1h and 4h are built from them) | data.binance.vision monthly klines | 2022-11-01 00:00 | 2026-08-31 23:45 |
| Funding settlements | data.binance.vision monthly fundingRate | 2022-11-01 00:00 | 2026-08-31 20:00 |
| Open interest (20 listed coins) | verified archive and Binance API, 30m, lagged 15 minutes | 2024-11-29 14:30 | 2026-08-31 23:30 |
| Candles and funding for always-included coins | binanceusdm:rest (saved by the collector) | 2024-11-29 14:15 | 2026-08-31 23:45 |

## Results

All results are after fees, slippage and funding, unless marked as gross.

|  | Trades | Per week | Win rate | Expectancy (R) | 95% range (R) | Expectancy (% of equity) | Profit factor |
|---|---|---|---|---|---|---|---|
| A-1h, walk-forward (small sample) | 0 | 0.00 | - | - | - | - | - |
| B-30m, walk-forward | 95 | 0.61 | 26.3% | -0.295 | -0.61 to +0.04 | -0.148% | 0.62 |
| B-1h, walk-forward | 390 | 2.49 | 33.1% | -0.096 | -0.27 to +0.09 | -0.048% | 0.86 |
| C-30m, walk-forward (small sample) | 0 | 0.00 | - | - | - | - | - |
| C-1h, walk-forward (small sample) | 0 | 0.00 | - | - | - | - | - |

|  | Gross R | Slippage (R) | Fees (R) | Funding (R) | Max drawdown | Longest losing streak | Exposure |
|---|---|---|---|---|---|---|---|
| A-1h, walk-forward (small sample) | - | - | - | - | - | 0 | 0.0% |
| B-30m, walk-forward | -0.054 | 0.184 | 0.058 | +0.001 | 14.5% | 15 | 1.5% |
| B-1h, walk-forward | +0.038 | 0.090 | 0.044 | -0.000 | 27.7% | 20 | 8.9% |
| C-30m, walk-forward (small sample) | - | - | - | - | - | 0 | 0.0% |
| C-1h, walk-forward (small sample) | - | - | - | - | - | 0 | 0.0% |

*Small sample means under 30 trades. Don't draw conclusions from it.*

## Signal frequency

The period is 156.6 weeks long. **Weeks without trades count too.** These are trades taken, so signals skipped by the cost or portfolio rules don't count. Each strategy has its own portfolio, so running them all in one portfolio would give fewer trades than the total.

| Strategy | Trades | Trades per week |
|---|---|---|
| A-1h, walk-forward | 0 | 0.00 |
| B-30m, walk-forward | 95 | 0.61 |
| B-1h, walk-forward | 390 | 2.49 |
| C-30m, walk-forward | 0 | 0.00 |
| C-1h, walk-forward | 0 | 0.00 |
| **All strategies** | **485** | **3.10** |

## A-1h, walk-forward

![Equity and drawdown for A-1h, walk-forward](phase-2-development-report-charts/a-1h-walk-forward.png)

**No trades.**

### Walk-forward fold

|  | Trades | Per week | Win rate | Expectancy (R) | 95% range (R) | Expectancy (% of equity) | Profit factor |
|---|---|---|---|---|---|---|---|
| 1: 2023-09 to 2023-11 (small sample) | 0 | 0.00 | - | - | - | - | - |
| 2: 2023-12 to 2024-02 (small sample) | 0 | 0.00 | - | - | - | - | - |
| 3: 2024-03 to 2024-05 (small sample) | 0 | 0.00 | - | - | - | - | - |
| 4: 2024-06 to 2024-08 (small sample) | 0 | 0.00 | - | - | - | - | - |
| 5: 2024-09 to 2024-11 (small sample) | 0 | 0.00 | - | - | - | - | - |
| 6: 2024-12 to 2025-02 (small sample) | 0 | 0.00 | - | - | - | - | - |
| 7: 2025-03 to 2025-05 (small sample) | 0 | 0.00 | - | - | - | - | - |
| 8: 2025-06 to 2025-08 (small sample) | 0 | 0.00 | - | - | - | - | - |
| 9: 2025-09 to 2025-11 (small sample) | 0 | 0.00 | - | - | - | - | - |
| 10: 2025-12 to 2026-02 (small sample) | 0 | 0.00 | - | - | - | - | - |
| 11: 2026-03 to 2026-05 (small sample) | 0 | 0.00 | - | - | - | - | - |
| 12: 2026-06 to 2026-08 (small sample) | 0 | 0.00 | - | - | - | - | - |

|  | Gross R | Slippage (R) | Fees (R) | Funding (R) | Max drawdown | Longest losing streak | Exposure |
|---|---|---|---|---|---|---|---|
| 1: 2023-09 to 2023-11 (small sample) | - | - | - | - | - | 0 | 0.0% |
| 2: 2023-12 to 2024-02 (small sample) | - | - | - | - | - | 0 | 0.0% |
| 3: 2024-03 to 2024-05 (small sample) | - | - | - | - | - | 0 | 0.0% |
| 4: 2024-06 to 2024-08 (small sample) | - | - | - | - | - | 0 | 0.0% |
| 5: 2024-09 to 2024-11 (small sample) | - | - | - | - | - | 0 | 0.0% |
| 6: 2024-12 to 2025-02 (small sample) | - | - | - | - | - | 0 | 0.0% |
| 7: 2025-03 to 2025-05 (small sample) | - | - | - | - | - | 0 | 0.0% |
| 8: 2025-06 to 2025-08 (small sample) | - | - | - | - | - | 0 | 0.0% |
| 9: 2025-09 to 2025-11 (small sample) | - | - | - | - | - | 0 | 0.0% |
| 10: 2025-12 to 2026-02 (small sample) | - | - | - | - | - | 0 | 0.0% |
| 11: 2026-03 to 2026-05 (small sample) | - | - | - | - | - | 0 | 0.0% |
| 12: 2026-06 to 2026-08 (small sample) | - | - | - | - | - | 0 | 0.0% |

*Small sample means under 30 trades. Don't draw conclusions from it.*

### Skipped signals

None.

### Trades to check

None.

## B-30m, walk-forward

![Equity and drawdown for B-30m, walk-forward](phase-2-development-report-charts/b-30m-walk-forward.png)

### Direction

|  | Trades | Per week | Win rate | Expectancy (R) | 95% range (R) | Expectancy (% of equity) | Profit factor |
|---|---|---|---|---|---|---|---|
| long | 38 | 0.24 | 26.3% | -0.372 | -0.86 to +0.03 | -0.186% | 0.52 |
| short | 57 | 0.36 | 26.3% | -0.245 | -0.72 to +0.46 | -0.122% | 0.68 |

|  | Gross R | Slippage (R) | Fees (R) | Funding (R) | Max drawdown | Longest losing streak | Exposure |
|---|---|---|---|---|---|---|---|
| long | -0.180 | 0.123 | 0.060 | -0.008 | 8.5% | 15 | 0.7% |
| short | +0.031 | 0.225 | 0.057 | +0.006 | 11.5% | 18 | 0.8% |

### Regime at the signal

|  | Trades | Per week | Win rate | Expectancy (R) | 95% range (R) | Expectancy (% of equity) | Profit factor |
|---|---|---|---|---|---|---|---|
| RANGE | 95 | 0.61 | 26.3% | -0.295 | -0.61 to +0.04 | -0.148% | 0.62 |

|  | Gross R | Slippage (R) | Fees (R) | Funding (R) | Max drawdown | Longest losing streak | Exposure |
|---|---|---|---|---|---|---|---|
| RANGE | -0.054 | 0.184 | 0.058 | +0.001 | 14.5% | 15 | 1.5% |

### Coin

|  | Trades | Per week | Win rate | Expectancy (R) | 95% range (R) | Expectancy (% of equity) | Profit factor |
|---|---|---|---|---|---|---|---|
| 1000PEPEUSDT (small sample) | 6 | 0.04 | 33.3% | -0.468 | -1.18 to +0.03 | -0.234% | 0.40 |
| ADAUSDT (small sample) | 7 | 0.04 | 57.1% | +0.898 | -1.14 to +2.43 | +0.449% | 2.85 |
| ARBUSDT (small sample) | 4 | 0.03 | 25.0% | -0.222 | -1.14 to +2.42 | -0.111% | 0.73 |
| AVAXUSDT (small sample) | 5 | 0.03 | 40.0% | +0.052 | -1.11 to +2.51 | +0.026% | 1.09 |
| BLURUSDT (small sample) | 5 | 0.03 | 20.0% | -0.497 | -1.19 to +0.54 | -0.249% | 0.47 |
| BTCUSDT (small sample) | 2 | 0.01 | 50.0% | -0.165 | -1.16 to +0.83 | -0.083% | 0.71 |
| DOGEUSDT (small sample) | 2 | 0.01 | 50.0% | +0.251 | -0.27 to +0.77 | +0.126% | 2.87 |
| DOTUSDT (small sample) | 4 | 0.03 | 0.0% | -0.916 | -1.16 to -0.22 | -0.458% | 0.00 |
| DYDXUSDT (small sample) | 3 | 0.02 | 0.0% | -1.242 | -1.47 to -1.13 | -0.621% | 0.00 |
| ENSUSDT (small sample) | 2 | 0.01 | 0.0% | -0.957 | -1.24 to -0.67 | -0.479% | 0.00 |
| ETCUSDT (small sample) | 1 | 0.01 | 100.0% | +1.064 | - | +0.532% | undefined |
| ETHUSDT (small sample) | 2 | 0.01 | 0.0% | -1.140 | -1.14 to -1.13 | -0.570% | 0.00 |
| FILUSDT (small sample) | 3 | 0.02 | 66.7% | +0.989 | -0.04 to +1.50 | +0.494% | 70.12 |
| INJUSDT (small sample) | 7 | 0.04 | 14.3% | -0.613 | -1.11 to +0.61 | -0.307% | 0.35 |
| LINKUSDT (small sample) | 4 | 0.03 | 50.0% | +0.986 | -1.11 to +3.81 | +0.493% | 2.78 |
| MATICUSDT (small sample) | 5 | 0.03 | 40.0% | +0.247 | -1.12 to +3.49 | +0.124% | 1.37 |
| NEARUSDT (small sample) | 3 | 0.02 | 33.3% | +0.002 | -1.11 to +0.56 | +0.001% | 1.00 |
| OPUSDT (small sample) | 4 | 0.03 | 0.0% | -1.208 | -1.24 to -1.10 | -0.604% | 0.00 |
| RUNEUSDT (small sample) | 2 | 0.01 | 50.0% | -0.131 | -1.09 to +0.83 | -0.066% | 0.76 |
| SEIUSDT (small sample) | 6 | 0.04 | 16.7% | -0.614 | -1.12 to -0.09 | -0.307% | 0.13 |
| SOLUSDT (small sample) | 4 | 0.03 | 25.0% | -0.039 | -1.19 to +2.31 | -0.020% | 0.94 |
| SUIUSDT (small sample) | 2 | 0.01 | 0.0% | -1.152 | -1.16 to -1.14 | -0.576% | 0.00 |
| TIAUSDT (small sample) | 4 | 0.03 | 0.0% | -1.112 | -1.16 to -1.10 | -0.556% | 0.00 |
| TRBUSDT (small sample) | 3 | 0.02 | 0.0% | -1.108 | -1.12 to -1.09 | -0.554% | 0.00 |
| WLDUSDT (small sample) | 4 | 0.03 | 0.0% | -1.052 | -1.69 to -0.26 | -0.526% | 0.00 |
| XRPUSDT (small sample) | 1 | 0.01 | 100.0% | +1.269 | - | +0.635% | undefined |

|  | Gross R | Slippage (R) | Fees (R) | Funding (R) | Max drawdown | Longest losing streak | Exposure |
|---|---|---|---|---|---|---|---|
| 1000PEPEUSDT (small sample) | -0.256 | 0.157 | 0.057 | +0.003 | 2.4% | 3 | 0.2% |
| ADAUSDT (small sample) | +1.285 | 0.314 | 0.063 | -0.010 | 0.8% | 1 | 0.1% |
| ARBUSDT (small sample) | -0.084 | 0.091 | 0.046 | -0.001 | 1.5% | 3 | 0.1% |
| AVAXUSDT (small sample) | +0.196 | 0.108 | 0.059 | +0.023 | 1.5% | 3 | 0.2% |
| BLURUSDT (small sample) | -0.259 | 0.179 | 0.062 | +0.003 | 1.8% | 3 | 0.1% |
| BTCUSDT (small sample) | +0.012 | 0.074 | 0.098 | -0.004 | 0.6% | 1 | 0.1% |
| DOGEUSDT (small sample) | +0.463 | 0.151 | 0.081 | +0.020 | 0.9% | 1 | 0.1% |
| DOTUSDT (small sample) | -0.720 | 0.133 | 0.067 | +0.005 | 2.1% | 4 | 0.1% |
| DYDXUSDT (small sample) | -0.943 | 0.227 | 0.057 | -0.016 | 2.0% | 3 | 0.1% |
| ENSUSDT (small sample) | -0.726 | 0.186 | 0.047 | +0.002 | 1.2% | 2 | 0.1% |
| ETCUSDT (small sample) | +1.260 | 0.106 | 0.074 | -0.015 | 0.9% | 0 | 0.0% |
| ETHUSDT (small sample) | -0.961 | 0.090 | 0.084 | -0.004 | 1.1% | 2 | 0.0% |
| FILUSDT (small sample) | +1.231 | 0.172 | 0.061 | -0.008 | 0.8% | 1 | 0.1% |
| INJUSDT (small sample) | -0.435 | 0.126 | 0.055 | +0.002 | 2.0% | 3 | 0.1% |
| LINKUSDT (small sample) | +1.555 | 0.506 | 0.062 | +0.000 | 1.0% | 1 | 0.1% |
| MATICUSDT (small sample) | +0.621 | 0.318 | 0.055 | -0.000 | 1.3% | 2 | 0.1% |
| NEARUSDT (small sample) | +0.220 | 0.170 | 0.047 | -0.001 | 0.9% | 1 | 0.1% |
| OPUSDT (small sample) | -0.952 | 0.209 | 0.055 | +0.009 | 2.7% | 4 | 0.1% |
| RUNEUSDT (small sample) | +0.146 | 0.237 | 0.047 | +0.007 | 0.8% | 1 | 0.1% |
| SEIUSDT (small sample) | -0.453 | 0.117 | 0.046 | +0.002 | 2.0% | 3 | 0.2% |
| SOLUSDT (small sample) | +0.154 | 0.123 | 0.073 | +0.002 | 1.0% | 2 | 0.1% |
| SUIUSDT (small sample) | -0.949 | 0.136 | 0.068 | +0.000 | 1.1% | 2 | 0.0% |
| TIAUSDT (small sample) | -0.949 | 0.113 | 0.053 | +0.003 | 2.0% | 4 | 0.0% |
| TRBUSDT (small sample) | -0.953 | 0.107 | 0.041 | -0.008 | 1.9% | 3 | 0.0% |
| WLDUSDT (small sample) | -0.738 | 0.266 | 0.043 | -0.004 | 2.3% | 4 | 0.1% |
| XRPUSDT (small sample) | +1.449 | 0.079 | 0.091 | -0.009 | 0.5% | 0 | 0.0% |

*Small sample means under 30 trades. Don't draw conclusions from it.*

### Year of entry

|  | Trades | Per week | Win rate | Expectancy (R) | 95% range (R) | Expectancy (% of equity) | Profit factor |
|---|---|---|---|---|---|---|---|
| 2023 | 31 | 0.20 | 22.6% | -0.514 | -1.03 to -0.02 | -0.257% | 0.40 |
| 2024 | 64 | 0.41 | 28.1% | -0.190 | -0.67 to +0.58 | -0.095% | 0.74 |

|  | Gross R | Slippage (R) | Fees (R) | Funding (R) | Max drawdown | Longest losing streak | Exposure |
|---|---|---|---|---|---|---|---|
| 2023 | -0.282 | 0.175 | 0.060 | +0.002 | 8.3% | 7 | 0.5% |
| 2024 | +0.057 | 0.188 | 0.058 | -0.000 | 12.0% | 15 | 1.1% |

### Walk-forward fold

|  | Trades | Per week | Win rate | Expectancy (R) | 95% range (R) | Expectancy (% of equity) | Profit factor |
|---|---|---|---|---|---|---|---|
| 1: 2023-09 to 2023-11 (small sample) | 0 | 0.00 | - | - | - | - | - |
| 2: 2023-12 to 2024-02 | 95 | 7.31 | 26.3% | -0.295 | -0.59 to +0.03 | -0.148% | 0.62 |
| 3: 2024-03 to 2024-05 (small sample) | 0 | 0.00 | - | - | - | - | - |
| 4: 2024-06 to 2024-08 (small sample) | 0 | 0.00 | - | - | - | - | - |
| 5: 2024-09 to 2024-11 (small sample) | 0 | 0.00 | - | - | - | - | - |
| 6: 2024-12 to 2025-02 (small sample) | 0 | 0.00 | - | - | - | - | - |
| 7: 2025-03 to 2025-05 (small sample) | 0 | 0.00 | - | - | - | - | - |
| 8: 2025-06 to 2025-08 (small sample) | 0 | 0.00 | - | - | - | - | - |
| 9: 2025-09 to 2025-11 (small sample) | 0 | 0.00 | - | - | - | - | - |
| 10: 2025-12 to 2026-02 (small sample) | 0 | 0.00 | - | - | - | - | - |
| 11: 2026-03 to 2026-05 (small sample) | 0 | 0.00 | - | - | - | - | - |
| 12: 2026-06 to 2026-08 (small sample) | 0 | 0.00 | - | - | - | - | - |

|  | Gross R | Slippage (R) | Fees (R) | Funding (R) | Max drawdown | Longest losing streak | Exposure |
|---|---|---|---|---|---|---|---|
| 1: 2023-09 to 2023-11 (small sample) | - | - | - | - | - | 0 | 0.0% |
| 2: 2023-12 to 2024-02 | -0.054 | 0.184 | 0.058 | +0.001 | 14.5% | 15 | 18.3% |
| 3: 2024-03 to 2024-05 (small sample) | - | - | - | - | - | 0 | 0.0% |
| 4: 2024-06 to 2024-08 (small sample) | - | - | - | - | - | 0 | 0.0% |
| 5: 2024-09 to 2024-11 (small sample) | - | - | - | - | - | 0 | 0.0% |
| 6: 2024-12 to 2025-02 (small sample) | - | - | - | - | - | 0 | 0.0% |
| 7: 2025-03 to 2025-05 (small sample) | - | - | - | - | - | 0 | 0.0% |
| 8: 2025-06 to 2025-08 (small sample) | - | - | - | - | - | 0 | 0.0% |
| 9: 2025-09 to 2025-11 (small sample) | - | - | - | - | - | 0 | 0.0% |
| 10: 2025-12 to 2026-02 (small sample) | - | - | - | - | - | 0 | 0.0% |
| 11: 2026-03 to 2026-05 (small sample) | - | - | - | - | - | 0 | 0.0% |
| 12: 2026-06 to 2026-08 (small sample) | - | - | - | - | - | 0 | 0.0% |

*Small sample means under 30 trades. Don't draw conclusions from it.*

### Skipped signals

| Reason | Signals |
|---|---|
| costs too high | 333 |
| too many positions in this direction | 18 |
| already in this coin | 8 |
| stop too close or too far | 1 |

### Trades to check

None.

## B-1h, walk-forward

![Equity and drawdown for B-1h, walk-forward](phase-2-development-report-charts/b-1h-walk-forward.png)

### Direction

|  | Trades | Per week | Win rate | Expectancy (R) | 95% range (R) | Expectancy (% of equity) | Profit factor |
|---|---|---|---|---|---|---|---|
| long | 150 | 0.96 | 32.7% | -0.089 | -0.37 to +0.18 | -0.045% | 0.87 |
| short | 240 | 1.53 | 33.3% | -0.101 | -0.37 to +0.15 | -0.050% | 0.85 |

|  | Gross R | Slippage (R) | Fees (R) | Funding (R) | Max drawdown | Longest losing streak | Exposure |
|---|---|---|---|---|---|---|---|
| long | +0.044 | 0.086 | 0.043 | -0.004 | 8.7% | 13 | 4.0% |
| short | +0.035 | 0.093 | 0.045 | +0.002 | 23.5% | 18 | 5.5% |

### Regime at the signal

|  | Trades | Per week | Win rate | Expectancy (R) | 95% range (R) | Expectancy (% of equity) | Profit factor |
|---|---|---|---|---|---|---|---|
| RANGE | 390 | 2.49 | 33.1% | -0.096 | -0.27 to +0.09 | -0.048% | 0.86 |

|  | Gross R | Slippage (R) | Fees (R) | Funding (R) | Max drawdown | Longest losing streak | Exposure |
|---|---|---|---|---|---|---|---|
| RANGE | +0.038 | 0.090 | 0.044 | -0.000 | 27.7% | 20 | 8.9% |

### Coin

|  | Trades | Per week | Win rate | Expectancy (R) | 95% range (R) | Expectancy (% of equity) | Profit factor |
|---|---|---|---|---|---|---|---|
| 1000BONKUSDT (small sample) | 8 | 0.05 | 37.5% | -0.242 | -1.10 to +1.59 | -0.121% | 0.65 |
| 1000PEPEUSDT (small sample) | 17 | 0.11 | 29.4% | -0.361 | -0.93 to +0.44 | -0.181% | 0.54 |
| 1000SATSUSDT (small sample) | 10 | 0.06 | 10.0% | -0.970 | -1.13 to -0.73 | -0.485% | 0.03 |
| 1000SHIBUSDT (small sample) | 9 | 0.06 | 44.4% | +0.522 | -1.03 to +1.87 | +0.261% | 1.99 |
| AAVEUSDT (small sample) | 9 | 0.06 | 11.1% | -0.733 | -1.10 to -0.02 | -0.367% | 0.14 |
| ADAUSDT (small sample) | 9 | 0.06 | 55.6% | +0.732 | -0.43 to +2.18 | +0.366% | 3.30 |
| APTUSDT (small sample) | 4 | 0.03 | 25.0% | -0.356 | -1.16 to +0.86 | -0.178% | 0.38 |
| AVAXUSDT (small sample) | 13 | 0.08 | 46.2% | +0.376 | -0.43 to +1.20 | +0.188% | 1.78 |
| BNBUSDT (small sample) | 12 | 0.08 | 41.7% | +0.005 | -0.70 to +0.82 | +0.003% | 1.01 |
| BOMEUSDT (small sample) | 8 | 0.05 | 25.0% | -0.339 | -1.11 to +1.19 | -0.170% | 0.58 |
| BTCUSDT (small sample) | 23 | 0.15 | 30.4% | -0.386 | -0.86 to +0.17 | -0.193% | 0.49 |
| CRVUSDT (small sample) | 1 | 0.01 | 100.0% | +0.007 | - | +0.004% | undefined |
| DOGEUSDT (small sample) | 14 | 0.09 | 50.0% | +0.292 | -0.43 to +1.16 | +0.146% | 1.61 |
| ENAUSDT (small sample) | 14 | 0.09 | 35.7% | -0.093 | -0.95 to +0.81 | -0.047% | 0.86 |
| ETHUSDT (small sample) | 17 | 0.11 | 47.1% | +0.497 | -0.21 to +1.20 | +0.249% | 2.00 |
| FETUSDT (small sample) | 8 | 0.05 | 12.5% | -0.792 | -1.18 to -0.25 | -0.396% | 0.19 |
| FTMUSDT (small sample) | 9 | 0.06 | 44.4% | +0.249 | -1.10 to +1.59 | +0.124% | 1.40 |
| HBARUSDT (small sample) | 2 | 0.01 | 0.0% | -1.117 | -1.16 to -1.07 | -0.558% | 0.00 |
| LINKUSDT (small sample) | 3 | 0.02 | 33.3% | +0.013 | -1.32 to +0.68 | +0.006% | 1.02 |
| LTCUSDT (small sample) | 5 | 0.03 | 20.0% | -0.388 | -1.14 to +1.28 | -0.194% | 0.56 |
| MEWUSDT (small sample) | 4 | 0.03 | 25.0% | -0.014 | -1.06 to +1.03 | -0.007% | 0.98 |
| NEARUSDT (small sample) | 4 | 0.03 | 0.0% | -0.977 | - | -0.489% | 0.00 |
| NEIROUSDT (small sample) | 3 | 0.02 | 66.7% | +1.231 | -1.11 to +2.46 | +0.615% | 4.33 |
| NOTUSDT (small sample) | 2 | 0.01 | 50.0% | +0.631 | -1.11 to +2.37 | +0.315% | 2.13 |
| ORDIUSDT (small sample) | 13 | 0.08 | 30.8% | -0.129 | -0.88 to +0.43 | -0.064% | 0.80 |
| PEOPLEUSDT (small sample) | 5 | 0.03 | 40.0% | -0.499 | -1.14 to +0.58 | -0.250% | 0.25 |
| SAGAUSDT (small sample) | 4 | 0.03 | 25.0% | +0.226 | -0.22 to +0.67 | +0.113% | 1.60 |
| SOLUSDT (small sample) | 27 | 0.17 | 33.3% | -0.069 | -0.58 to +0.51 | -0.035% | 0.90 |
| SUIUSDT (small sample) | 28 | 0.18 | 21.4% | -0.308 | -0.67 to +0.04 | -0.154% | 0.59 |
| TIAUSDT (small sample) | 14 | 0.09 | 35.7% | +0.169 | -0.83 to +1.27 | +0.085% | 1.24 |
| TONUSDT (small sample) | 3 | 0.02 | 33.3% | +0.065 | -1.18 to +2.43 | +0.032% | 1.09 |
| TURBOUSDT (small sample) | 1 | 0.01 | 0.0% | -1.126 | - | -0.563% | 0.00 |
| UXLINKUSDT (small sample) | 5 | 0.03 | 40.0% | +0.307 | -1.09 to +2.48 | +0.154% | 1.46 |
| WIFUSDT (small sample) | 29 | 0.19 | 34.5% | -0.190 | -0.72 to +0.42 | -0.095% | 0.73 |
| WLDUSDT (small sample) | 27 | 0.17 | 29.6% | -0.047 | -0.51 to +0.52 | -0.023% | 0.93 |
| XLMUSDT (small sample) | 5 | 0.03 | 40.0% | +0.237 | -1.06 to +1.97 | +0.119% | 1.37 |
| XRPUSDT (small sample) | 21 | 0.13 | 33.3% | -0.193 | -0.85 to +0.51 | -0.097% | 0.73 |

|  | Gross R | Slippage (R) | Fees (R) | Funding (R) | Max drawdown | Longest losing streak | Exposure |
|---|---|---|---|---|---|---|---|
| 1000BONKUSDT (small sample) | -0.119 | 0.088 | 0.035 | -0.001 | 1.7% | 3 | 0.3% |
| 1000PEPEUSDT (small sample) | -0.208 | 0.106 | 0.049 | +0.002 | 4.4% | 6 | 0.7% |
| 1000SATSUSDT (small sample) | -0.837 | 0.098 | 0.035 | -0.001 | 5.1% | 9 | 0.3% |
| 1000SHIBUSDT (small sample) | +0.676 | 0.111 | 0.045 | +0.002 | 1.7% | 4 | 0.3% |
| AAVEUSDT (small sample) | -0.597 | 0.092 | 0.042 | -0.002 | 3.9% | 8 | 0.5% |
| ADAUSDT (small sample) | +0.875 | 0.099 | 0.041 | -0.003 | 0.8% | 2 | 0.5% |
| APTUSDT (small sample) | -0.254 | 0.075 | 0.030 | +0.003 | 1.2% | 2 | 0.2% |
| AVAXUSDT (small sample) | +0.522 | 0.087 | 0.052 | -0.007 | 1.3% | 3 | 0.7% |
| BNBUSDT (small sample) | +0.151 | 0.081 | 0.064 | -0.001 | 1.4% | 2 | 0.7% |
| BOMEUSDT (small sample) | -0.188 | 0.120 | 0.037 | +0.005 | 2.6% | 3 | 0.4% |
| BTCUSDT (small sample) | -0.239 | 0.073 | 0.076 | +0.002 | 4.8% | 9 | 1.0% |
| CRVUSDT (small sample) | +0.093 | 0.056 | 0.027 | -0.002 | 0.6% | 0 | 0.1% |
| DOGEUSDT (small sample) | +0.426 | 0.084 | 0.047 | -0.002 | 2.2% | 6 | 0.6% |
| ENAUSDT (small sample) | +0.015 | 0.076 | 0.027 | -0.006 | 3.7% | 6 | 0.7% |
| ETHUSDT (small sample) | +0.647 | 0.084 | 0.065 | -0.001 | 1.7% | 3 | 0.8% |
| FETUSDT (small sample) | -0.648 | 0.105 | 0.043 | +0.003 | 3.5% | 6 | 0.4% |
| FTMUSDT (small sample) | +0.402 | 0.107 | 0.048 | +0.002 | 2.0% | 3 | 0.4% |
| HBARUSDT (small sample) | -0.960 | 0.100 | 0.057 | +0.000 | 1.1% | 2 | 0.0% |
| LINKUSDT (small sample) | +0.215 | 0.158 | 0.045 | +0.001 | 1.2% | 2 | 0.1% |
| LTCUSDT (small sample) | -0.265 | 0.080 | 0.042 | -0.001 | 1.3% | 3 | 0.1% |
| MEWUSDT (small sample) | +0.097 | 0.084 | 0.028 | +0.002 | 1.1% | 2 | 0.2% |
| NEARUSDT (small sample) | -0.829 | 0.104 | 0.046 | +0.001 | 2.0% | 4 | 0.1% |
| NEIROUSDT (small sample) | +1.416 | 0.150 | 0.036 | +0.001 | 0.4% | 1 | 0.0% |
| NOTUSDT (small sample) | +0.785 | 0.120 | 0.034 | -0.001 | 0.7% | 1 | 0.0% |
| ORDIUSDT (small sample) | +0.034 | 0.119 | 0.043 | -0.001 | 1.9% | 4 | 0.6% |
| PEOPLEUSDT (small sample) | -0.391 | 0.080 | 0.028 | +0.001 | 1.7% | 2 | 0.2% |
| SAGAUSDT (small sample) | +0.324 | 0.067 | 0.024 | -0.006 | 0.7% | 2 | 0.3% |
| SOLUSDT (small sample) | +0.069 | 0.083 | 0.055 | -0.000 | 4.2% | 7 | 1.2% |
| SUIUSDT (small sample) | -0.188 | 0.082 | 0.037 | +0.000 | 5.0% | 11 | 1.1% |
| TIAUSDT (small sample) | +0.291 | 0.089 | 0.038 | +0.005 | 1.7% | 3 | 0.5% |
| TONUSDT (small sample) | +0.241 | 0.119 | 0.063 | +0.006 | 1.0% | 1 | 0.1% |
| TURBOUSDT (small sample) | -0.963 | 0.133 | 0.030 | +0.000 | 0.5% | 1 | 0.0% |
| UXLINKUSDT (small sample) | +0.468 | 0.116 | 0.044 | -0.001 | 1.6% | 3 | 0.1% |
| WIFUSDT (small sample) | -0.074 | 0.084 | 0.030 | -0.002 | 5.9% | 13 | 1.4% |
| WLDUSDT (small sample) | +0.074 | 0.088 | 0.033 | +0.000 | 3.1% | 6 | 1.1% |
| XLMUSDT (small sample) | +0.362 | 0.093 | 0.032 | -0.000 | 0.9% | 2 | 0.2% |
| XRPUSDT (small sample) | -0.071 | 0.077 | 0.045 | -0.000 | 3.7% | 4 | 0.7% |

*Small sample means under 30 trades. Don't draw conclusions from it.*

### Year of entry

|  | Trades | Per week | Win rate | Expectancy (R) | 95% range (R) | Expectancy (% of equity) | Profit factor |
|---|---|---|---|---|---|---|---|
| 2024 | 285 | 1.82 | 30.2% | -0.199 | -0.40 to +0.01 | -0.100% | 0.72 |
| 2025 | 105 | 0.67 | 41.0% | +0.183 | -0.14 to +0.50 | +0.091% | 1.30 |

|  | Gross R | Slippage (R) | Fees (R) | Funding (R) | Max drawdown | Longest losing streak | Exposure |
|---|---|---|---|---|---|---|---|
| 2024 | -0.066 | 0.090 | 0.043 | +0.000 | 26.3% | 20 | 6.5% |
| 2025 | +0.322 | 0.090 | 0.047 | -0.001 | 7.3% | 12 | 2.3% |

### Walk-forward fold

|  | Trades | Per week | Win rate | Expectancy (R) | 95% range (R) | Expectancy (% of equity) | Profit factor |
|---|---|---|---|---|---|---|---|
| 1: 2023-09 to 2023-11 (small sample) | 0 | 0.00 | - | - | - | - | - |
| 2: 2023-12 to 2024-02 (small sample) | 0 | 0.00 | - | - | - | - | - |
| 3: 2024-03 to 2024-05 (small sample) | 0 | 0.00 | - | - | - | - | - |
| 4: 2024-06 to 2024-08 (small sample) | 0 | 0.00 | - | - | - | - | - |
| 5: 2024-09 to 2024-11 | 206 | 15.85 | 31.6% | -0.172 | -0.38 to +0.01 | -0.086% | 0.76 |
| 6: 2024-12 to 2025-02 | 184 | 14.31 | 34.8% | -0.012 | -0.31 to +0.32 | -0.006% | 0.98 |
| 7: 2025-03 to 2025-05 (small sample) | 0 | 0.00 | - | - | - | - | - |
| 8: 2025-06 to 2025-08 (small sample) | 0 | 0.00 | - | - | - | - | - |
| 9: 2025-09 to 2025-11 (small sample) | 0 | 0.00 | - | - | - | - | - |
| 10: 2025-12 to 2026-02 (small sample) | 0 | 0.00 | - | - | - | - | - |
| 11: 2026-03 to 2026-05 (small sample) | 0 | 0.00 | - | - | - | - | - |
| 12: 2026-06 to 2026-08 (small sample) | 0 | 0.00 | - | - | - | - | - |

|  | Gross R | Slippage (R) | Fees (R) | Funding (R) | Max drawdown | Longest losing streak | Exposure |
|---|---|---|---|---|---|---|---|
| 1: 2023-09 to 2023-11 (small sample) | - | - | - | - | - | 0 | 0.0% |
| 2: 2023-12 to 2024-02 (small sample) | - | - | - | - | - | 0 | 0.0% |
| 3: 2024-03 to 2024-05 (small sample) | - | - | - | - | - | 0 | 0.0% |
| 4: 2024-06 to 2024-08 (small sample) | - | - | - | - | - | 0 | 0.0% |
| 5: 2024-09 to 2024-11 | -0.035 | 0.093 | 0.044 | +0.000 | 18.0% | 12 | 58.6% |
| 6: 2024-12 to 2025-02 | +0.120 | 0.087 | 0.044 | -0.001 | 12.3% | 20 | 48.5% |
| 7: 2025-03 to 2025-05 (small sample) | - | - | - | - | - | 0 | 0.0% |
| 8: 2025-06 to 2025-08 (small sample) | - | - | - | - | - | 0 | 0.0% |
| 9: 2025-09 to 2025-11 (small sample) | - | - | - | - | - | 0 | 0.0% |
| 10: 2025-12 to 2026-02 (small sample) | - | - | - | - | - | 0 | 0.0% |
| 11: 2026-03 to 2026-05 (small sample) | - | - | - | - | - | 0 | 0.0% |
| 12: 2026-06 to 2026-08 (small sample) | - | - | - | - | - | 0 | 0.0% |

*Small sample means under 30 trades. Don't draw conclusions from it.*

### Skipped signals

| Reason | Signals |
|---|---|
| too many positions in this direction | 244 |
| already in this coin | 108 |
| costs too high | 31 |
| too much open risk | 3 |
| stop too close or too far | 3 |

### Trades to check

| Flag | Trades |
|---|---|
| gap past stop | 1 |

## C-30m, walk-forward

![Equity and drawdown for C-30m, walk-forward](phase-2-development-report-charts/c-30m-walk-forward.png)

**No trades.**

### Walk-forward fold

|  | Trades | Per week | Win rate | Expectancy (R) | 95% range (R) | Expectancy (% of equity) | Profit factor |
|---|---|---|---|---|---|---|---|
| 1: 2023-09 to 2023-11 (small sample) | 0 | 0.00 | - | - | - | - | - |
| 2: 2023-12 to 2024-02 (small sample) | 0 | 0.00 | - | - | - | - | - |
| 3: 2024-03 to 2024-05 (small sample) | 0 | 0.00 | - | - | - | - | - |
| 4: 2024-06 to 2024-08 (small sample) | 0 | 0.00 | - | - | - | - | - |
| 5: 2024-09 to 2024-11 (small sample) | 0 | 0.00 | - | - | - | - | - |
| 6: 2024-12 to 2025-02 (small sample) | 0 | 0.00 | - | - | - | - | - |
| 7: 2025-03 to 2025-05 (small sample) | 0 | 0.00 | - | - | - | - | - |
| 8: 2025-06 to 2025-08 (small sample) | 0 | 0.00 | - | - | - | - | - |
| 9: 2025-09 to 2025-11 (small sample) | 0 | 0.00 | - | - | - | - | - |
| 10: 2025-12 to 2026-02 (small sample) | 0 | 0.00 | - | - | - | - | - |
| 11: 2026-03 to 2026-05 (small sample) | 0 | 0.00 | - | - | - | - | - |
| 12: 2026-06 to 2026-08 (small sample) | 0 | 0.00 | - | - | - | - | - |

|  | Gross R | Slippage (R) | Fees (R) | Funding (R) | Max drawdown | Longest losing streak | Exposure |
|---|---|---|---|---|---|---|---|
| 1: 2023-09 to 2023-11 (small sample) | - | - | - | - | - | 0 | 0.0% |
| 2: 2023-12 to 2024-02 (small sample) | - | - | - | - | - | 0 | 0.0% |
| 3: 2024-03 to 2024-05 (small sample) | - | - | - | - | - | 0 | 0.0% |
| 4: 2024-06 to 2024-08 (small sample) | - | - | - | - | - | 0 | 0.0% |
| 5: 2024-09 to 2024-11 (small sample) | - | - | - | - | - | 0 | 0.0% |
| 6: 2024-12 to 2025-02 (small sample) | - | - | - | - | - | 0 | 0.0% |
| 7: 2025-03 to 2025-05 (small sample) | - | - | - | - | - | 0 | 0.0% |
| 8: 2025-06 to 2025-08 (small sample) | - | - | - | - | - | 0 | 0.0% |
| 9: 2025-09 to 2025-11 (small sample) | - | - | - | - | - | 0 | 0.0% |
| 10: 2025-12 to 2026-02 (small sample) | - | - | - | - | - | 0 | 0.0% |
| 11: 2026-03 to 2026-05 (small sample) | - | - | - | - | - | 0 | 0.0% |
| 12: 2026-06 to 2026-08 (small sample) | - | - | - | - | - | 0 | 0.0% |

*Small sample means under 30 trades. Don't draw conclusions from it.*

### Skipped signals

None.

### Trades to check

None.

## C-1h, walk-forward

![Equity and drawdown for C-1h, walk-forward](phase-2-development-report-charts/c-1h-walk-forward.png)

**No trades.**

### Walk-forward fold

|  | Trades | Per week | Win rate | Expectancy (R) | 95% range (R) | Expectancy (% of equity) | Profit factor |
|---|---|---|---|---|---|---|---|
| 1: 2023-09 to 2023-11 (small sample) | 0 | 0.00 | - | - | - | - | - |
| 2: 2023-12 to 2024-02 (small sample) | 0 | 0.00 | - | - | - | - | - |
| 3: 2024-03 to 2024-05 (small sample) | 0 | 0.00 | - | - | - | - | - |
| 4: 2024-06 to 2024-08 (small sample) | 0 | 0.00 | - | - | - | - | - |
| 5: 2024-09 to 2024-11 (small sample) | 0 | 0.00 | - | - | - | - | - |
| 6: 2024-12 to 2025-02 (small sample) | 0 | 0.00 | - | - | - | - | - |
| 7: 2025-03 to 2025-05 (small sample) | 0 | 0.00 | - | - | - | - | - |
| 8: 2025-06 to 2025-08 (small sample) | 0 | 0.00 | - | - | - | - | - |
| 9: 2025-09 to 2025-11 (small sample) | 0 | 0.00 | - | - | - | - | - |
| 10: 2025-12 to 2026-02 (small sample) | 0 | 0.00 | - | - | - | - | - |
| 11: 2026-03 to 2026-05 (small sample) | 0 | 0.00 | - | - | - | - | - |
| 12: 2026-06 to 2026-08 (small sample) | 0 | 0.00 | - | - | - | - | - |

|  | Gross R | Slippage (R) | Fees (R) | Funding (R) | Max drawdown | Longest losing streak | Exposure |
|---|---|---|---|---|---|---|---|
| 1: 2023-09 to 2023-11 (small sample) | - | - | - | - | - | 0 | 0.0% |
| 2: 2023-12 to 2024-02 (small sample) | - | - | - | - | - | 0 | 0.0% |
| 3: 2024-03 to 2024-05 (small sample) | - | - | - | - | - | 0 | 0.0% |
| 4: 2024-06 to 2024-08 (small sample) | - | - | - | - | - | 0 | 0.0% |
| 5: 2024-09 to 2024-11 (small sample) | - | - | - | - | - | 0 | 0.0% |
| 6: 2024-12 to 2025-02 (small sample) | - | - | - | - | - | 0 | 0.0% |
| 7: 2025-03 to 2025-05 (small sample) | - | - | - | - | - | 0 | 0.0% |
| 8: 2025-06 to 2025-08 (small sample) | - | - | - | - | - | 0 | 0.0% |
| 9: 2025-09 to 2025-11 (small sample) | - | - | - | - | - | 0 | 0.0% |
| 10: 2025-12 to 2026-02 (small sample) | - | - | - | - | - | 0 | 0.0% |
| 11: 2026-03 to 2026-05 (small sample) | - | - | - | - | - | 0 | 0.0% |
| 12: 2026-06 to 2026-08 (small sample) | - | - | - | - | - | 0 | 0.0% |

*Small sample means under 30 trades. Don't draw conclusions from it.*

### Skipped signals

None.

### Trades to check

None.

## Cost and portfolio tests

These use the same chosen variants and entry rules. Only the later-entry test is a promotion rule. Higher slippage changes fills, including exits and targets, but not whether the cost rule allows an entry. Trades can still change, because results affect position sizes and open positions. Without portfolio limits, each signal is sized from the starting equity.

| Strategy | Test | Trades | Per week | Win rate | Expectancy | 95% range | Profit factor | Max drawdown |
|---|---|---|---|---|---|---|---|---|
| A-1h | Normal | 0 (small sample) | 0.00 | - | - | - | - | - |
| A-1h | Entry 15 minutes later | 0 (small sample) | 0.00 | - | - | - | - | - |
| A-1h | 2x slippage | 0 (small sample) | 0.00 | - | - | - | - | - |
| A-1h | 3x slippage | 0 (small sample) | 0.00 | - | - | - | - | - |
| A-1h | Without portfolio limits | 0 (small sample) | 0.00 | - | - | - | - | - |
| B-30m | Normal | 95 | 0.61 | 26.3% | -0.295R | -0.61 to +0.04 | 0.62 | 14.5% |
| B-30m | Entry 15 minutes later | 115 | 0.73 | 20.0% | -0.585R | -0.75 to -0.36 | 0.33 | 29.7% |
| B-30m | 2x slippage | 95 | 0.61 | 26.3% | -0.363R | -0.72 to +0.08 | 0.58 | 17.2% |
| B-30m | 3x slippage | 100 | 0.64 | 25.0% | -0.664R | -0.87 to -0.47 | 0.32 | 29.1% |
| B-30m | Without portfolio limits | 108 | 0.69 | 25.0% | -0.320R | -0.64 to +0.07 | 0.59 | 18.4% |
| B-1h | Normal | 390 | 2.49 | 33.1% | -0.096R | -0.27 to +0.09 | 0.86 | 27.7% |
| B-1h | Entry 15 minutes later | 354 | 2.26 | 34.2% | -0.061R | -0.25 to +0.12 | 0.91 | 22.1% |
| B-1h | 2x slippage | 389 | 2.48 | 31.9% | -0.188R | -0.37 to -0.00 | 0.75 | 37.8% |
| B-1h | 3x slippage | 388 | 2.48 | 30.2% | -0.284R | -0.46 to -0.10 | 0.65 | 47.0% |
| B-1h | Without portfolio limits | 711 | 4.54 | 34.0% | -0.069R | -0.25 to +0.11 | 0.90 | 49.6% |
| C-30m | Normal | 0 (small sample) | 0.00 | - | - | - | - | - |
| C-30m | Entry 15 minutes later | 0 (small sample) | 0.00 | - | - | - | - | - |
| C-30m | 2x slippage | 0 (small sample) | 0.00 | - | - | - | - | - |
| C-30m | 3x slippage | 0 (small sample) | 0.00 | - | - | - | - | - |
| C-30m | Without portfolio limits | 0 (small sample) | 0.00 | - | - | - | - | - |
| C-1h | Normal | 0 (small sample) | 0.00 | - | - | - | - | - |
| C-1h | Entry 15 minutes later | 0 (small sample) | 0.00 | - | - | - | - | - |
| C-1h | 2x slippage | 0 (small sample) | 0.00 | - | - | - | - | - |
| C-1h | 3x slippage | 0 (small sample) | 0.00 | - | - | - | - | - |
| C-1h | Without portfolio limits | 0 (small sample) | 0.00 | - | - | - | - | - |

## Chosen variants

Each fold uses only its training period. A variant needs at least 30 training trades and a result above 0. Otherwise, the strategy doesn't trade that fold. The final row uses the last 6 months before the holdout, and wasn't used for these results.

| Test period | A-1h | B-30m | B-1h | C-30m | C-1h |
|---|---|---|---|---|---|
| 1: 2023-09 to 2023-11 | no trades | no trades | no trades | no trades | no trades |
| 2: 2023-12 to 2024-02 | no trades | retest-2.5R | no trades | no trades | no trades |
| 3: 2024-03 to 2024-05 | no trades | no trades | no trades | no trades | no trades |
| 4: 2024-06 to 2024-08 | no trades | no trades | no trades | no trades | no trades |
| 5: 2024-09 to 2024-11 | no trades | no trades | immediate-2.5R | no trades | no trades |
| 6: 2024-12 to 2025-02 | no trades | no trades | immediate-2.5R | no trades | no trades |
| 7: 2025-03 to 2025-05 | no trades | no trades | no trades | no trades | no trades |
| 8: 2025-06 to 2025-08 | no trades | no trades | no trades | no trades | no trades |
| 9: 2025-09 to 2025-11 | no trades | no trades | no trades | no trades | no trades |
| 10: 2025-12 to 2026-02 | no trades | no trades | no trades | no trades | no trades |
| 11: 2026-03 to 2026-05 | no trades | no trades | no trades | no trades | no trades |
| 12: 2026-06 to 2026-08 | no trades | no trades | no trades | no trades | no trades |
| **Final (Mar-Aug 2026)** | none | none | none | none | none |

## Do funding and OI filters help?

**These are comparisons only, and can't be promoted.** Each filter chooses its own variants. Within each group, every filter uses the same coins, folds and starting signals. Missing data only turns off its own filter.

> **OI survivorship bias:** verified OI covers only today's 21 coins. Those groups use coins that were on past lists **and** are in today's OI data, so they leave out coins that faded or were delisted. They cover only the latest folds with OI for all of their training.

### Funding, all coins, all signals

| Strategy | Filter | Folds traded | Trades | Per week | Win rate | Expectancy | 95% range | Profit factor | Max drawdown |
|---|---|---|---|---|---|---|---|---|---|
| A-1h | none | 0 of 12 | 0 (small sample) | 0.00 | - | - | - | - | - |
| A-1h | funding | 0 of 12 | 0 (small sample) | 0.00 | - | - | - | - | - |
| B-30m | none | 1 of 12 | 95 | 0.61 | 26.3% | -0.295R | -0.61 to +0.04 | 0.62 | 14.5% |
| B-30m | funding | 1 of 12 | 85 | 0.54 | 28.2% | -0.245R | -0.61 to +0.21 | 0.67 | 12.9% |
| B-1h | none | 2 of 12 | 390 | 2.49 | 33.1% | -0.096R | -0.27 to +0.09 | 0.86 | 27.7% |
| B-1h | funding | 2 of 12 | 351 | 2.24 | 31.1% | -0.218R | -0.39 to -0.06 | 0.69 | 33.5% |
| C-30m | none | 0 of 12 | 0 (small sample) | 0.00 | - | - | - | - | - |
| C-30m | funding | 0 of 12 | 0 (small sample) | 0.00 | - | - | - | - | - |
| C-1h | none | 0 of 12 | 0 (small sample) | 0.00 | - | - | - | - | - |
| C-1h | funding | 0 of 12 | 0 (small sample) | 0.00 | - | - | - | - | - |

### Funding, all coins, only signals with funding

| Strategy | Filter | Folds traded | Trades | Per week | Win rate | Expectancy | 95% range | Profit factor | Max drawdown |
|---|---|---|---|---|---|---|---|---|---|
| A-1h | none | 0 of 12 | 0 (small sample) | 0.00 | - | - | - | - | - |
| A-1h | funding | 0 of 12 | 0 (small sample) | 0.00 | - | - | - | - | - |
| B-30m | none | 1 of 12 | 95 | 0.61 | 26.3% | -0.295R | -0.61 to +0.04 | 0.62 | 14.5% |
| B-30m | funding | 1 of 12 | 85 | 0.54 | 28.2% | -0.245R | -0.61 to +0.21 | 0.67 | 12.9% |
| B-1h | none | 2 of 12 | 390 | 2.49 | 33.1% | -0.096R | -0.27 to +0.09 | 0.86 | 27.7% |
| B-1h | funding | 2 of 12 | 351 | 2.24 | 31.1% | -0.218R | -0.39 to -0.06 | 0.69 | 33.5% |
| C-30m | none | 0 of 12 | 0 (small sample) | 0.00 | - | - | - | - | - |
| C-30m | funding | 0 of 12 | 0 (small sample) | 0.00 | - | - | - | - | - |
| C-1h | none | 0 of 12 | 0 (small sample) | 0.00 | - | - | - | - | - |
| C-1h | funding | 0 of 12 | 0 (small sample) | 0.00 | - | - | - | - | - |

### OI coins, all signals

| Strategy | Filter | Folds traded | Trades | Per week | Win rate | Expectancy | 95% range | Profit factor | Max drawdown |
|---|---|---|---|---|---|---|---|---|---|
| A-1h | none | 0 of 5 | 0 (small sample) | 0.00 | - | - | - | - | - |
| A-1h | funding | 1 of 5 | 173 | 2.65 | 33.5% | -0.147R | -0.41 to +0.12 | 0.79 | 14.9% |
| A-1h | oi | 1 of 5 | 166 | 2.54 | 33.1% | -0.148R | -0.41 to +0.11 | 0.80 | 15.9% |
| A-1h | funding+oi | 1 of 5 | 150 | 2.30 | 33.3% | -0.142R | -0.41 to +0.11 | 0.80 | 15.2% |
| B-30m | none | 0 of 5 | 0 (small sample) | 0.00 | - | - | - | - | - |
| B-30m | funding | 0 of 5 | 0 (small sample) | 0.00 | - | - | - | - | - |
| B-30m | oi | 0 of 5 | 0 (small sample) | 0.00 | - | - | - | - | - |
| B-30m | funding+oi | 0 of 5 | 0 (small sample) | 0.00 | - | - | - | - | - |
| B-1h | none | 3 of 5 | 230 | 3.52 | 36.5% | -0.207R | -0.35 to -0.06 | 0.69 | 23.3% |
| B-1h | funding | 3 of 5 | 304 | 4.66 | 34.9% | -0.222R | -0.39 to -0.06 | 0.68 | 30.8% |
| B-1h | oi | 2 of 5 | 159 | 2.44 | 37.7% | -0.209R | -0.36 to -0.03 | 0.69 | 16.2% |
| B-1h | funding+oi | 1 of 5 | 66 | 1.01 | 34.8% | -0.307R | -0.45 to -0.14 | 0.55 | 10.7% |
| C-30m | none | 0 of 5 | 0 (small sample) | 0.00 | - | - | - | - | - |
| C-30m | funding | 0 of 5 | 0 (small sample) | 0.00 | - | - | - | - | - |
| C-30m | oi | 1 of 5 | 72 | 1.10 | 43.1% | +0.013R | -0.32 to +0.50 | 1.02 | 10.0% |
| C-30m | funding+oi | 1 of 5 | 70 | 1.07 | 41.4% | -0.038R | -0.36 to +0.41 | 0.94 | 10.0% |
| C-1h | none | 0 of 5 | 0 (small sample) | 0.00 | - | - | - | - | - |
| C-1h | funding | 0 of 5 | 0 (small sample) | 0.00 | - | - | - | - | - |
| C-1h | oi | 0 of 5 | 0 (small sample) | 0.00 | - | - | - | - | - |
| C-1h | funding+oi | 1 of 5 | 118 | 1.81 | 43.2% | -0.062R | -0.33 to +0.22 | 0.90 | 10.5% |

### OI coins, only signals with funding and OI

| Strategy | Filter | Folds traded | Trades | Per week | Win rate | Expectancy | 95% range | Profit factor | Max drawdown |
|---|---|---|---|---|---|---|---|---|---|
| A-1h | none | 0 of 5 | 0 (small sample) | 0.00 | - | - | - | - | - |
| A-1h | funding | 1 of 5 | 173 | 2.65 | 33.5% | -0.147R | -0.41 to +0.12 | 0.79 | 14.9% |
| A-1h | oi | 1 of 5 | 166 | 2.54 | 33.1% | -0.148R | -0.41 to +0.11 | 0.80 | 15.9% |
| A-1h | funding+oi | 1 of 5 | 150 | 2.30 | 33.3% | -0.142R | -0.41 to +0.11 | 0.80 | 15.2% |
| B-30m | none | 0 of 5 | 0 (small sample) | 0.00 | - | - | - | - | - |
| B-30m | funding | 0 of 5 | 0 (small sample) | 0.00 | - | - | - | - | - |
| B-30m | oi | 0 of 5 | 0 (small sample) | 0.00 | - | - | - | - | - |
| B-30m | funding+oi | 0 of 5 | 0 (small sample) | 0.00 | - | - | - | - | - |
| B-1h | none | 3 of 5 | 230 | 3.52 | 36.5% | -0.207R | -0.35 to -0.06 | 0.69 | 23.3% |
| B-1h | funding | 3 of 5 | 304 | 4.66 | 34.9% | -0.222R | -0.39 to -0.06 | 0.68 | 30.8% |
| B-1h | oi | 2 of 5 | 159 | 2.44 | 37.7% | -0.209R | -0.36 to -0.03 | 0.69 | 16.2% |
| B-1h | funding+oi | 1 of 5 | 66 | 1.01 | 34.8% | -0.307R | -0.45 to -0.14 | 0.55 | 10.7% |
| C-30m | none | 0 of 5 | 0 (small sample) | 0.00 | - | - | - | - | - |
| C-30m | funding | 0 of 5 | 0 (small sample) | 0.00 | - | - | - | - | - |
| C-30m | oi | 1 of 5 | 72 | 1.10 | 43.1% | +0.013R | -0.32 to +0.50 | 1.02 | 10.0% |
| C-30m | funding+oi | 1 of 5 | 70 | 1.07 | 41.4% | -0.038R | -0.36 to +0.41 | 0.94 | 10.0% |
| C-1h | none | 0 of 5 | 0 (small sample) | 0.00 | - | - | - | - | - |
| C-1h | funding | 0 of 5 | 0 (small sample) | 0.00 | - | - | - | - | - |
| C-1h | oi | 0 of 5 | 0 (small sample) | 0.00 | - | - | - | - | - |
| C-1h | funding+oi | 1 of 5 | 118 | 1.81 | 43.2% | -0.062R | -0.33 to +0.22 | 0.90 | 10.5% |

## Always-included coins (chosen with hindsight)

> **Biased:** TAO, SOL, LINK and SUI were chosen in 2026, after this period started. These results aren't used in any decision.

They use our API candles and funding, and each fold's main chosen variants, for the test periods from June 2025. These four coins can trade in every month. OI filters aren't used.

| Strategy | Trades | Per week | Win rate | Expectancy | 95% range | Profit factor | Max drawdown |
|---|---|---|---|---|---|---|---|
| A-1h | 0 (small sample) | 0.00 | - | - | - | - | - |
| B-30m | 0 (small sample) | 0.00 | - | - | - | - | - |
| B-1h | 0 (small sample) | 0.00 | - | - | - | - | - |
| C-30m | 0 (small sample) | 0.00 | - | - | - | - | - |
| C-1h | 0 (small sample) | 0.00 | - | - | - | - | - |

## Fill checks

These would show another slippage bug. The limit is 50%, which should be used only if conditions have never been known. 2x and 3x slippage tests are higher on purpose. Slippage is a share of price, for the worse of a trade's two fills. Random entries use each simulation's final trades. The equity drop is the largest over a single candle, in dollars, starting from $10,000. The trial log has the highest slippage for filter comparisons and always-included coins.

| Strategy | Test | Highest slippage | Largest loss | Largest equity drop ($) |
|---|---|---|---|---|
| A-1h | Normal | - | - | - |
| A-1h | Entry 15 minutes later | - | - | - |
| A-1h | 2x slippage | - | - | - |
| A-1h | 3x slippage | - | - | - |
| A-1h | Without portfolio limits | - | - | - |
| A-1h | Training | 2.77% | - | - |
| B-30m | Normal | 1.89% | -1.690R | 141 |
| B-30m | Entry 15 minutes later | 1.04% | -1.690R | 89 |
| B-30m | 2x slippage | 3.76% | -2.392R | 140 |
| B-30m | 3x slippage | 5.60% | -3.088R | 175 |
| B-30m | Without portfolio limits | 2.11% | -1.692R | 147 |
| B-30m | Training | 3.82% | - | - |
| B-30m | Random entries | 3.25% | - | - |
| B-1h | Normal | 0.91% | -1.323R | 118 |
| B-1h | Entry 15 minutes later | 0.84% | -1.434R | 104 |
| B-1h | 2x slippage | 1.80% | -1.598R | 119 |
| B-1h | 3x slippage | 2.68% | -2.176R | 221 |
| B-1h | Without portfolio limits | 1.47% | -1.334R | 383 |
| B-1h | Training | 3.73% | - | - |
| B-1h | Random entries | 1.86% | - | - |
| C-30m | Normal | - | - | - |
| C-30m | Entry 15 minutes later | - | - | - |
| C-30m | 2x slippage | - | - | - |
| C-30m | 3x slippage | - | - | - |
| C-30m | Without portfolio limits | - | - | - |
| C-30m | Training | 2.30% | - | - |
| C-1h | Normal | - | - | - |
| C-1h | Entry 15 minutes later | - | - | - |
| C-1h | 2x slippage | - | - | - |
| C-1h | 3x slippage | - | - | - |
| C-1h | Without portfolio limits | - | - | - |
| C-1h | Training | 3.72% | - | - |

**Main test trades to check:** each strategy's 5 lowest results and 5 highest fill slippages. Some trades are in both groups. Times are UTC.

| Strategy | Coin | Direction | Entry | Exit | Exit reason | Gross R | Slippage (R) | Net R | Highest slippage |
|---|---|---|---|---|---|---|---|---|---|
| B-30m | WLDUSDT | short | 2023-12-13 03:30 | 2023-12-13 14:15 | stop | -0.933R | 0.703 | -1.690R | 1.05% |
| B-30m | OPUSDT | short | 2024-01-09 14:30 | 2024-01-09 21:45 | stop | -0.952R | 0.503 | -1.497R | 0.92% |
| B-30m | DYDXUSDT | long | 2023-12-09 08:00 | 2023-12-09 08:45 | stop | -0.945R | 0.426 | -1.472R | 0.56% |
| B-30m | BLURUSDT | short | 2023-12-16 00:30 | 2023-12-16 01:15 | stop | -0.940R | 0.260 | -1.262R | 0.24% |
| B-30m | ENSUSDT | short | 2024-02-27 16:00 | 2024-02-27 18:15 | stop | -0.940R | 0.245 | -1.242R | 0.25% |
| B-30m | MATICUSDT | short | 2024-01-03 12:00 | 2024-01-03 12:15 | target | +4.737R | 1.219 | +3.486R | 1.89% |
| B-30m | ADAUSDT | short | 2024-01-03 12:00 | 2024-01-03 12:15 | target | +5.224R | 1.497 | +3.684R | 1.74% |
| B-30m | LINKUSDT | short | 2024-01-03 12:00 | 2024-01-03 12:15 | target | +5.523R | 1.664 | +3.812R | 1.79% |
| B-1h | LINKUSDT | long | 2025-02-21 13:00 | 2025-02-21 15:45 | stop | -0.964R | 0.293 | -1.323R | 0.33% |
| B-1h | WIFUSDT | short | 2024-10-28 16:00 | 2024-10-28 21:30 | stop | -1.184R | 0.104 | -1.316R | 0.24% |
| B-1h | 1000PEPEUSDT | long | 2024-09-21 15:00 | 2024-09-21 15:15 | stop | -0.954R | 0.203 | -1.243R | 0.12% |
| B-1h | ORDIUSDT | short | 2024-10-22 14:00 | 2024-10-22 14:15 | stop | -0.939R | 0.234 | -1.242R | 0.17% |
| B-1h | 1000SATSUSDT | short | 2024-09-04 02:00 | 2024-09-04 14:45 | stop | -0.948R | 0.246 | -1.237R | 0.43% |
| B-1h | WIFUSDT | long | 2025-01-31 16:00 | 2025-01-31 18:45 | stop | -0.981R | 0.165 | -1.166R | 0.69% |
| B-1h | XLMUSDT | short | 2024-12-18 20:00 | 2024-12-19 20:00 | time | +2.121R | 0.129 | +1.974R | 0.56% |
| B-1h | SUIUSDT | short | 2024-10-25 16:00 | 2024-10-25 23:30 | target | +2.597R | 0.380 | +2.176R | 0.83% |
| B-1h | ADAUSDT | short | 2024-12-09 09:00 | 2024-12-09 21:15 | target | +2.545R | 0.256 | +2.265R | 0.91% |
| B-1h | NEIROUSDT | short | 2025-02-24 15:00 | 2025-02-24 22:15 | target | +2.606R | 0.239 | +2.340R | 0.67% |

## Comparing the two runs

Each pair of values shows the **first run (invalid) first, then the rerun**. Both come from the trial log, without the later replay.

### Inputs

| Input | First run | Rerun | Same? |
|---|---|---|---|
| Settings | `af7ca9e0d7d46aae` | `af7ca9e0d7d46aae` | Yes |
| Candles and funding | `5fabf70269364c29` | `5fabf70269364c29` | Yes |
| API candles and funding (always-included coins) | `ffb4b023d1e07e88` | `ffb4b023d1e07e88` | Yes |
| Open interest | `9f724dc678e7a707` | `9f724dc678e7a707` | Yes |
| Watchlists | `844a2078fc744c57` | `844a2078fc744c57` | Yes |
| Data until | `2026-09-01T00:00` | `2026-09-01T00:00` | Yes |
| Finished tests | 378 | 378 | - |

### What could cause a change

The inputs are the same. Only three things in the code changed: the slippage fix, the buy-and-hold fix, and the reports and their extra numbers. Saved hashes show that backtests on made-up data **without** missing candles still give identical results. Buy-and-hold is separate from the strategies. So the slippage fix is the only known cause of these changes. It can work in two ways:

- **Directly:** an exit on the first candle after a missing one gets normal slippage. Entries there are refused in both runs.
- **Indirectly:** that result changes later equity and position sizes, and which trades fit within the limits. It can also change which variant is chosen. Random entries copy the strategy's trades, so they can change as well.

"Consistent with the slippage fix" means that the same variants were used, and at least one candle was excluded during those dates. It isn't proof, because the log doesn't have individual trades. "**Not known**" means that neither explanation fits.

### Promotion decisions

The log doesn't include decisions. The first run's are worked out again from its logged results with the same rules. **How many of its folds were positive isn't in the log either, so that comes from [its report](phase-2-development-report-run1-invalid.md).** The first run's decisions were never valid.

| Test | A-1h | B-30m | B-1h | C-30m | C-1h |
|---|---|---|---|---|---|
| **Decision** | Rejected → Rejected | Rejected → Rejected | Rejected → Rejected | Rejected → Rejected | Rejected → Rejected |
| Expectancy above 0 after all costs | Fail (none) → Fail (none) | Fail (-0.295R) → Fail (-0.295R) | Fail (-0.242R) → Fail (-0.096R) | Fail (none) → Fail (none) | Fail (none) → Fail (none) |
| Profit factor of at least 1.2 | Fail (none) → Fail (none) | Fail (0.62) → Fail (0.62) | Fail (0.69) → Fail (0.86) | Fail (none) → Fail (none) | Fail (none) → Fail (none) |
| At least 100 trades | Fail (0) → Fail (0) | Fail (95) → Fail (95) | Pass (206) → Pass (390) | Fail (0) → Fail (0) | Fail (0) → Fail (0) |
| Positive in at least 7 of 12 folds | Fail (0 of 12) → Fail (0 of 12) | Fail (0 of 12) → Fail (0 of 12) | Fail (0 of 12) → Fail (0 of 12) | Fail (0 of 12) → Fail (0 of 12) | Fail (0 of 12) → Fail (0 of 12) |
| Beats the 95th percentile of random entries | Fail (none compared with none) → Fail (none compared with none) | Fail (-0.295R compared with +0.035R) → Fail (-0.295R compared with +0.035R) | Fail (-0.242R compared with +0.004R) → Fail (-0.096R compared with -0.001R) | Fail (none compared with none) → Fail (none compared with none) | Fail (none compared with none) → Fail (none compared with none) |
| Expectancy above 0 with entry 15 minutes later | Fail (none) → Fail (none) | Fail (-0.585R) → Fail (-0.585R) | Fail (-0.225R) → Fail (-0.061R) | Fail (none) → Fail (none) | Fail (none) → Fail (none) |
| A final variant qualifies using the last 6 months before the holdout | Fail (none) → Fail (none) | Fail (none) → Fail (none) | Fail (none) → Fail (none) | Fail (none) → Fail (none) | Fail (none) → Fail (none) |

### Chosen variants

Final choices aren't in the log, so they're worked out again from the logged scores with the same rule.

| Test period | A-1h | B-30m | B-1h | C-30m | C-1h |
|---|---|---|---|---|---|
| 1: 2023-09 to 2023-11 | no trades → no trades | no trades → no trades | no trades → no trades | no trades → no trades | no trades → no trades |
| 2: 2023-12 to 2024-02 | no trades → no trades | retest-2.5R → retest-2.5R | no trades → no trades | no trades → no trades | no trades → no trades |
| 3: 2024-03 to 2024-05 | no trades → no trades | no trades → no trades | no trades → no trades | no trades → no trades | no trades → no trades |
| 4: 2024-06 to 2024-08 | no trades → no trades | no trades → no trades | no trades → no trades | no trades → no trades | no trades → no trades |
| 5: 2024-09 to 2024-11 | no trades → no trades | no trades → no trades | immediate-2.5R → immediate-2.5R | no trades → no trades | no trades → no trades |
| 6: 2024-12 to 2025-02 | no trades → no trades | no trades → no trades | no trades → immediate-2.5R | no trades → no trades | no trades → no trades |
| 7: 2025-03 to 2025-05 | no trades → no trades | no trades → no trades | no trades → no trades | no trades → no trades | no trades → no trades |
| 8: 2025-06 to 2025-08 | no trades → no trades | no trades → no trades | no trades → no trades | no trades → no trades | no trades → no trades |
| 9: 2025-09 to 2025-11 | no trades → no trades | no trades → no trades | no trades → no trades | no trades → no trades | no trades → no trades |
| 10: 2025-12 to 2026-02 | no trades → no trades | no trades → no trades | no trades → no trades | no trades → no trades | no trades → no trades |
| 11: 2026-03 to 2026-05 | no trades → no trades | no trades → no trades | no trades → no trades | no trades → no trades | no trades → no trades |
| 12: 2026-06 to 2026-08 | no trades → no trades | no trades → no trades | no trades → no trades | no trades → no trades | no trades → no trades |
| **Final (not traded)** | no trades → no trades | no trades → no trades | no trades → no trades | no trades → no trades | no trades → no trades |

**3 of 505 choices changed.** This counts the main choices, the final choices, and every filter comparison.

The training results show why each choice changed. A variant needs a result above 0 and at least 30 trades, and the highest result wins.

| Test | Strategy | Filter | Period | Choice | First choice's training result | New choice's training result |
|---|---|---|---|---|---|---|
| walk-forward | B-1h | none | 6: 2024-12 to 2025-02 | no trades → immediate-2.5R | - | -0.033R (385 trades) → +0.005R (385 trades) |
| comparison: Funding, all coins, all signals | B-1h | none | 6: 2024-12 to 2025-02 | no trades → immediate-2.5R | - | -0.033R (385 trades) → +0.005R (385 trades) |
| comparison: Funding, all coins, only signals with funding | B-1h | none | 6: 2024-12 to 2025-02 | no trades → immediate-2.5R | - | -0.033R (385 trades) → +0.005R (385 trades) |

### Main tests

| Strategy | Test | Filter | Trades | Expectancy | Change | Profit factor | Max drawdown | Why |
|---|---|---|---|---|---|---|---|---|
| A-1h | walk-forward test | none | 0 → 0 | - → - | - | - → - | - → - | No change |
| A-1h | without portfolio limits | none | 0 → 0 | - → - | - | - → - | - → - | No change |
| A-1h | entry 15 minutes later | none | 0 → 0 | - → - | - | - → - | - → - | No change |
| A-1h | 2x slippage | none | 0 → 0 | - → - | - | - → - | - → - | No change |
| A-1h | 3x slippage | none | 0 → 0 | - → - | - | - → - | - → - | No change |
| B-30m | walk-forward test | none | 95 → 95 | -0.295R → -0.295R | +0.000R | 0.62 → 0.62 | 14.5% → 14.5% | No change |
| B-30m | without portfolio limits | none | 108 → 108 | -0.320R → -0.320R | +0.000R | 0.59 → 0.59 | 18.4% → 18.4% | No change |
| B-30m | entry 15 minutes later | none | 115 → 115 | -0.585R → -0.585R | +0.000R | 0.33 → 0.33 | 29.7% → 29.7% | No change |
| B-30m | 2x slippage | none | 95 → 95 | -0.363R → -0.363R | +0.000R | 0.58 → 0.58 | 17.2% → 17.2% | No change |
| B-30m | 3x slippage | none | 100 → 100 | -0.664R → -0.664R | +0.000R | 0.32 → 0.32 | 29.1% → 29.1% | No change |
| B-1h | walk-forward test | none | 206 → 390 | -0.242R → -0.096R | +0.146R | 0.69 → 0.86 | 23.9% → 27.7% | Different chosen variants |
| B-1h | without portfolio limits | none | 388 → 711 | -0.189R → -0.069R | +0.120R | 0.74 → 0.90 | 44.2% → 49.6% | Different chosen variants |
| B-1h | entry 15 minutes later | none | 191 → 354 | -0.225R → -0.061R | +0.164R | 0.72 → 0.91 | 25.3% → 22.1% | Different chosen variants |
| B-1h | 2x slippage | none | 206 → 389 | -0.316R → -0.188R | +0.127R | 0.62 → 0.75 | 29.5% → 37.8% | Different chosen variants |
| B-1h | 3x slippage | none | 206 → 388 | -0.429R → -0.284R | +0.145R | 0.53 → 0.65 | 37.2% → 47.0% | Different chosen variants |
| C-30m | walk-forward test | none | 0 → 0 | - → - | - | - → - | - → - | No change |
| C-30m | without portfolio limits | none | 0 → 0 | - → - | - | - → - | - → - | No change |
| C-30m | entry 15 minutes later | none | 0 → 0 | - → - | - | - → - | - → - | No change |
| C-30m | 2x slippage | none | 0 → 0 | - → - | - | - → - | - → - | No change |
| C-30m | 3x slippage | none | 0 → 0 | - → - | - | - → - | - → - | No change |
| C-1h | walk-forward test | none | 0 → 0 | - → - | - | - → - | - → - | No change |
| C-1h | without portfolio limits | none | 0 → 0 | - → - | - | - → - | - → - | No change |
| C-1h | entry 15 minutes later | none | 0 → 0 | - → - | - | - → - | - → - | No change |
| C-1h | 2x slippage | none | 0 → 0 | - → - | - | - → - | - → - | No change |
| C-1h | 3x slippage | none | 0 → 0 | - → - | - | - → - | - → - | No change |

### Random entries

No test trades means no random entries.

| Strategy | 95th percentile | Simulations with a different trade count | Why |
|---|---|---|---|
| A-1h | - → - | - → - | No trades to compare with |
| B-30m | +0.035R → +0.035R | 635 → 635 | No change |
| B-1h | +0.004R → -0.001R | 697 → 797 | Different chosen variants |
| C-30m | - → - | - → - | No trades to compare with |
| C-1h | - → - | - → - | No trades to compare with |

### Funding and OI filters

| Strategy | Test | Filter | Trades | Expectancy | Change | Profit factor | Max drawdown | Why |
|---|---|---|---|---|---|---|---|---|
| A-1h | Funding, all coins, all signals | none | 0 → 0 | - → - | - | - → - | - → - | No change |
| A-1h | Funding, all coins, all signals | funding | 0 → 0 | - → - | - | - → - | - → - | No change |
| A-1h | Funding, all coins, only signals with funding | none | 0 → 0 | - → - | - | - → - | - → - | No change |
| A-1h | Funding, all coins, only signals with funding | funding | 0 → 0 | - → - | - | - → - | - → - | No change |
| A-1h | OI coins, all signals | none | 0 → 0 | - → - | - | - → - | - → - | No change |
| A-1h | OI coins, all signals | funding | 173 → 173 | -0.147R → -0.147R | +0.000R | 0.79 → 0.79 | 14.9% → 14.9% | No change |
| A-1h | OI coins, all signals | oi | 166 → 166 | -0.148R → -0.148R | +0.000R | 0.80 → 0.80 | 15.9% → 15.9% | No change |
| A-1h | OI coins, all signals | funding+oi | 150 → 150 | -0.142R → -0.142R | +0.000R | 0.80 → 0.80 | 15.2% → 15.2% | No change |
| A-1h | OI coins, only signals with funding and OI | none | 0 → 0 | - → - | - | - → - | - → - | No change |
| A-1h | OI coins, only signals with funding and OI | funding | 173 → 173 | -0.147R → -0.147R | +0.000R | 0.79 → 0.79 | 14.9% → 14.9% | No change |
| A-1h | OI coins, only signals with funding and OI | oi | 166 → 166 | -0.148R → -0.148R | +0.000R | 0.80 → 0.80 | 15.9% → 15.9% | No change |
| A-1h | OI coins, only signals with funding and OI | funding+oi | 150 → 150 | -0.142R → -0.142R | +0.000R | 0.80 → 0.80 | 15.2% → 15.2% | No change |
| B-30m | Funding, all coins, all signals | none | 95 → 95 | -0.295R → -0.295R | +0.000R | 0.62 → 0.62 | 14.5% → 14.5% | No change |
| B-30m | Funding, all coins, all signals | funding | 85 → 85 | -0.245R → -0.245R | +0.000R | 0.67 → 0.67 | 12.9% → 12.9% | No change |
| B-30m | Funding, all coins, only signals with funding | none | 95 → 95 | -0.295R → -0.295R | +0.000R | 0.62 → 0.62 | 14.5% → 14.5% | No change |
| B-30m | Funding, all coins, only signals with funding | funding | 85 → 85 | -0.245R → -0.245R | +0.000R | 0.67 → 0.67 | 12.9% → 12.9% | No change |
| B-30m | OI coins, all signals | none | 0 → 0 | - → - | - | - → - | - → - | No change |
| B-30m | OI coins, all signals | funding | 0 → 0 | - → - | - | - → - | - → - | No change |
| B-30m | OI coins, all signals | oi | 0 → 0 | - → - | - | - → - | - → - | No change |
| B-30m | OI coins, all signals | funding+oi | 0 → 0 | - → - | - | - → - | - → - | No change |
| B-30m | OI coins, only signals with funding and OI | none | 0 → 0 | - → - | - | - → - | - → - | No change |
| B-30m | OI coins, only signals with funding and OI | funding | 0 → 0 | - → - | - | - → - | - → - | No change |
| B-30m | OI coins, only signals with funding and OI | oi | 0 → 0 | - → - | - | - → - | - → - | No change |
| B-30m | OI coins, only signals with funding and OI | funding+oi | 0 → 0 | - → - | - | - → - | - → - | No change |
| B-1h | Funding, all coins, all signals | none | 206 → 390 | -0.242R → -0.096R | +0.146R | 0.69 → 0.86 | 23.9% → 27.7% | Different chosen variants |
| B-1h | Funding, all coins, all signals | funding | 351 → 351 | -0.259R → -0.218R | +0.041R | 0.66 → 0.69 | 38.3% → 33.5% | Consistent with the slippage fix |
| B-1h | Funding, all coins, only signals with funding | none | 206 → 390 | -0.242R → -0.096R | +0.146R | 0.69 → 0.86 | 23.9% → 27.7% | Different chosen variants |
| B-1h | Funding, all coins, only signals with funding | funding | 351 → 351 | -0.259R → -0.218R | +0.041R | 0.66 → 0.69 | 38.3% → 33.5% | Consistent with the slippage fix |
| B-1h | OI coins, all signals | none | 230 → 230 | -0.207R → -0.207R | +0.000R | 0.69 → 0.69 | 23.3% → 23.3% | No change |
| B-1h | OI coins, all signals | funding | 304 → 304 | -0.222R → -0.222R | +0.000R | 0.68 → 0.68 | 30.8% → 30.8% | No change |
| B-1h | OI coins, all signals | oi | 159 → 159 | -0.209R → -0.209R | +0.000R | 0.69 → 0.69 | 16.2% → 16.2% | No change |
| B-1h | OI coins, all signals | funding+oi | 66 → 66 | -0.307R → -0.307R | +0.000R | 0.55 → 0.55 | 10.7% → 10.7% | No change |
| B-1h | OI coins, only signals with funding and OI | none | 230 → 230 | -0.207R → -0.207R | +0.000R | 0.69 → 0.69 | 23.3% → 23.3% | No change |
| B-1h | OI coins, only signals with funding and OI | funding | 304 → 304 | -0.222R → -0.222R | +0.000R | 0.68 → 0.68 | 30.8% → 30.8% | No change |
| B-1h | OI coins, only signals with funding and OI | oi | 159 → 159 | -0.209R → -0.209R | +0.000R | 0.69 → 0.69 | 16.2% → 16.2% | No change |
| B-1h | OI coins, only signals with funding and OI | funding+oi | 66 → 66 | -0.307R → -0.307R | +0.000R | 0.55 → 0.55 | 10.7% → 10.7% | No change |
| C-30m | Funding, all coins, all signals | none | 0 → 0 | - → - | - | - → - | - → - | No change |
| C-30m | Funding, all coins, all signals | funding | 0 → 0 | - → - | - | - → - | - → - | No change |
| C-30m | Funding, all coins, only signals with funding | none | 0 → 0 | - → - | - | - → - | - → - | No change |
| C-30m | Funding, all coins, only signals with funding | funding | 0 → 0 | - → - | - | - → - | - → - | No change |
| C-30m | OI coins, all signals | none | 0 → 0 | - → - | - | - → - | - → - | No change |
| C-30m | OI coins, all signals | funding | 0 → 0 | - → - | - | - → - | - → - | No change |
| C-30m | OI coins, all signals | oi | 72 → 72 | +0.013R → +0.013R | +0.000R | 1.02 → 1.02 | 10.0% → 10.0% | No change |
| C-30m | OI coins, all signals | funding+oi | 70 → 70 | -0.038R → -0.038R | +0.000R | 0.94 → 0.94 | 10.0% → 10.0% | No change |
| C-30m | OI coins, only signals with funding and OI | none | 0 → 0 | - → - | - | - → - | - → - | No change |
| C-30m | OI coins, only signals with funding and OI | funding | 0 → 0 | - → - | - | - → - | - → - | No change |
| C-30m | OI coins, only signals with funding and OI | oi | 72 → 72 | +0.013R → +0.013R | +0.000R | 1.02 → 1.02 | 10.0% → 10.0% | No change |
| C-30m | OI coins, only signals with funding and OI | funding+oi | 70 → 70 | -0.038R → -0.038R | +0.000R | 0.94 → 0.94 | 10.0% → 10.0% | No change |
| C-1h | Funding, all coins, all signals | none | 0 → 0 | - → - | - | - → - | - → - | No change |
| C-1h | Funding, all coins, all signals | funding | 0 → 0 | - → - | - | - → - | - → - | No change |
| C-1h | Funding, all coins, only signals with funding | none | 0 → 0 | - → - | - | - → - | - → - | No change |
| C-1h | Funding, all coins, only signals with funding | funding | 0 → 0 | - → - | - | - → - | - → - | No change |
| C-1h | OI coins, all signals | none | 0 → 0 | - → - | - | - → - | - → - | No change |
| C-1h | OI coins, all signals | funding | 0 → 0 | - → - | - | - → - | - → - | No change |
| C-1h | OI coins, all signals | oi | 0 → 0 | - → - | - | - → - | - → - | No change |
| C-1h | OI coins, all signals | funding+oi | 118 → 118 | -0.062R → -0.062R | +0.000R | 0.90 → 0.90 | 10.5% → 10.5% | No change |
| C-1h | OI coins, only signals with funding and OI | none | 0 → 0 | - → - | - | - → - | - → - | No change |
| C-1h | OI coins, only signals with funding and OI | funding | 0 → 0 | - → - | - | - → - | - → - | No change |
| C-1h | OI coins, only signals with funding and OI | oi | 0 → 0 | - → - | - | - → - | - → - | No change |
| C-1h | OI coins, only signals with funding and OI | funding+oi | 118 → 118 | -0.062R → -0.062R | +0.000R | 0.90 → 0.90 | 10.5% → 10.5% | No change |

### Always-included coins

| Strategy | Test | Filter | Trades | Expectancy | Change | Profit factor | Max drawdown | Why |
|---|---|---|---|---|---|---|---|---|
| A-1h | always-included coins | none | 0 → 0 | - → - | - | - → - | - → - | No change |
| B-30m | always-included coins | none | 0 → 0 | - → - | - | - → - | - → - | No change |
| B-1h | always-included coins | none | 0 → 0 | - → - | - | - → - | - → - | No change |
| C-30m | always-included coins | none | 0 → 0 | - → - | - | - → - | - → - | No change |
| C-1h | always-included coins | none | 0 → 0 | - → - | - | - → - | - → - | No change |

*The log doesn't save profit factor or drawdown for these coins.*

### Training scores

These are training results, not evidence of an edge. Windows overlap, and comparisons without a filter can repeat the main scores. Any difference counts as a change, however small. Every score is in [a separate file](phase-2-development-report-training-scores.csv).

| Test | Scores | Changed | Trade count changed | Higher | Lower | Now above 0 | No longer above 0 |
|---|---|---|---|---|---|---|---|
| walk-forward | 286 | 30 | 20 | 30 | 0 | 1 | 0 |
| comparison: Funding, all coins, all signals | 528 | 52 | 34 | 52 | 0 | 1 | 0 |
| comparison: Funding, all coins, only signals with funding | 528 | 52 | 34 | 52 | 0 | 1 | 0 |
| comparison: OI coins, all signals | 440 | 8 | 3 | 8 | 0 | 0 | 0 |
| comparison: OI coins, only signals with funding and OI | 440 | 8 | 4 | 8 | 0 | 0 | 0 |
| **All** | 2222 | 150 | 95 | 150 | 0 | 3 | 0 |

**Changes in each training window,** across every test. Windows include their start but not their end:

| Test period | Training dates | Times with an excluded candle | Scores | Changed | Why |
|---|---|---|---|---|---|
| 1: 2023-09 to 2023-11 | 2023-03-01 to 2023-09-01 | 0 | 110 | 0 | No change |
| 2: 2023-12 to 2024-02 | 2023-06-01 to 2023-12-01 | 11 | 110 | 12 | Consistent with the slippage fix |
| 3: 2024-03 to 2024-05 | 2023-09-01 to 2024-03-01 | 11 | 110 | 12 | Consistent with the slippage fix |
| 4: 2024-06 to 2024-08 | 2023-12-01 to 2024-06-01 | 6 | 110 | 20 | Consistent with the slippage fix |
| 5: 2024-09 to 2024-11 | 2024-03-01 to 2024-09-01 | 6 | 110 | 20 | Consistent with the slippage fix |
| 6: 2024-12 to 2025-02 | 2024-06-01 to 2024-12-01 | 5 | 110 | 40 | Consistent with the slippage fix |
| 7: 2025-03 to 2025-05 | 2024-09-01 to 2025-03-01 | 10 | 110 | 25 | Consistent with the slippage fix |
| 8: 2025-06 to 2025-08 | 2024-12-01 to 2025-06-01 | 5 | 286 | 21 | Consistent with the slippage fix |
| 9: 2025-09 to 2025-11 | 2025-03-01 to 2025-09-01 | 0 | 286 | 0 | No change |
| 10: 2025-12 to 2026-02 | 2025-06-01 to 2025-12-01 | 0 | 286 | 0 | No change |
| 11: 2026-03 to 2026-05 | 2025-09-01 to 2026-03-01 | 0 | 286 | 0 | No change |
| 12: 2026-06 to 2026-08 | 2025-12-01 to 2026-06-01 | 0 | 286 | 0 | No change |
| final | 2026-03-01 to 2026-09-01 | 0 | 22 | 0 | No change |

**The 15 largest changes:**

| Test | Strategy | Variant | Filter | Period | Trades | Expectancy | Change |
|---|---|---|---|---|---|---|---|
| comparison: OI coins, only signals with funding and OI | A-1h | ema50-2.5R | funding+oi | 8: 2025-06 to 2025-08 | 264 → 264 | -0.425R → -0.293R | +0.132R |
| comparison: OI coins, all signals | A-1h | ema50-2.5R | funding+oi | 8: 2025-06 to 2025-08 | 268 → 268 | -0.409R → -0.279R | +0.130R |
| comparison: OI coins, all signals | A-1h | ema50-2.5R | oi | 8: 2025-06 to 2025-08 | 306 → 306 | -0.368R → -0.254R | +0.114R |
| comparison: OI coins, only signals with funding and OI | A-1h | ema50-2.5R | oi | 8: 2025-06 to 2025-08 | 302 → 302 | -0.379R → -0.266R | +0.113R |
| comparison: OI coins, only signals with funding and OI | A-1h | ema50-2.5R | funding | 8: 2025-06 to 2025-08 | 364 → 363 | -0.302R → -0.205R | +0.097R |
| comparison: OI coins, all signals | A-1h | ema50-2.5R | funding | 8: 2025-06 to 2025-08 | 368 → 367 | -0.292R → -0.196R | +0.096R |
| comparison: OI coins, only signals with funding and OI | A-1h | ema50-2.5R | none | 8: 2025-06 to 2025-08 | 409 → 407 | -0.289R → -0.201R | +0.089R |
| comparison: OI coins, all signals | A-1h | ema50-2.5R | none | 8: 2025-06 to 2025-08 | 412 → 411 | -0.278R → -0.192R | +0.086R |
| walk-forward | A-1h | ema50-2.5R | none | 2: 2023-12 to 2024-02 | 442 → 441 | -0.220R → -0.149R | +0.071R |
| comparison: Funding, all coins, all signals | A-1h | ema50-2.5R | none | 2: 2023-12 to 2024-02 | 442 → 441 | -0.220R → -0.149R | +0.071R |
| comparison: Funding, all coins, only signals with funding | A-1h | ema50-2.5R | none | 2: 2023-12 to 2024-02 | 442 → 441 | -0.220R → -0.149R | +0.071R |
| comparison: Funding, all coins, all signals | C-30m | same-bar-1.5R | funding | 6: 2024-12 to 2025-02 | 661 → 659 | -0.338R → -0.273R | +0.065R |
| comparison: Funding, all coins, only signals with funding | C-30m | same-bar-1.5R | funding | 6: 2024-12 to 2025-02 | 661 → 659 | -0.338R → -0.273R | +0.065R |
| comparison: Funding, all coins, all signals | C-30m | same-bar-2.5R | funding | 6: 2024-12 to 2025-02 | 652 → 650 | -0.332R → -0.268R | +0.064R |
| comparison: Funding, all coins, only signals with funding | C-30m | same-bar-2.5R | funding | 6: 2024-12 to 2025-02 | 652 → 650 | -0.332R → -0.268R | +0.064R |

## December 2023 list: DOT or SUI

Archive and API volumes differ on a few days. Using API volume would swap DOT and SUI at the bottom of the December 2023 list. This was found before any backtest, and the saved list was kept because it follows the approved rule. The table shows main trades in these coins that month. A coin that isn't on the saved list always has none, so this doesn't show the trades it could have had.

| Strategy | Coin | Trades |
|---|---|---|
| A-1h | DOT | 0 |
| A-1h | SUI | 0 |
| B-30m | DOT | 2 |
| B-30m | SUI | 0 |
| B-1h | DOT | 0 |
| B-1h | SUI | 0 |
| C-30m | DOT | 0 |
| C-30m | SUI | 0 |
| C-1h | DOT | 0 |
| C-1h | SUI | 0 |

## Excluded archive candles

The archive and the API differ at these times, and it isn't always clear which is right. They count as missing for every timeframe and aren't replaced. If at least 5 coins differ at the same time, that time is excluded for every coin. The rule was set before any backtest. 15 inactive coins couldn't be compared, so faults that affect only them, or that are in both sources, could remain. The always-included coins use API candles, so this doesn't apply to them.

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

- **Open interest:** `9f724dc678e7`
- **Watchlists:** `844a2078fc74`
- **API data for always-included coins:** `ffb4b023d1e0`

## Checks after the run

*Added by hand after the run. These checks didn't change any code.*

**The run and log**
- All 378 tests finished, with one commit and one settings fingerprint. The settings,
  data, open interest, watchlists and end date all match the first run.
- The log then had 757 runs, 0 failures and **176 rule variants**. A B-1h replay was
  logged afterwards, so there are now 758 runs. It didn't add a variant, and it
  **matched exactly**: 390 trades, -0.09635R, and the same profit factor, drawdown
  and highest slippage.
- The report's header was written before the replay, so it still says 757 runs.

**Slippage and equity**
- **No fill came near 50%.** The highest in any of the 2,262 logged results with
  trades was 5.6%, in B-30m's 3x slippage test. At normal slippage, it was 3.8%, in
  training. Random entries include only each simulation's final trades.
- B-1h's largest drop in one candle is $118. In the first run, it was $678.
- **B-1h's sudden rise on 24 February 2025 is real.** Four shorts (WIF, ENA, ETH and
  NEIRO) hit their targets from 14:45 to 22:15 UTC, for about $369 in total. Their
  slippage was normal, and none filled straight after a missing candle. The largest
  rise in one candle was $157.
- All five charts were checked. A-1h, C-30m and C-1h are flat because they have no
  trades. Only B-1h's chart changed from the first run.
- No result in the report is `nan`.

**Gross and net**
- Gross minus costs, plus funding, matches net for all 2,222 logged training
  results, including filter comparisons. The report's own check covers the 288 main
  test and training results. Both match to within 0.0000000000000002R.

**Why results changed**
- **Training:** 150 of 2,222 scores changed, and all of them went up. **Only windows
  with excluded candles changed.** The six windows without any have no changes. No
  change is marked "Not known". Individual training trades aren't logged, so this
  fits the fix but doesn't prove that it caused each change.
- **Choices:** 3 of 505 changed, all for B-1h in test period 6 (the main test and two
  unfiltered copies of it). `immediate-2.5R` went from -0.033R to **+0.0045R** in
  training, with 385 trades both times. That's barely above 0, but the approved rule
  accepts it. **So the first run's bug did change a variant choice.**
- **B-1h test results** went from -0.242R (206 trades) to -0.096R (390 trades), for
  two reasons:
    - **The bug fix:** period 5 has the same number of trades (206) and the same
      rounded gross result (-0.035R). Its average slippage fell from 0.163R to
      0.093R, so it went from -0.242R to -0.172R. WIF is the only one of the 390
      trades that filled straight after a missing candle. It went from -15.8R to
      -1.316R, which is about 0.070R per trade. That explains almost all of this
      change.
    - **The new choice:** period 6 adds 184 trades at -0.012R, which brings the
      average to -0.096R. **This isn't an improvement in the same trades.** Max
      drawdown also got worse, from 23.9% to 27.7%.
- **B-1h with the funding filter:** the choices and trade count (351) didn't change.
  The result went from -0.259R to -0.218R, which fits the fix. Its individual trades
  weren't checked.

**Limits**
- **Random entries:** 635 of 1,000 simulations for B-30m, and 797 of 1,000 for B-1h,
  don't have the same number of trades as the strategy. So the 95th percentiles are
  only approximate. Both strategies also fail other tests, so their decisions don't
  depend on this.
- **Gross results:** B-1h's +0.038R before costs is an average of -0.035R in period 5
  and +0.120R in period 6. It comes from two test periods, has no 95% range, and is
  -0.096R after costs. **It isn't evidence of an edge.**
- **Always-included coins:** they have no trades, because no variant was chosen for
  any test period from June 2025. They don't test anything in this run.

**Buy-and-hold bug**

| Baseline | Lowest cash ($) | Highest exposure | Median exposure | Candles above 1x |
|---|---|---|---|---|
| BTC | -6,114 | 1.352x | 1.119x | 94.8% |
| Each month's watchlist | -963 | 1.037x | 0.995x | 18.1% |

These are the old, invalid results. The replay that measured them gave the same
returns as the table in this report.

**Corrected buy-and-hold results**

The fix sells just enough to bring cash back to zero, including that sale's slippage
and fee. Run 2's data, watchlists and settings were used again.

| Baseline | Return: invalid → corrected | Max drawdown | Funding ($) | Highest exposure |
|---|---|---|---|---|
| BTC | +140.1% → **+142.5%** | 61.7% → **54.6%** | -6,155 → **-5,447** | 1.352x → **1.000x** |
| Each month's watchlist | -25.1% → **-25.4%** | 82.4% → **82.4%** | -795 → **-816** | 1.037x → **1.000x** |

- **These only replace the baselines.** They don't change any strategy result or
  decision.
- **Lowest cash:** it's never below zero for either baseline. BTC needed 530 sales to
  cover funding, and the watchlist needed 224.
- **Separate estimate:** one that doesn't use any buy-and-hold code gives BTC +142.3%.
  It uses BTC's first and last prices, and reduces the position by each funding rate.
  It's simplified, so it won't match exactly. The watchlist has no separate estimate.
- **Nothing else changed:** with the new sales turned off, results on made-up data
  still match the hash saved from the old code.
- **An older test expected the bug,** so its expected funding was corrected. The test
  shows the calculation.
- **Log:** two runs were added, for 760 in total. There are still **176 rule
  variants**. Logged variants went from 230 to 231, because baselines are logged as
  one test procedure.
