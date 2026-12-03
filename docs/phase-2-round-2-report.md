# Phase 2, round 2 development report: H2a and H2b

> **Survivorship bias:** The watchlists are rebuilt each month using only earlier volume, and include coins that later faded or were delisted. Some bias can remain: contract types come from today's records (plus the user's decisions on five contracts), fees and rules are today's, and it covers only Binance USDT perpetuals. BTC, used as a benchmark, was chosen with hindsight.

> **Warning:** **Some archive candles are unreliable.** 27 excluded entries count as missing. The full list is near the end.

> **Warning:** **Slippage isn't calibrated,** because there's no order-book data. Today's fees (0.05% taker) are applied to every year.

> **Warning:** **H2b's shorts have no stops, and exchange liquidations aren't modelled.** Its real risk could be higher than these results show.

> **Warning:** **Funding gaps aren't filled.** They affect these coins: AKE, BANK, BEAT, DEXE, ENA, H, HYPE, LAB, ONDO, RAVE, SIREN, SKYAI, TAO, VELVET, 币安人生. A position held during a gap pays a cautious extra cost and is flagged.

- **Purpose:** Round 2 walk-forward tests, before the holdout. Development results only.
- **Period:** 2023-09-01 00:00 to 2026-09-01 00:00 UTC, not including the end
- **Data as of:** 2026-09-01 00:00 UTC
- **Generated:** 2026-12-01 10:22 UTC
- **Code:** commit `ea7074e8a22f`, rules `8631924e5d2e`
- **Settings:** `af7ca9e0d7d4`. **Data:** `5fabf7026936`.
- **Variants tried so far:** 244, in 782 runs (0 failed or unfinished). **The more variants are tried, the more likely it is that one looks good by luck.**

- **Approved plan:** [phase-2-round-2-plan.md](phase-2-round-2-plan.md), commit `285d99df84d9`, SHA-256 `2b58dd949d8a`. It was committed by itself, before any round 2 code.
- **Approved H2-only note:** [phase-2-round-2-h2-run-note.md](phase-2-round-2-h2-run-note.md), commit `dde7cd976915`, SHA-256 `31016361b497`. It was committed by itself, before its code changes and before any round 2 strategy ran on real data.
- **The variant count above** also includes test procedures, such as random entries and buy-and-hold. The next section has the number of rule variants.

## Result

**No edge found. No strategy that was run passed every development test, so none can use the holdout or paper trading.** No strategy backtests have been run on the holdout. Some data from those dates was used for data-quality checks and early watchlist work.

**H1 and H3 weren't run on real data, so this says nothing about whether they work.** None of their signals were calculated. They share a random test. On made-up data without an edge, H3 reached its stop limit for trades that happen together, and H1 was 1 below it. Both wait for a new comparison that has to pass calibration first. **The pass limits still allow for four strategies,** so running only two didn't make them easier.

| Strategy | Decision | Folds traded | Result after costs | Failed tests |
|---|---|---|---|---|
| H2a | **Rejected** | 9 of 12 | -74.8% total, Sharpe -0.55 | 12 |
| H2b | **Rejected** | 10 of 12 | +138.6% total, Sharpe 1.10 | 2 |

**Rule variants: 176 before round 2, and 184 now.** With that many, some can look good just by luck, and these tests don't fully correct for it. **These dates aren't fresh:** round 1 used them, and round 2's ideas came after seeing its results.

Only training results choose a variant. If none qualifies, that fold isn't traded and counts as not positive. Variants that weren't chosen never run on test periods.

### H2a and H2b: pass rules

Every rule must pass.

