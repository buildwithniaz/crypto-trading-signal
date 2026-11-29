# Data-quality report: 29 November 2026

- **Data as of:** 2026-11-29 17:40 UTC. Newest closed candle: 17:30 UTC.
- **Sources:** Binance USDT perpetuals (`binanceusdm`): the REST API, plus the
  `data.binance.vision` archive for older open interest (OI).
- **Scope:** 21 coins. Candles at 15m, 30m and 1h; funding; OI at 30m and 1h.
- **How it was checked:** data was updated first. Database queries used the
  SELECT-only `signalbot_readonly` user. Random candles were downloaded again from Binance.

## Verdict

| Data | Ready for Phase 2? | Main result |
|---|---|---|
| Candles | **Yes** | None missing or invalid. 31,437 of 31,437 re-downloaded candles match. |
| Funding | **Yes, with one known gap** | Six coins are missing the same settlement. It's flagged, not filled. |
| Recent OI (API, from 1 Nov 2026) | **Yes, with the 15-minute lag** | No gaps. Every reading shared with the verified archive matches. |
| Older OI (verified archive) | **Not yet** | Bad values on 15 Oct 2026 passed the time check. See issue 1. |

The candles are accurate, but the **choice of coins is biased** for backtests. See issue 2.

## Issues

### 1. Bad OI values on 15 October 2026 (must fix)

The archive has wrong OI amounts from about 10:55 to 12:30 UTC, then zero or
missing readings until about 15:00. For example:

| Coin | Normal amount | During the problem |
|---|---|---|
| WLD | 179.5M | 31.7M–49.9M (as much as 82% lower) |
| PUMP | 20.9B | 32.6B–33.6B (as much as 61% higher) |
| NEAR | - | 51–57% lower |
| ETH | 2.31M | 1.88M–1.97M (15–19% lower) |

- **Affected:** 12 of the 16 coins marked clear that day changed by more than 10%:
  DOGE, ETH, EVAA, LINK, NEAR, PUMP, SUI, TAO, UNI, WLD, XRP and ZEC. SOL moved
  by up to 5%. AAVE, BNB and BTC look normal at these times, but AAVE has a value
  error at 14:00. That isn't enough to trust them.
- **Already excluded:** 1000PEPE, ADA, AKE, ENA and HYPE were marked unclear.
- **Why the check missed it:** it finds *when* a reading was taken by comparing
  value / amount with the price. If both are wrong by the same factor, the price
  still looks right. **"Verified" means the time is verified, not the amount.**
  The check also uses median errors, so it can miss isolated bad readings.
- **Stored now:** 725 verified 30m readings and 357 1h readings for that day,
  across 16 coins.
- **Recommended:** mark the day unclear for all 21 coins and remove its
  verified readings. Keep the original archive unchanged. Make the exclusion
  permanent, so checking again can't bring the day back. Add automatic checks
  for wrong values and for jumps that affect many coins at once.

The same two tests were run on the full verified history:
- **Implied price vs the 15m candle open:** 684,928 readings compared. 6 differ
  by more than 2%. Only 2 differ by more than 5%, **both on 15 October** (TAO
  11:30 and AAVE 14:00). The other four are AKE (3) and EVAA (1). One of the AKE
  readings is the same in the API.
- **Sudden moves that reverse:** 40 moves of more than 10% returned to within 5%
  of their starting level within 3 hours. 15 October stands out, with 12 coins
  affected, mostly at 11:00. The next highest is 10 October 2025, with four
  coins. That day also had some of the largest price moves, so real OI changes
  are likely, but this isn't confirmed. Other days had one or two coins.

These tests can't find every wrong amount, such as errors below 10% or errors
that don't reverse. No second source was used to check older Binance OI amounts.

### 2. Survivorship bias (must address in Phase 2)

