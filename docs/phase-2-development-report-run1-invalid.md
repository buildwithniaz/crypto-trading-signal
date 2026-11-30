# Phase 2 development report

> **INVALID: don't use any results in this report, including "No edge found".**
> This notice was added by hand after checking the first run (commit `d1efd24`).
> The rest of the report is unchanged. It has two bugs:
>
> 1. **Slippage after missing candles:** it can be 50% on the first candle after a
>    missing one, because the trading conditions are unknown. One B-1h trade lost
>    15.8R, including 14.6R from slippage. The same bug can affect training,
>    variant choices and random entries, so the decisions could change too.
> 2. **Buy-and-hold:** its returns and funding show `nan`, so the whole table is
>    invalid.
>
> The user has approved fixing both bugs and running step 9 again. At the time
> of this note, neither has been done. See
> [phase-2-progress.md](phase-2-progress.md).

> **Survivorship bias:** The main results use past watchlists, rebuilt each month using only earlier volume. They include coins that later faded or were delisted. Some bias can remain: contract types come from today's records (plus the user's decisions on five contracts), fees and rules are today's, and it covers only Binance USDT perpetuals. **The open interest groups cover only today's 21 coins, so they're still biased.** The always-included coins were chosen with hindsight, so they're reported separately.

> **Warning:** **Some archive candles are unreliable.** 19 times are excluded for every coin, and 8 more candles for single coins. They count as missing. The full list is near the end.

> **Warning:** **Slippage isn't calibrated,** because there's no order-book data. Today's fees (0.05% taker) are applied to every year.

> **Warning:** **Funding gaps aren't filled.** They affect these coins: AKE, BANK, BEAT, DEXE, ENA, H, HYPE, LAB, ONDO, RAVE, SIREN, SKYAI, TAO, VELVET, 币安人生. A trade held during a gap pays a cautious extra cost and is flagged.

> **Warning:** **Some random simulations couldn't match the number of trades.** The random entries table shows how many.

- **Purpose:** Walk-forward tests before the holdout. Development results only.
- **Period:** 2023-09-01 00:00 to 2026-09-01 00:00 UTC, not including the end
- **Data as of:** 2026-09-01 00:00 UTC
- **Generated:** 2026-11-30 09:33 UTC
- **Code:** commit `d1efd243a12f`, rules `0b783b63146d`
- **Settings:** `af7ca9e0d7d4`. **Data:** `5fabf7026936`.
- **Variants tried so far:** 115, in 378 runs (0 failed or unfinished). **The more variants are tried, the more likely it is that one looks good by luck.** The 95% ranges below don't correct for this.

## Result

**No edge found. No strategy passed every development test, so none can be used for paper trading.** The holdout hasn't been opened, so it's still unused.

| Strategy | Decision | Trades | Expectancy | Failed tests |
|---|---|---|---|---|
| A-1h | **Rejected** | 0 | - | Expectancy above 0 after all costs; Profit factor of at least 1.2; At least 100 trades; Positive in at least 7 of 12 folds; Beats the 95th percentile of random entries; Expectancy above 0 with entry 15 minutes later; A final variant qualifies using the last 6 months before the holdout |
| B-30m | **Rejected** | 95 | -0.295R | Expectancy above 0 after all costs; Profit factor of at least 1.2; At least 100 trades; Positive in at least 7 of 12 folds; Beats the 95th percentile of random entries; Expectancy above 0 with entry 15 minutes later; A final variant qualifies using the last 6 months before the holdout |
| B-1h | **Rejected** | 206 | -0.242R | Expectancy above 0 after all costs; Profit factor of at least 1.2; Positive in at least 7 of 12 folds; Beats the 95th percentile of random entries; Expectancy above 0 with entry 15 minutes later; A final variant qualifies using the last 6 months before the holdout |
| C-30m | **Rejected** | 0 | - | Expectancy above 0 after all costs; Profit factor of at least 1.2; At least 100 trades; Positive in at least 7 of 12 folds; Beats the 95th percentile of random entries; Expectancy above 0 with entry 15 minutes later; A final variant qualifies using the last 6 months before the holdout |
| C-1h | **Rejected** | 0 | - | Expectancy above 0 after all costs; Profit factor of at least 1.2; At least 100 trades; Positive in at least 7 of 12 folds; Beats the 95th percentile of random entries; Expectancy above 0 with entry 15 minutes later; A final variant qualifies using the last 6 months before the holdout |