| Rule | H2a | H2b |
|---|---|---|
| Total return above 0 after all costs | **Fail**: -74.807% | Pass: +138.574% |
| Sharpe ratio of at least 1.0 | **Fail**: -0.55 | Pass: 1.10 |
| At least 365 days with positions | Pass: 547 | Pass: 790 |
| Positive in at least 7 of 12 folds, each with at least 21 days with positions | **Fail**: 2 of 12 | **Fail**: 6 of 12 |
| Random coins, after all costs: p at most 0.01 | **Fail**: p = 0.3726 | Pass: p = 0.0100 |
| Random coins, before fees and slippage: p at most 0.01 | **Fail**: p = 0.3716 | Pass: p = 0.0100 |
| Daily return not explained by BTC: 5th bootstrap percentile above 0 | **Fail**: -0.265% | Pass: +0.017% |
| Sharpe ratio above 0 with orders 15 minutes later | **Fail**: -0.50 | Pass: 1.12 |
| Total return above 0 with 2x slippage | **Fail**: -77.384% | Pass: +107.279% |
| Average above 0 without its best coin | **Fail**: -0.104% without ETHUSDT | Pass: +0.062% without LABUSDT |
| Average above 0 without its best test period | **Fail**: -0.119% without 11: 2026-03 to 2026-05 | Pass: +0.056% without 12: 2026-06 to 2026-08 |
| Max drawdown: H2a no worse than BTC's, and H2b at most 30% | **Fail**: 90.7%, limit 54.6% | **Fail**: 44.3%, limit 30.0% |
| Extra test: H2a's Sharpe ratio is above BTC's, and H2b's beta is from -0.2 to +0.2 | **Fail**: -0.55 compared with 0.86 | Pass: beta +0.02 |
| A final variant qualifies using the last 6 months before the holdout | Pass: 30d-top20 | Pass: 7d-top10 |

### Compared with buy and hold

The same period, fees, slippage and funding. The baselines were run again and match the corrected round 1 results exactly. Costs and funding are in dollars, starting from $10,000. The strategies' own costs are below.

|  | Total return | Max drawdown | Sharpe ratio | Fees and slippage ($) | Funding ($) |
|---|---|---|---|---|---|
| BTC | +142.5% | 54.6% | 0.86 | 32 | -5,447 |
| Each month's watchlist, equal amounts | -25.4% | 82.4% | 0.24 | 433 | -816 |
| H2a | -74.8% | 90.7% | -0.55 | - | - |
| H2b | +138.6% | 44.3% | 1.10 | - | - |

## Chosen variants

To qualify in training, H2a and H2b need at least 60 days with positions and a Sharpe ratio above 0. **The final row wasn't used for any of these test results.**

| Test period | H2a | H2b |
|---|---|---|
| 1: 2023-09 to 2023-11 | not traded | not traded |
| 2: 2023-12 to 2024-02 | 30d-top20 | 30d-top20 |
| 3: 2024-03 to 2024-05 | 30d-top10 | 7d-top10 |
| 4: 2024-06 to 2024-08 | 7d-top10 | 7d-top10 |
| 5: 2024-09 to 2024-11 | not traded | not traded |
| 6: 2024-12 to 2025-02 | 7d-top10 | 7d-top10 |
| 7: 2025-03 to 2025-05 | 7d-top10 | 7d-top10 |
| 8: 2025-06 to 2025-08 | not traded | 30d-top10 |
| 9: 2025-09 to 2025-11 | 30d-top20 | 30d-top20 |
| 10: 2025-12 to 2026-02 | 30d-top20 | 7d-top10 |
| 11: 2026-03 to 2026-05 | 7d-top10 | 7d-top10 |
| 12: 2026-06 to 2026-08 | 7d-top10 | 7d-top10 |
| **Final (Mar-Aug 2026)** | 30d-top20 | 7d-top10 |

> **There are no trades per week,** because H2a and H2b hold portfolios. Their rebalances and orders per week are below. An order isn't a trade: it opens, changes or closes a position.

## Data sources

