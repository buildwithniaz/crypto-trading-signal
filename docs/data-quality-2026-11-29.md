# Data-quality report: 29 November 2026

- **Data as of:** 2026-11-29 17:40 UTC. Newest closed candle: 17:30 UTC.
- **Updated:** 2026-11-29 18:39 UTC, after issue 1 was fixed and all verified OI was
  rechecked. Only the OI results changed.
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
| Older OI (verified archive) | **Yes, with the 15-minute lag** | 15 Oct 2026 is permanently excluded, and values are now checked. See issue 1 for the limits. |

The candles are accurate, but the **choice of coins is biased** for backtests. See issue 2.

## Issues

### 1. Bad OI values on 15 October 2026 (fixed)

**The problem.** The archive has wrong OI amounts from about 10:55 to 12:30 UTC,
then zero or missing readings until about 15:00. WLD was as much as 82% too low
and PUMP as much as 61% too high. Of the 16 coins first marked clear that day, 12
changed by more than 10%: DOGE, ETH, EVAA, LINK, NEAR, PUMP, SUI, TAO, UNI, WLD,
XRP and ZEC.

**Why it was missed.** The time check finds *when* a reading was taken by
comparing value / amount with the price. If both are wrong by the same factor,
the price still looks right. It also uses median errors, which can hide single
bad readings.

**The fix:**
- **Permanent exclusion:** the day is excluded for all 21 coins, in
  `config/settings.toml` and the `oi_excluded_days` table. A recheck can't bring
  it back, even if it's removed from the settings.
- **Value check:** every reading's price must fit the 5m mark-price range in the
  5 minutes before and after it, with 1% allowed. If one doesn't, that coin's
  whole day is unclear. Using the range keeps real crashes in the data.
- **Cross-coin check:** a day is excluded for every coin if OI on at least five
  coins jumps more than 10%, starting within 30 minutes of each other, then
  returns to within 5% of its earlier level within 6 hours.

**Tested without the exclusion:** both checks caught 15 October. All 21 coins
failed the daily checks: 16 failed the new value check, and five failed the
existing ones. The cross-coin check found 12 coins.

**How the five-coin limit was chosen:** the first limit, three, would also have
removed 10-11 October 2025, a real crash in which three coins reversed together.
All 21 coins pass the value check on both days. The limit was raised to five
**after seeing this result**, so this history can't independently confirm it.

**Full recheck of 14,295 coin-days:**
- 1,114 readings were removed: 725 at 30m and 357 at 1h on 15 October, plus 32
  at 00:00 on 16 October that came from the bad day's 23:55 rows.
- The new checks excluded **no other days**. 10-11 October 2025 is still clear for all 21 coins.
- The original archive is unchanged. Its fingerprint still matches.
- All 39,826 readings shared with the API still match.
- Four 30m readings differ from the 15m candle open by more than 2%: AKE (3) and
  EVAA (1). The largest difference is 3.4%. All four pass the mark-price check.
  They're from smaller coins, where the last-trade and mark prices can differ.

**Limits:**
- "Verified" means the time and price are checked. **Amounts still aren't compared
  with a second source.**
- If amount and value are wrong by the same factor, the checks can miss errors
  that affect four or fewer coins, stay under 10%, don't reverse within 6 hours,
  or start after a gap of more than an hour.
- The new checks cover only the archive. API readings aren't checked as they
  arrive. The cross-coin check needs later readings to see a jump reverse, so
  **it can't protect live signals**. Phase 2 needs its own check that uses only
  past data.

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
- **Unclear OI days:** 27 of 14,295 coin-days are excluded. 21 are 15 October
  2026. Four are newer coins' first days, which have too few readings. The other
  two are SUI on 2025-05-12 and 1000PEPE on 2026-11-03.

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
| Verified archive | 684,187 | 342,054 | Yes, with the 15-minute lag |
| API | 28,371 | 14,175 | Yes |

- **API gaps:** none, from 1 November 2026 to the newest reading.
- **Verified archive vs API:** 39,826 readings shared (26,558 at 30m and 13,268
  at 1h), 0 mismatches. They cover 1-27 November 2026, so this doesn't check
  values from other dates.
- **Days by time shift:** 3,023 with none, 11,245 with 5 minutes, 27 unclear.
- **Verified readings on unclear days:** 0. **Readings of zero or less:** 0.
- **Point-in-time rule:** at signal time t, use only readings at or before
  t - 15 minutes. **This isn't in the code yet.** It belongs where Phase 2 reads OI.

### Each coin

"Verified OI" is the share of expected 30m readings that were saved, up to the
last archive day checked (27 November 2026), after the fix. It doesn't measure
whether the amounts are correct.

| Coin | Candles from | 15m candles | Largest 15m move | Funding | Unclear OI days | Verified OI |
|---|---|---|---|---|---|---|
| 1000PEPE | 2024-11-29 | 70,093 | 31.5% | 2,191 | 2 | 99.700% |
| AAVE | 2024-11-29 | 70,093 | 24.4% | 2,191 | 1 | 99.826% |
| ADA | 2024-11-29 | 70,093 | 29.6% | 2,191 | 1 | 99.828% |
| AKE | 2025-09-26 | 41,204 | 58.8% | 2,601 | 2 | 99.644% |
| BNB | 2024-11-29 | 70,093 | 11.7% | 2,191 | 1 | 99.840% |
| BTC | 2024-11-29 | 70,093 | 4.6% | 2,191 | 1 | 99.840% |
| DOGE | 2024-11-29 | 70,093 | 15.7% | 2,191 | 1 | 99.831% |
| ENA | 2024-11-29 | 70,093 | 9.5% | 4,380 | 1 | 99.831% |
| ETH | 2024-11-29 | 70,093 | 9.7% | 2,191 | 1 | 99.840% |
| EVAA | 2025-10-03 | 40,540 | 64.2% | 2,533 | 2 | 99.619% |
| HYPE | 2025-05-30 | 52,636 | 12.6% | 3,289 | 2 | 99.695% |
| LINK | 2024-11-29 | 70,093 | 27.5% | 2,191 | 1 | 99.828% |
| NEAR | 2024-11-29 | 70,093 | 13.4% | 2,191 | 1 | 99.828% |
| PUMP | 2025-07-10 | 48,712 | 27.7% | 3,044 | 2 | 99.646% |
| SOL | 2024-11-29 | 70,093 | 11.6% | 2,191 | 1 | 99.840% |
| SUI | 2024-11-29 | 70,093 | 26.9% | 2,191 | 2 | 99.703% |
| TAO | 2024-11-29 | 70,093 | 18.3% | 4,380 | 1 | 99.831% |
| UNI | 2024-11-29 | 70,093 | 34.1% | 2,191 | 1 | 99.831% |
| WLD | 2024-11-29 | 70,093 | 43.4% | 2,191 | 1 | 99.840% |
| XRP | 2024-11-29 | 70,093 | 17.7% | 2,191 | 1 | 99.840% |
| ZEC | 2024-11-29 | 70,093 | 21.2% | 2,191 | 1 | 99.828% |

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
  **Update, 30 November 2026:** a new backup passed a full test restore, but it's still
  on the same drive. See [phase-2-progress.md](phase-2-progress.md).

## Before Phase 2

1. Read OI in one place only. It should enforce the 15-minute lag, use only
   verified archive and API data, and have tests.
2. Add a live OI check that uses only past data (see the limits in issue 1).
3. Decide how to handle survivorship bias.
4. Use actual funding settlements, and base slippage on volume and volatility.