**88 rule variants** were tried, including the funding and OI filters. With that many, some can look good just by luck.

### Promotion tests

Every test must pass. The holdout test comes later, if it's approved.

| Test | A-1h | B-30m | B-1h | C-30m | C-1h |
|---|---|---|---|---|---|
| Expectancy above 0 after all costs | **Fail**: none | **Fail**: -0.295R | **Fail**: -0.242R | **Fail**: none | **Fail**: none |
| Profit factor of at least 1.2 | **Fail**: none | **Fail**: 0.62 | **Fail**: 0.69 | **Fail**: none | **Fail**: none |
| At least 100 trades | **Fail**: 0 | **Fail**: 95 | Pass: 206 | **Fail**: 0 | **Fail**: 0 |
| Positive in at least 7 of 12 folds | **Fail**: 0 of 12 | **Fail**: 0 of 12 | **Fail**: 0 of 12 | **Fail**: 0 of 12 | **Fail**: 0 of 12 |
| Beats the 95th percentile of random entries | **Fail**: none compared with none | **Fail**: -0.295R compared with +0.035R | **Fail**: -0.242R compared with +0.004R | **Fail**: none compared with none | **Fail**: none compared with none |
| Expectancy above 0 with entry 15 minutes later | **Fail**: none | **Fail**: -0.585R | **Fail**: -0.225R | **Fail**: none | **Fail**: none |
| A final variant qualifies using the last 6 months before the holdout | **Fail**: none | **Fail**: none | **Fail**: none | **Fail**: none | **Fail**: none |

### Random entries

Each simulation uses the same coins, folds, directions, regimes and number of trades where possible, with the same exits, costs and portfolio limits. Entry times are random. Stop distances come from the strategy's own trades. "Different trade count" shows how many simulations couldn't match the strategy's number of trades.

| Strategy | Strategy | Random median | Random 95th percentile | Random runs it beat | Different trade count |
|---|---|---|---|---|---|
| A-1h | - | - | - | - | - |
| B-30m | -0.295R | -0.189R | +0.035R | 20.8% | 635 of 1000 |
| B-1h | -0.242R | -0.141R | +0.004R | 15.5% | 697 of 1000 |
| C-30m | - | - | - | - | - |
| C-1h | - | - | - | - | - |

### Buy and hold

This uses the same period, fees, slippage and funding, without leverage. Costs and funding are in dollars, starting from $10,000. Strategies only risk 0.5% per trade, so **returns aren't directly comparable**. Compare drawdowns too. Each strategy's costs are in its own tables.

|  | Total return | Max drawdown | Fees and slippage ($) | Funding ($) |
|---|---|---|---|---|
| BTC | +nan% | 5.1% | 33 | +nan |
| Each month's watchlist, equal amounts | +nan% | 8.4% | 28 | +nan |
| A-1h | +0.0% | - | - | - |
| B-30m | -13.5% | 14.5% | - | - |
| B-1h | -23.0% | 23.9% | - | - |
| C-30m | +0.0% | - | - | - |
| C-1h | +0.0% | - | - | - |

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
| B-1h, walk-forward | 206 | 1.32 | 31.6% | -0.242 | -0.44 to -0.01 | -0.121% | 0.69 |
| C-30m, walk-forward (small sample) | 0 | 0.00 | - | - | - | - | - |
| C-1h, walk-forward (small sample) | 0 | 0.00 | - | - | - | - | - |