| Data | Source | First | Last |
|---|---|---|---|
| 15m candles (30m, 1h and 4h are built from them) | data.binance.vision monthly klines | 2022-11-01 00:00 | 2026-08-31 23:45 |
| Funding settlements | data.binance.vision monthly fundingRate | 2022-11-01 00:00 | 2026-08-31 20:00 |

## H2a and H2b: before costs, costs and after costs

The average daily share of equity x 365, without compounding: `net = gross - slippage - fees + funding`. Negative funding means paid. Slippage and fees are costs, so higher is worse. Every day counts, including days without positions. Turnover is the total value of all orders / equity. Orders aren't trades: each one opens, changes or closes a position. They include the extra closes and openings between folds.

| Strategy | Gross | Slippage | Fees | Funding | Net | Turnover each year | Rebalances per week | Orders per week |
|---|---|---|---|---|---|---|---|---|
| H2a | -26.56% | +3.61% | +1.74% | +1.45% | -30.45% | 34.7x | 0.79 | 2.56 |
| H2b | +31.29% | +4.84% | +2.32% | +9.40% | +33.54% | 46.4x | 0.88 | 5.78 |

### H2a and H2b: training results for every variant

> **These are training results, not evidence of an edge.** Windows overlap, variants share trades and positions, and the best variant is chosen from these results. Each value is the average of 13 windows: one for each test period, and one for the final choice. The trial log has every window.

| Strategy | Variant | Days with positions | Gross | Slippage | Fees | Funding | Net | Average Sharpe | Windows above 0 |
|---|---|---|---|---|---|---|---|---|---|
| H2a | 7d-top10 | 84 to 148 | +50.49% | +4.80% | +2.35% | +4.66% | +48.00% | 0.68 | 9 of 13 |
| H2a | 7d-top20 | 91 to 162 | +30.19% | +7.25% | +2.94% | +3.82% | +23.82% | 0.24 | 8 of 13 |
| H2a | 30d-top10 | 96 to 155 | +5.26% | +3.71% | +1.76% | +7.86% | +7.64% | -0.02 | 5 of 13 |
| H2a | 30d-top20 | 98 to 162 | +18.62% | +5.99% | +2.25% | +9.50% | +19.88% | 0.12 | 8 of 13 |
| H2b | 7d-top10 | 134 to 170 | +53.13% | +5.17% | +2.71% | +7.71% | +52.96% | 1.68 | 11 of 13 |
| H2b | 7d-top20 | 148 to 183 | +10.68% | +8.81% | +3.82% | +6.20% | +4.24% | 0.09 | 7 of 13 |
| H2b | 30d-top10 | 134 to 177 | +17.57% | +3.66% | +2.02% | +11.44% | +23.33% | 0.65 | 8 of 13 |
| H2b | 30d-top20 | 160 to 183 | +43.18% | +6.44% | +2.66% | +13.53% | +47.60% | 1.04 | 10 of 13 |

### H2a and H2b: random coins

Sharpe ratios. Each simulation has the same rebalances, number of positions, sizes and costs, with random coins that passed every rule except those about the score. Each side keeps as many old coins as the strategy did, if they're still allowed. The last column is the average number of those that couldn't be kept in each simulation. "Before costs" means before fees and slippage, but after funding.

| Strategy | After costs | Random median | Random 99th percentile | p | Before costs | Random 99th percentile, before costs | p, before costs | Couldn't be kept |
|---|---|---|---|---|---|---|---|---|
| H2a | -0.55 | -0.64 | 0.10 | 0.3726 | -0.46 | 0.20 | 0.3716 | 0.12 |
| H2b | 1.10 | -0.23 | 1.05 | 0.0100 | 1.33 | 1.31 | 0.0100 | 0.69 |

### H2a and H2b: delay, slippage, leverage and the worst fills

Orders 15 minutes later and 2x slippage are pass rules. Exposure is the total value of all positions / equity. H2a sells coins to pay any negative balance. If nothing can trade, it can go above 1x until something does. H2b's shorts can make its exposure go above 1x, and the backtest doesn't model exchange liquidations.

