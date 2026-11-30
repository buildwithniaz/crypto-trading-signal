# Phase 2 buy-and-hold baselines

> **Survivorship bias:** BTC was chosen with hindsight, as a market that survived. The watchlists are rebuilt each month using only earlier volume, and include coins that later faded or were delisted. Contract types come from today's records, plus the user's decisions on five contracts. Today's fees are used for every year. It covers only Binance USDT perpetuals.

> **These are only baselines.** They don't affect any strategy result or promotion rule. They replace the invalid buy-and-hold results in the [development report](phase-2-development-report.md). No strategies were run, and the holdout hasn't been opened. Slippage isn't calibrated, because there's no order-book data. Candles that aren't reliable count as missing, and missing funding isn't filled in, so it costs nothing here.

- **Period:** 2023-09-01 00:00 to 2026-09-01 00:00 UTC
- **Data as of:** 2026-09-01 00:00 UTC
- **Generated:** 2026-11-30 11:59 UTC
- **Code:** commit `8af85084410f`, rules `a97b0afbad4c`
- **Settings:** `af7ca9e0d7d4`. **Data:** `5fabf7026936`. **Watchlists:** `844a2078fc74`.
- **Trial log:** 176 rule variants, in 760 runs (0 failed or unfinished). Baselines are logged, but they aren't rule variants.

## Results

Results include fees, slippage and funding. Costs, funding and cash are in dollars, starting from $10,000. Negative funding means paid.

|  | Total return | Max drawdown | Fees and slippage ($) | Funding ($) |
|---|---|---|---|---|
| BTC | +142.5% | 54.6% | 32 | -5,447 |
| Each month's watchlist, equal amounts | -25.4% | 82.4% | 433 | -816 |

## Leverage check

If funding makes cash negative, it sells just enough at the next open to bring cash back to zero, **after that sale's slippage and fee**. It sells the largest holding first. Each sale is at least the $10 minimum order, or the whole holding if that's smaller. Any extra cash pays later funding. It never shorts, so exposure (value held / equity) can't be above 1x unless cash is negative. The table uses cash and exposure after any orders at each 15m candle. If no coin it holds is trading, it can't sell, so exposure can be above 1x until one trades again. **If that happens, the last column says No.**

|  | Lowest cash ($) | Highest exposure | Sales to cover funding | Never above 1x? |
|---|---|---|---|---|
| BTC | 0.00 | 1.0000x | 530 | Yes |
| Each month's watchlist, equal amounts | 0.00 | 1.0000x | 224 | Yes |

## Data sources

| Data | Source | First | Last |
|---|---|---|---|
| 15m candles (30m, 1h and 4h are built from them) | data.binance.vision monthly klines | 2022-11-01 00:00 | 2026-08-31 23:45 |
| Funding settlements | data.binance.vision monthly fundingRate | 2022-11-01 00:00 | 2026-08-31 20:00 |