|  | Gross R | Slippage (R) | Fees (R) | Funding (R) | Max drawdown | Longest losing streak | Exposure |
|---|---|---|---|---|---|---|---|
| A-1h, walk-forward (small sample) | - | - | - | - | - | 0 | 0.0% |
| B-30m, walk-forward | -0.054 | 0.184 | 0.058 | +0.001 | 14.5% | 15 | 1.5% |
| B-1h, walk-forward | -0.035 | 0.163 | 0.044 | +0.000 | 23.9% | 12 | 4.9% |
| C-30m, walk-forward (small sample) | - | - | - | - | - | 0 | 0.0% |
| C-1h, walk-forward (small sample) | - | - | - | - | - | 0 | 0.0% |

*Small sample means under 30 trades. Don't draw conclusions from it.*

## Signal frequency

The period is 156.6 weeks long. **Weeks without trades count too.** These are trades taken, so signals skipped by the cost or portfolio rules don't count. Each strategy has its own portfolio, so running them all in one portfolio would give fewer trades than the total.

| Strategy | Trades | Trades per week |
|---|---|---|
| A-1h, walk-forward | 0 | 0.00 |
| B-30m, walk-forward | 95 | 0.61 |
| B-1h, walk-forward | 206 | 1.32 |
| C-30m, walk-forward | 0 | 0.00 |
| C-1h, walk-forward | 0 | 0.00 |
| **All strategies** | **301** | **1.92** |

## A-1h, walk-forward

![Equity and drawdown for A-1h, walk-forward](phase-2-development-report-run1-invalid-charts/a-1h-walk-forward.png)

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

![Equity and drawdown for B-30m, walk-forward](phase-2-development-report-run1-invalid-charts/b-30m-walk-forward.png)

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

![Equity and drawdown for B-1h, walk-forward](phase-2-development-report-run1-invalid-charts/b-1h-walk-forward.png)

### Direction

|  | Trades | Per week | Win rate | Expectancy (R) | 95% range (R) | Expectancy (% of equity) | Profit factor |
|---|---|---|---|---|---|---|---|
| long | 85 | 0.54 | 36.5% | +0.027 | -0.32 to +0.38 | +0.014% | 1.04 |
| short | 121 | 0.77 | 28.1% | -0.431 | -0.75 to -0.09 | -0.216% | 0.51 |

|  | Gross R | Slippage (R) | Fees (R) | Funding (R) | Max drawdown | Longest losing streak | Exposure |
|---|---|---|---|---|---|---|---|
| long | +0.161 | 0.087 | 0.044 | -0.003 | 6.4% | 7 | 2.4% |
| short | -0.173 | 0.216 | 0.045 | +0.002 | 23.7% | 16 | 2.8% |

### Regime at the signal

|  | Trades | Per week | Win rate | Expectancy (R) | 95% range (R) | Expectancy (% of equity) | Profit factor |
|---|---|---|---|---|---|---|---|
| RANGE | 206 | 1.32 | 31.6% | -0.242 | -0.44 to -0.01 | -0.121% | 0.69 |

|  | Gross R | Slippage (R) | Fees (R) | Funding (R) | Max drawdown | Longest losing streak | Exposure |
|---|---|---|---|---|---|---|---|
| RANGE | -0.035 | 0.163 | 0.044 | +0.000 | 23.9% | 12 | 4.9% |

### Coin