| Strategy | Test | Total return | Sharpe | Max drawdown | Highest exposure | Lowest cash ($) | Highest slippage in one fill | Lost everything |
|---|---|---|---|---|---|---|---|---|
| H2a | Normal | -74.8% | -0.55 | 90.7% | 1.000x | 0.05 | 1.51% | No |
| H2a | Orders 15 minutes later | -71.7% | -0.50 | 89.5% | 1.000x | 0.00 | 1.57% | No |
| H2a | 2x slippage | -77.4% | -0.62 | 91.5% | 1.000x | 0.00 | 3.01% | No |
| H2a | 3x slippage | -79.7% | -0.68 | 92.2% | 1.000x | 0.00 | 4.52% | No |
| H2b | Normal | +138.6% | 1.10 | 44.3% | 1.413x | 8,205.38 | 2.14% | No |
| H2b | Orders 15 minutes later | +142.4% | 1.12 | 44.3% | 1.413x | 8,183.10 | 1.48% | No |
| H2b | 2x slippage | +107.3% | 0.95 | 46.4% | 1.414x | 7,785.77 | 4.19% | No |
| H2b | 3x slippage | +80.7% | 0.79 | 49.8% | 1.415x | 7,285.09 | 6.14% | No |

## H2a, walk-forward

![Equity and drawdown for H2a](phase-2-round-2-report-charts/h2a-walk-forward.png)

### Walk-forward fold

Each fold starts and ends with no positions.

| Fold | Variant | Days with positions | Return after costs |
|---|---|---|---|
| 1: 2023-09 to 2023-11 | not traded | 0 | +0.00% |
| 2: 2023-12 to 2024-02 | 30d-top20 | 84 | +14.22% |
| 3: 2024-03 to 2024-05 | 30d-top10 | 75 | -6.65% |
| 4: 2024-06 to 2024-08 | 7d-top10 | 64 | -44.43% |
| 5: 2024-09 to 2024-11 | not traded | 0 | +0.00% |
| 6: 2024-12 to 2025-02 | 7d-top10 | 50 | -4.60% |
| 7: 2025-03 to 2025-05 | 7d-top10 | 62 | -23.74% |
| 8: 2025-06 to 2025-08 | not traded | 0 | +0.00% |
| 9: 2025-09 to 2025-11 | 30d-top20 | 49 | -8.45% |
| 10: 2025-12 to 2026-02 | 30d-top20 | 49 | -45.38% |
| 11: 2026-03 to 2026-05 | 7d-top10 | 64 | +27.12% |
| 12: 2026-06 to 2026-08 | 7d-top10 | 50 | -8.08% |

### Year

| Year | Days | Days with positions | Return | Sharpe |
|---|---|---|---|---|
| 2023 | 122 | 31 | +34.98% | 2.49 |
| 2024 | 366 | 216 | -51.16% | -0.81 |
| 2025 | 365 | 161 | -49.75% | -0.95 |
| 2026 | 243 | 139 | -23.95% | -0.62 |

### BTC's regime at the start of each day

Daily returns added together, without compounding. BTC's regime didn't choose these days, except through the approved rules.

| Regime | Days | Days with positions | Total of daily returns |
|---|---|---|---|
| UNKNOWN | 2 | 0 | +0.00% |
| CHAOS | 80 | 33 | +24.31% |
| TREND_UP | 365 | 222 | -39.48% |
| TREND_DOWN | 240 | 59 | -28.42% |
| RANGE | 409 | 233 | -47.85% |

### Longs and shorts

Net profit, as a share of each day's starting equity and then added together. Each day counts for the side chosen at the latest rebalance. A coin that's being closed counts for its earlier side. This is approximate on days when a coin changes sides, and for delayed closes.

| Side | Total |
|---|---|
| Longs | -91.44% |
| Shorts | +0.00% |