The two-year history covers coins chosen on 29 November 2026, not the coins that
would have been chosen at the time. Delisted and faded coins are missing, so
backtests will look better than they should. There's only one watchlist
snapshot so far. Phase 2 must rebuild past watchlists or clearly limit its claims.

### 3. Shorter history for four coins

| Coin | Candles start |
|---|---|
| HYPE | 2025-05-30 |
| PUMP | 2025-07-10 |
| AKE | 2025-09-26 |
| EVAA | 2025-10-03 |

Their history starts at listing, so these aren't gaps. Results for these coins
cover fewer market conditions than the other 17, which have the full two years.

### 4. Extreme moves in smaller coins

The largest 15m moves (open to close) include EVAA +64% (2025-10-10), AKE +59%
followed by -52% (2026-09-02), and WLD -43% (2025-10-10). The candles pass every
check, but **a backtest with a small fixed slippage could not have traded these
prices**. EVAA's +64% candle had only about $0.7M of volume. Phase 2 needs
slippage based on volume and volatility.

### 5. Known gaps (none filled in)

- **Funding:** the 04:00 UTC settlement on 24 June 2026 is missing for AKE, ENA,
  EVAA, HYPE, PUMP and TAO. Binance doesn't return it for the two coins checked
  again (TAO and HYPE). All six are still marked `review`.
- **Original archive OI:** 165 readings at 30m and 90 at 1h are `unavailable`
  after three clean checks, all made within about an hour on 29 November.
- **Unclear OI days:** 11 of 14,295 coin-days are excluded. Fixing issue 1 will
  add 16 more, for a total of 27.

## Results

### Candles

| Timeframe | Expected | Saved | Missing |
|---|---|---|---|
| 15m | 1,374,673 | 1,374,673 | 0 |
| 30m | 687,328 | 687,328 | 0 |
| 1h | 343,643 | 343,643 | 0 |

| Check, across all 2,405,644 candles | Result |
|---|---|
| Invalid prices or volume | 0 |
| Wrong close time | 0 |
| Saved before closing | 0 |
| Changed after first being saved | 0 |
| 15m candles with no volume or no price movement | 0 |
| 15m open over 1% away from the previous close | 0 |
| 15m combined into 30m | 687,328 compared, 0 mismatches |
| 30m combined into 1h | 343,643 compared, 0 mismatches |
| Random blocks downloaded again (63 series x 499 candles) | 31,437 compared, all identical |

### Funding

53,092 settlements. Coins don't all use the same interval, and it can change:

| Hours between settlements | Count | Coins |
|---|---|---|
| 1 | 36 | 1 |
| 4 | 20,179 | 6 |
| 8 | 32,856 | 21 |

The six flagged gaps are 8-hour gaps, so the 8-hour count includes them. **Use
each actual settlement, never a fixed 8-hour schedule.** The lowest rates were
AKE -2.00%, EVAA -1.94% and ZEC -1.64% per settlement, a major cost for short
positions. These rates weren't checked against a second source.

### Open interest

| Series | 30m | 1h | Use |
|---|---|---|---|
| Original archive | 685,420 | 342,692 | **Never** (some labels are 5 minutes early) |
| Verified archive | 684,928 | 342,427 | After issue 1 is fixed |
| API | 28,371 | 14,175 | Yes |

- **API gaps:** none, from 1 November 2026 to the newest reading.
- **Verified archive vs API:** 39,826 readings shared (26,558 at 30m and 13,268
  at 1h), 0 mismatches. They cover 1-27 November 2026, so this doesn't check
  values from other dates, including 15 October.
- **Days by time shift:** 3,023 with none, 11,261 with 5 minutes, 11 unclear.
- **Verified readings on unclear days:** 0. **Readings of zero or less:** 0.
- **Point-in-time rule:** at signal time t, use only readings at or before
  t - 15 minutes. **This isn't in the code yet.** It belongs where Phase 2 reads OI.

### Each coin

"Verified OI" is the share of expected 30m readings that were saved, up to the
last archive day checked (27 November 2026). It doesn't measure whether values
are correct, and it's from before issue 1 is fixed.