|  | Trades | Per week | Win rate | Expectancy (R) | 95% range (R) | Expectancy (% of equity) | Profit factor |
|---|---|---|---|---|---|---|---|
| 1000PEPEUSDT (small sample) | 12 | 0.08 | 25.0% | -0.583 | -1.12 to +0.35 | -0.291% | 0.31 |
| 1000SATSUSDT (small sample) | 10 | 0.06 | 10.0% | -0.970 | -1.13 to -0.73 | -0.485% | 0.03 |
| 1000SHIBUSDT (small sample) | 5 | 0.03 | 20.0% | -0.254 | -1.11 to +0.89 | -0.127% | 0.65 |
| AAVEUSDT (small sample) | 7 | 0.04 | 14.3% | -0.639 | -1.11 to +0.23 | -0.320% | 0.20 |
| APTUSDT (small sample) | 2 | 0.01 | 0.0% | -1.099 | -1.16 to -1.04 | -0.550% | 0.00 |
| AVAXUSDT (small sample) | 4 | 0.03 | 25.0% | -0.326 | -1.07 to +0.61 | -0.163% | 0.32 |
| BNBUSDT (small sample) | 7 | 0.04 | 42.9% | +0.080 | -0.83 to +1.20 | +0.040% | 1.16 |
| BOMEUSDT (small sample) | 8 | 0.05 | 25.0% | -0.339 | -1.11 to +1.19 | -0.170% | 0.58 |
| BTCUSDT (small sample) | 7 | 0.04 | 0.0% | -1.050 | -1.18 to -0.98 | -0.525% | 0.00 |
| CRVUSDT (small sample) | 1 | 0.01 | 100.0% | +0.007 | - | +0.004% | undefined |
| DOGEUSDT (small sample) | 7 | 0.04 | 71.4% | +0.866 | -0.02 to +2.40 | +0.433% | 3.80 |
| ENAUSDT (small sample) | 5 | 0.03 | 60.0% | +0.731 | -1.08 to +1.66 | +0.365% | 2.71 |
| ETHUSDT (small sample) | 9 | 0.06 | 44.4% | +0.317 | -0.97 to +1.44 | +0.159% | 1.57 |
| FETUSDT (small sample) | 8 | 0.05 | 12.5% | -0.791 | -1.18 to -0.25 | -0.396% | 0.19 |
| FTMUSDT (small sample) | 9 | 0.06 | 44.4% | +0.249 | -1.10 to +1.59 | +0.125% | 1.41 |
| MEWUSDT (small sample) | 4 | 0.03 | 25.0% | -0.013 | -1.06 to +1.04 | -0.007% | 0.98 |
| NOTUSDT (small sample) | 2 | 0.01 | 50.0% | +0.631 | -1.11 to +2.37 | +0.315% | 2.13 |
| ORDIUSDT (small sample) | 12 | 0.08 | 33.3% | -0.133 | -1.01 to +0.48 | -0.066% | 0.81 |
| PEOPLEUSDT (small sample) | 5 | 0.03 | 40.0% | -0.499 | -1.14 to +0.58 | -0.250% | 0.25 |
| SAGAUSDT (small sample) | 4 | 0.03 | 25.0% | +0.227 | -0.22 to +0.67 | +0.113% | 1.60 |
| SOLUSDT (small sample) | 12 | 0.08 | 33.3% | -0.157 | -1.04 to +0.62 | -0.078% | 0.77 |
| SUIUSDT (small sample) | 11 | 0.07 | 27.3% | -0.173 | -0.95 to +0.39 | -0.086% | 0.77 |
| TIAUSDT (small sample) | 9 | 0.06 | 33.3% | +0.086 | -1.09 to +1.21 | +0.043% | 1.12 |
| TONUSDT (small sample) | 3 | 0.02 | 33.3% | +0.065 | -1.18 to +2.43 | +0.032% | 1.09 |
| TURBOUSDT (small sample) | 1 | 0.01 | 0.0% | -1.124 | - | -0.562% | 0.00 |
| WIFUSDT (small sample) | 21 | 0.13 | 42.9% | -0.694 | -2.02 to +0.66 | -0.347% | 0.46 |
| WLDUSDT (small sample) | 15 | 0.10 | 33.3% | +0.045 | -0.69 to +1.25 | +0.023% | 1.06 |
| XRPUSDT (small sample) | 6 | 0.04 | 16.7% | -0.518 | -1.11 to +0.65 | -0.259% | 0.43 |