### Coin

Net profit, as a share of each day's starting equity and then added together. All coins together: **-91.44%**.

| Coin | Total |
|---|---|
| ETHUSDT | +22.15% |
| AVAXUSDT | +16.38% |
| HYPEUSDT | +13.64% |
| ZECUSDT | +11.74% |
| TRBUSDT | +11.11% |
| BNBUSDT | +10.55% |
| ORDIUSDT | +8.00% |
| BLURUSDT | +6.91% |
| 1000SATSUSDT | +6.51% |
| ENSUSDT | +6.09% |
| FARTCOINUSDT | +3.41% |
| BIOUSDT | +2.66% |
| 1000PEPEUSDT | +0.74% |
| MATICUSDT | -0.22% |
| RIVERUSDT | -0.58% |
| TIAUSDT | -1.20% |
| LINKUSDT | -1.62% |
| INJUSDT | -2.23% |
| DOTUSDT | -2.51% |
| 1000SHIBUSDT | -2.76% |
| FILUSDT | -2.91% |
| BCHUSDT | -3.04% |
| ICPUSDT | -4.03% |
| NEARUSDT | -4.25% |
| LABUSDT | -4.33% |
| LTCUSDT | -4.64% |
| ARBUSDT | -4.89% |
| PIPPINUSDT | -4.93% |
| OPUSDT | -5.07% |
| RUNEUSDT | -5.07% |
| TAOUSDT | -5.91% |
| RAVEUSDT | -8.12% |
| SEIUSDT | -9.61% |
| SUIUSDT | -9.94% |
| WLDUSDT | -10.33% |
| PEOPLEUSDT | -11.43% |
| DOGEUSDT | -12.08% |
| XRPUSDT | -12.32% |
| ADAUSDT | -13.43% |
| SOLUSDT | -30.49% |
| WIFUSDT | -33.35% |

### Skipped orders and things to check

Rebalances that chose no coins: 41.

| Type | Reason | Count |
|---|---|---|
| Skipped order | change under the minimum order | 3 |
| Flag | sold to pay a negative balance | 28 |

## H2b, walk-forward

![Equity and drawdown for H2b](phase-2-round-2-report-charts/h2b-walk-forward.png)

### Walk-forward fold

Each fold starts and ends with no positions.

| Fold | Variant | Days with positions | Return after costs |
|---|---|---|---|
| 1: 2023-09 to 2023-11 | not traded | 0 | +0.00% |
| 2: 2023-12 to 2024-02 | 30d-top20 | 91 | +2.42% |
| 3: 2024-03 to 2024-05 | 7d-top10 | 82 | -5.73% |
| 4: 2024-06 to 2024-08 | 7d-top10 | 78 | -14.91% |
| 5: 2024-09 to 2024-11 | not traded | 0 | +0.00% |
| 6: 2024-12 to 2025-02 | 7d-top10 | 69 | +8.51% |
| 7: 2025-03 to 2025-05 | 7d-top10 | 90 | -0.75% |
| 8: 2025-06 to 2025-08 | 30d-top10 | 50 | +0.32% |
| 9: 2025-09 to 2025-11 | 30d-top20 | 84 | +27.24% |
| 10: 2025-12 to 2026-02 | 7d-top10 | 76 | -4.00% |
| 11: 2026-03 to 2026-05 | 7d-top10 | 85 | +46.77% |
| 12: 2026-06 to 2026-08 | 7d-top10 | 85 | +49.93% |

### Year

| Year | Days | Days with positions | Return | Sharpe |
|---|---|---|---|---|
| 2023 | 122 | 31 | +11.76% | 1.81 |
| 2024 | 366 | 244 | -18.76% | -0.77 |
| 2025 | 365 | 300 | +33.16% | 1.21 |
| 2026 | 243 | 215 | +97.35% | 2.46 |

### BTC's regime at the start of each day