| Coin | Candles from | 15m candles | Largest 15m move | Funding | Unclear OI days | Verified OI |
|---|---|---|---|---|---|---|
| 1000PEPE | 2024-11-29 | 70,093 | 31.5% | 2,191 | 2 | 99.700% |
| AAVE | 2024-11-29 | 70,093 | 24.4% | 2,191 | 0 | 99.963% |
| ADA | 2024-11-29 | 70,093 | 29.6% | 2,191 | 1 | 99.828% |
| AKE | 2025-09-26 | 41,204 | 58.8% | 2,601 | 2 | 99.644% |
| BNB | 2024-11-29 | 70,093 | 11.7% | 2,191 | 0 | 99.974% |
| BTC | 2024-11-29 | 70,093 | 4.6% | 2,191 | 0 | 99.974% |
| DOGE | 2024-11-29 | 70,093 | 15.7% | 2,191 | 0 | 99.966% |
| ENA | 2024-11-29 | 70,093 | 9.5% | 4,380 | 1 | 99.831% |
| ETH | 2024-11-29 | 70,093 | 9.7% | 2,191 | 0 | 99.971% |
| EVAA | 2025-10-03 | 40,540 | 64.2% | 2,533 | 1 | 99.846% |
| HYPE | 2025-05-30 | 52,636 | 12.6% | 3,289 | 2 | 99.695% |
| LINK | 2024-11-29 | 70,093 | 27.5% | 2,191 | 0 | 99.960% |
| NEAR | 2024-11-29 | 70,093 | 13.4% | 2,191 | 0 | 99.960% |
| PUMP | 2025-07-10 | 48,712 | 27.7% | 3,044 | 1 | 99.835% |
| SOL | 2024-11-29 | 70,093 | 11.6% | 2,191 | 0 | 99.971% |
| SUI | 2024-11-29 | 70,093 | 26.9% | 2,191 | 1 | 99.834% |
| TAO | 2024-11-29 | 70,093 | 18.3% | 4,380 | 0 | 99.963% |
| UNI | 2024-11-29 | 70,093 | 34.1% | 2,191 | 0 | 99.963% |
| WLD | 2024-11-29 | 70,093 | 43.4% | 2,191 | 0 | 99.971% |
| XRP | 2024-11-29 | 70,093 | 17.7% | 2,191 | 0 | 99.971% |
| ZEC | 2024-11-29 | 70,093 | 21.2% | 2,191 | 0 | 99.960% |

### Freshness and runs

- **Freshness:** 126 of 126 series were fresh at 17:40 UTC. The collector was
  off, so they go stale unless it's started.
- **Runs:** 24 succeeded and 1 failed (the planned force-kill test). No retries.
- **Collector test:** in the 29 November test, candles were saved 13.6-19.2
  seconds after each of five closes. This was about 75 minutes of live running,
  so it doesn't show reliability over days or weeks.

## What this report doesn't show

- **Candle accuracy:** the repeat downloads show that the sampled candles match
  what Binance returns now. They don't show that Binance's data is correct.
  Nothing was compared with another exchange.
- **Publication time:** older data has no record of when it first became public.
  The 15-minute OI lag is a safety margin, not a measured delay.
- **Liquidity:** there's no order-book or spread data. Volume is only a rough guide.
- **Disk corruption:** PostgreSQL page checksums are off. Row counts matched
  after Docker moved to D:. Fingerprints also matched for older candles and
  funding, and for the original archive OI.
- **Backup:** it's on the same drive as the database, and a restore hasn't been tested.

## Before Phase 2

1. Fix issue 1, then run the OI checks again.
2. Read OI in one place only. It should enforce the 15-minute lag, use only
   verified archive and API data, and have tests.
3. Decide how to handle survivorship bias.
4. Use actual funding settlements, and base slippage on volume and volatility.