|  | Gross R | Slippage (R) | Fees (R) | Funding (R) | Max drawdown | Longest losing streak | Exposure |
|---|---|---|---|---|---|---|---|
| 1000PEPEUSDT (small sample) | -0.434 | 0.101 | 0.050 | +0.002 | 4.4% | 6 | 0.5% |
| 1000SATSUSDT (small sample) | -0.837 | 0.098 | 0.035 | -0.001 | 5.1% | 9 | 0.3% |
| 1000SHIBUSDT (small sample) | -0.128 | 0.092 | 0.038 | +0.003 | 1.2% | 3 | 0.2% |
| AAVEUSDT (small sample) | -0.490 | 0.102 | 0.044 | -0.002 | 3.0% | 6 | 0.4% |
| APTUSDT (small sample) | -0.963 | 0.099 | 0.039 | +0.001 | 1.0% | 2 | 0.0% |
| AVAXUSDT (small sample) | -0.211 | 0.061 | 0.044 | -0.010 | 1.3% | 3 | 0.3% |
| BNBUSDT (small sample) | +0.245 | 0.089 | 0.074 | -0.002 | 1.3% | 2 | 0.5% |
| BOMEUSDT (small sample) | -0.188 | 0.120 | 0.037 | +0.005 | 2.5% | 3 | 0.4% |
| BTCUSDT (small sample) | -0.887 | 0.081 | 0.085 | +0.003 | 3.3% | 7 | 0.2% |
| CRVUSDT (small sample) | +0.093 | 0.056 | 0.027 | -0.002 | 0.6% | 0 | 0.1% |
| DOGEUSDT (small sample) | +1.006 | 0.089 | 0.048 | -0.003 | 1.4% | 1 | 0.4% |
| ENAUSDT (small sample) | +0.826 | 0.069 | 0.024 | -0.003 | 0.9% | 1 | 0.3% |
| ETHUSDT (small sample) | +0.475 | 0.087 | 0.070 | -0.001 | 1.2% | 2 | 0.4% |
| FETUSDT (small sample) | -0.648 | 0.105 | 0.043 | +0.003 | 3.4% | 6 | 0.4% |
| FTMUSDT (small sample) | +0.402 | 0.107 | 0.048 | +0.002 | 2.0% | 3 | 0.4% |
| MEWUSDT (small sample) | +0.096 | 0.083 | 0.028 | +0.002 | 1.1% | 2 | 0.2% |
| NOTUSDT (small sample) | +0.785 | 0.120 | 0.034 | -0.001 | 0.7% | 1 | 0.0% |
| ORDIUSDT (small sample) | +0.038 | 0.124 | 0.045 | -0.002 | 1.9% | 4 | 0.5% |
| PEOPLEUSDT (small sample) | -0.391 | 0.080 | 0.028 | +0.001 | 1.7% | 2 | 0.2% |
| SAGAUSDT (small sample) | +0.323 | 0.066 | 0.024 | -0.006 | 0.7% | 2 | 0.3% |
| SOLUSDT (small sample) | -0.015 | 0.078 | 0.060 | -0.003 | 2.1% | 4 | 0.5% |
| SUIUSDT (small sample) | -0.035 | 0.104 | 0.036 | +0.002 | 2.4% | 5 | 0.5% |
| TIAUSDT (small sample) | +0.207 | 0.092 | 0.036 | +0.006 | 1.7% | 2 | 0.3% |
| TONUSDT (small sample) | +0.241 | 0.119 | 0.063 | +0.006 | 1.0% | 1 | 0.1% |
| TURBOUSDT (small sample) | -0.963 | 0.131 | 0.030 | +0.000 | 0.5% | 1 | 0.0% |
| WIFUSDT (small sample) | +0.101 | 0.765 | 0.031 | +0.001 | 8.4% | 6 | 1.0% |
| WLDUSDT (small sample) | +0.176 | 0.097 | 0.033 | -0.000 | 3.0% | 6 | 0.5% |
| XRPUSDT (small sample) | -0.385 | 0.071 | 0.062 | -0.001 | 2.2% | 4 | 0.1% |