Daily returns added together, without compounding. BTC's regime didn't choose these days, except through the approved rules.

| Regime | Days | Days with positions | Total of daily returns |
|---|---|---|---|
| UNKNOWN | 2 | 0 | +0.00% |
| CHAOS | 80 | 47 | +16.41% |
| TREND_UP | 365 | 251 | +11.02% |
| TREND_DOWN | 240 | 186 | +68.98% |
| RANGE | 409 | 306 | +4.28% |

### Longs and shorts

Net profit, as a share of each day's starting equity and then added together. Each day counts for the side chosen at the latest rebalance. A coin that's being closed counts for its earlier side. This is approximate on days when a coin changes sides, and for delayed closes.

| Side | Total |
|---|---|
| Longs | +51.84% |
| Shorts | +48.86% |

### Coin

Net profit, as a share of each day's starting equity and then added together. All coins together: **+100.70%**.

| Coin | Total |
|---|---|
| LABUSDT | +32.28% |
| FARTCOINUSDT | +29.62% |
| 1000PEPEUSDT | +24.74% |
| ETHUSDT | +17.40% |
| ZECUSDT | +12.46% |
| PEOPLEUSDT | +8.57% |
| ENAUSDT | +8.10% |
| PIPPINUSDT | +6.37% |
| BIOUSDT | +6.13% |
| TRBUSDT | +5.47% |
| BLURUSDT | +5.39% |
| HYPEUSDT | +5.00% |
| DOGEUSDT | +4.78% |
| AVAXUSDT | +4.08% |
| PENGUUSDT | +4.07% |
| 1000SATSUSDT | +3.86% |
| MYXUSDT | +3.56% |
| ENSUSDT | +3.11% |
| SOLUSDT | +2.38% |
| BANKUSDT | +1.73% |
| TIAUSDT | +1.52% |
| 1000BONKUSDT | +1.12% |
| DYDXUSDT | +1.08% |
| XRPUSDT | +0.90% |
| BCHUSDT | +0.89% |
| MATICUSDT | -0.13% |
| BNBUSDT | -0.17% |
| ETCUSDT | -0.37% |
| ARBUSDT | -0.45% |
| AAVEUSDT | -0.66% |
| ORDIUSDT | -1.19% |
| NEARUSDT | -1.31% |
| DOTUSDT | -1.31% |
| INJUSDT | -1.54% |
| 1000SHIBUSDT | -1.66% |
| OPUSDT | -2.52% |
| TRUMPUSDT | -2.69% |
| RIVERUSDT | -3.01% |
| MOODENGUSDT | -3.77% |
| LTCUSDT | -3.85% |
| RUNEUSDT | -4.08% |
| FILUSDT | -4.40% |
| LINKUSDT | -4.91% |
| TAOUSDT | -5.06% |
| ADAUSDT | -5.64% |
| WLDUSDT | -6.82% |
| SEIUSDT | -7.06% |
| SUIUSDT | -7.59% |
| RAVEUSDT | -9.60% |
| WIFUSDT | -14.15% |

### Skipped orders and things to check

Rebalances that chose no coins: 19.

| Type | Reason | Count |
|---|---|---|
| Skipped order | change under the minimum order | 10 |
| Flag | missing funding, cautious cost used | 2 |

## December 2023 list: DOT or SUI

Archive and API volumes differ on a few days. Using API volume would swap DOT and SUI at the bottom of this list. The saved list was kept, as in round 1. This shows how often each coin was used that month. A coin that isn't on the saved list is never used, so this doesn't show the results it could have had.

| Strategy | Coin | Used |
|---|---|---|
| H2a | DOT | 1 rebalances |
| H2b | DOT | 1 rebalances |
| H2a | SUI | 0 rebalances |
| H2b | SUI | 0 rebalances |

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
- **H2-only note:** `31016361b4972eece65d2e008df45c59e303db6e720d4dcce2cba4391299027a`