*Small sample means under 30 trades. Don't draw conclusions from it.*

### Year of entry

|  | Trades | Per week | Win rate | Expectancy (R) | 95% range (R) | Expectancy (% of equity) | Profit factor |
|---|---|---|---|---|---|---|---|
| 2024 | 206 | 1.32 | 31.6% | -0.242 | -0.44 to -0.01 | -0.121% | 0.69 |

|  | Gross R | Slippage (R) | Fees (R) | Funding (R) | Max drawdown | Longest losing streak | Exposure |
|---|---|---|---|---|---|---|---|
| 2024 | -0.035 | 0.163 | 0.044 | +0.000 | 23.9% | 12 | 4.9% |

### Walk-forward fold

|  | Trades | Per week | Win rate | Expectancy (R) | 95% range (R) | Expectancy (% of equity) | Profit factor |
|---|---|---|---|---|---|---|---|
| 1: 2023-09 to 2023-11 (small sample) | 0 | 0.00 | - | - | - | - | - |
| 2: 2023-12 to 2024-02 (small sample) | 0 | 0.00 | - | - | - | - | - |
| 3: 2024-03 to 2024-05 (small sample) | 0 | 0.00 | - | - | - | - | - |
| 4: 2024-06 to 2024-08 (small sample) | 0 | 0.00 | - | - | - | - | - |
| 5: 2024-09 to 2024-11 | 206 | 15.85 | 31.6% | -0.242 | -0.46 to -0.04 | -0.121% | 0.69 |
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
| 5: 2024-09 to 2024-11 | -0.035 | 0.163 | 0.044 | +0.000 | 23.9% | 12 | 58.6% |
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
| too many positions in this direction | 145 |
| already in this coin | 58 |
| costs too high | 21 |
| too much open risk | 3 |
| stop too close or too far | 1 |

### Trades to check

| Flag | Trades |
|---|---|
| gap past stop | 1 |

## C-30m, walk-forward

![Equity and drawdown for C-30m, walk-forward](phase-2-development-report-run1-invalid-charts/c-30m-walk-forward.png)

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

![Equity and drawdown for C-1h, walk-forward](phase-2-development-report-run1-invalid-charts/c-1h-walk-forward.png)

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
| B-1h | Normal | 206 | 1.32 | 31.6% | -0.242R | -0.44 to -0.01 | 0.69 | 23.9% |
| B-1h | Entry 15 minutes later | 191 | 1.22 | 34.0% | -0.225R | -0.50 to +0.04 | 0.72 | 25.3% |
| B-1h | 2x slippage | 206 | 1.32 | 30.6% | -0.316R | -0.52 to -0.08 | 0.62 | 29.5% |
| B-1h | 3x slippage | 206 | 1.32 | 28.6% | -0.429R | -0.65 to -0.17 | 0.53 | 37.2% |
| B-1h | Without portfolio limits | 388 | 2.48 | 32.2% | -0.189R | -0.43 to +0.05 | 0.74 | 44.2% |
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
| 6: 2024-12 to 2025-02 | no trades | no trades | no trades | no trades | no trades |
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
| B-1h | none | 1 of 12 | 206 | 1.32 | 31.6% | -0.242R | -0.44 to -0.01 | 0.69 | 23.9% |
| B-1h | funding | 2 of 12 | 351 | 2.24 | 31.1% | -0.259R | -0.42 to -0.10 | 0.66 | 38.3% |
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
| B-1h | none | 1 of 12 | 206 | 1.32 | 31.6% | -0.242R | -0.44 to -0.01 | 0.69 | 23.9% |
| B-1h | funding | 2 of 12 | 351 | 2.24 | 31.1% | -0.259R | -0.42 to -0.10 | 0.66 | 38.3% |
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
