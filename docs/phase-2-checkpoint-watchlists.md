# Phase 2 checkpoint: past watchlists

**Status: waiting for your decisions. No 15m or funding archive files have been
downloaded for step 8.**

- **Created:** 2026-11-29 21:34 UTC, with code from commit
  `616e58c943e6`
- **Source:** daily candles from `data.binance.vision` (Binance USDT perpetuals),
  covering 2022-09-01 to 2026-10-31. The last file was downloaded at
  2026-11-29 21:26 UTC.
- **Contract types:** from our `instruments` table. They only decide whether a
  contract is crypto. Today's active status isn't used.
- **Not used:** strategy returns, and the always-included coins (TAO, SOL, LINK and
  SUI). The lists use volume only. The October and November 2026 lists need volume
  from the holdout period. The September list uses only earlier volume.

## Results

| | Result |
|---|---|
| Archive symbols (USDT, including old `SETTLED` contracts) | 940, of which 928 have data in this period |
| Daily files | 20,103 (34.2 MB). All checksums match, with no errors or retries |
| Daily candles | 600,278, of which 59,956 have no volume |
| Monthly lists | 45, from 2023-03 to 2026-11, with 20 coins each |
| Coins on at least one list | **112**, and **92 aren't on today's watchlist** |
| Listed coins that are no longer active | 10: BLZ, FTM, LINA, MKR, PERP, REEF, STMX, STORJ, TON and UXLINK |
| Lists that aren't final | **17 of 45**, because of 5 unclear contracts |
| Database size | 1,276 MB in total. The daily candles use 113 MB |

Today's watchlist would have left out most of the coins that were among the most
traded in past months. That's the bias these lists fix. EOS, MATIC, RNDR, SXP and
TOMO aren't in our contract records at all, so you need to decide on them (see
decision 1).

## Decisions for you

### 1. Are these five contracts crypto?

They aren't in our records, so the code won't guess. Every month listed here isn't
final until you decide. **Best rank** assumes none of the other unclear contracts
are crypto.

| Contract | Likely coin | Traded in this data | Months | Which months | Best rank |
|---|---|---|---|---|---|
| `EOSUSDT` | EOS, later renamed Vaulta (A) | 2022-09-01 to 2025-05-21 | 4 | 2023-04, 2023-07, 2023-08, 2025-05 | 16-20 |
| `MATICUSDT` | Polygon, later renamed POL | 2022-09-01 to 2024-09-04 | 15 | 2023-03, 2023-04, 2023-05, 2023-06, 2023-07, 2023-08, 2023-09, 2023-10, 2023-11, 2023-12, 2024-01, 2024-02, 2024-03, 2024-04, 2024-05 | 5-20 |
| `RNDRUSDT` | Render, later renamed RENDER | 2023-02-03 to 2024-07-16 | 3 | 2023-06, 2023-07, 2024-06 | 7-20 |
| `SXPUSDT` | Swipe, now Solar | 2022-09-01 to 2025-12-05 | 1 | 2023-05 | 12 |
| `TOMOUSDT` | TomoChain, later renamed Viction (VIC) | 2022-09-01 to 2023-11-14 | 4 | 2023-06, 2023-07, 2023-08, 2023-09 | 7-18 |

**Recommendation: count all five as crypto.** I know them as established crypto
coins, but the names above come from general knowledge and **weren't checked
against a Binance record**. Renamed coins have separate new contracts, so their
histories would stay separate.

If you agree, the 17 lists that aren't final would change, and no lists
would have unclear contracts. Coins on at least one list would go from 112 to
**117**. No coin would drop off every list.

### 2. Can I download the 15m and funding data?

These sizes are for all 117 possible symbols (the 112 listed coins and the five
unclear contracts), so they're a maximum. Each symbol covers its listed months, plus
4 months of warm-up before the first one and 1 month after the last one. BTC covers
every month, because every regime needs it.

| Period | 15m files | 15m size | Funding files | Funding size | 15m rows | Database space |
|---|---|---|---|---|---|---|
| **Before the holdout** | 1,852 | 234 MB | 1,852 | 1.86 MB | up to 5,413,152 | about 1.8 GB |
| Holdout period | 701 | 10 MB | 57 | 0.06 MB | up to 228,480 | about 0.1 GB |

- **Total:** up to 5,641,632 rows, or about 1.9 GB. This
  uses the plan's average of about 330 bytes per row. It's less than the plan's 7-8 GB
  estimate, because each coin only needs the months around its lists. D: had 196 GB
  free when the plan was written. Download sizes don't include the checksum files.
- **November 2026:** there's no monthly file yet. The holdout row includes 644 daily
  files: 23 symbols for 28 days each. None are missing.
- **Missing 15m files:** only EOS for June 2025, after it stopped trading on 21 May.
- **Missing funding files:** only TON for July 2026 among the months with monthly 15m
  files. It stopped trading on 23 June. Only the listings were checked, not whether
  every settlement is inside the files.

**Recommendation: download only the data from before the holdout for now.** The
holdout data would stay out of the database until you approve opening it, which
protects it better than code checks alone. The development work doesn't need it.

### Later, only if you approve the holdout

**November 2026 funding isn't in the archive:** there's no daily funding folder, and
its monthly file isn't available yet. Before the holdout, choose whether to wait for
the monthly file or use the API. This doesn't affect development.

## Checks

| Check | Result |
|---|---|
| Lists rebuilt with separate code (pandas) | **45 of 45 match**, including the order |
| Lists rebuilt without any data from the start of each month | **45 of 45 match**, so later data isn't used |
| Every list has 20 different coins | Yes |
| Daily volume compared with our 15m data before the holdout | 12,426 coin-days for 21 coins. None missing, and **17 differ** (see below) |
| Missing days between a symbol's first and last candles | 3 symbols, none listed or unclear |
| The 12 symbols without data | Their files all end before September 2022 |
| `SETTLED` contracts | All 17 are kept separate. None are listed or unclear |

Both list checks use the same contract types and daily data as the project. They
can't find mistakes in either one. The volume comparison covers only 21 coins.

### Volume differences on 14 January 2025

All 17 differences are on this one day, and they affect every coin we could compare.
The archive's daily volume is 0.57% to 1.89% lower than the sum of our 15m candles.
**The cause is unknown.**

- Using our 15m volume for these 17 coins doesn't change any list, or its order.
- Raising or lowering that day's volume by 2% doesn't change which coins are on any
  list. I tested this for all coins, and again for just these 17. It can't rule out
  larger errors in coins we couldn't compare.
- **Next:** after the 15m download, compare that day's archive candles with our API
  candles before using them.

### PUMP: one symbol, two trading periods

`PUMPUSDT` traded from 12 April to 13 June 2025, had no volume for 26 days, then
started trading again on 10 July. That's the listing date in our records, so these
may be **different contracts**.

The break restarted its listing age, so its first list is November 2025. That list
uses only volume from after the restart. **The 15m import must leave out everything
from before 10 July 2025 for this symbol**, and later coins need the same check. It's
the only listed or unclear symbol flagged for possible reuse. A symbol reused without
a break of more than 7 days, or without a later listing date in our records, could
still be missed.

### Coins that stop trading during a month

A coin stays on that month's list, because its later delisting wasn't known when the
list was made. For example, TON is on the June 2026 list but stopped trading on 23
June. The backtester must use actual trading, not whether a file or candle exists.
FTT's October 2026 file still has daily candles, with a flat price and no volume.

## All lists

Coins are in order of volume. **\*** means the list isn't final. Names are shown
without `USDT`.

| Month | Coins | Unclear |
|---|---|---|
| 2023-03 * | BTC, ETH, APT, SOL, DOGE, OP, DYDX, FTM, BNB, XRP, LTC, 1000SHIB, ADA, ETC, FIL, LINK, AVAX, LDO, SAND, GALA | MATIC |
| 2023-04 * | BTC, ETH, XRP, MASK, APT, SOL, OP, LTC, BNB, FIL, DOGE, FTM, DYDX, ADA, LDO, GALA, LINK, AVAX, ETC, 1000SHIB | MATIC, EOS |
| 2023-05 * | BTC, ETH, DOGE, XRP, SOL, LTC, INJ, BNB, APT, ADA, MASK, OP, FTM, FIL, ETC, LINK, DYDX, AVAX, 1000SHIB, LDO | MATIC, SXP |
| 2023-06 * | BTC, ETH, XRP, LTC, SOL, CFX, ARPA, BNB, DOGE, INJ, OP, MASK, ADA, LDO, APT, FTM, KAVA, LINA, GALA, AVAX | RNDR, TOMO, MATIC |
| 2023-07 * | BTC, ETH, XRP, BNB, SOL, LTC, LINA, ARB, ADA, OP, DOGE, CFX, APT, INJ, MTL, APE, LINK, STX, FTM, MASK | MATIC, TOMO, EOS, RNDR |
| 2023-08 * | BTC, ETH, XRP, SOL, BCH, DOGE, LTC, COMP, BNB, MKR, XLM, LINK, OP, ARB, ADA, SUI, APE, FIL, AVAX, INJ | MATIC, EOS, TOMO |
| 2023-09 * | BTC, ETH, XRP, SOL, 1000SHIB, DOGE, BLZ, BCH, LTC, OP, 1000PEPE, LPT, BNB, RUNE, LINK, SUI, MKR, APE, CRV, ADA | TOMO, MATIC |
| 2023-10 * | BTC, ETH, TRB, SOL, XRP, BCH, STORJ, BLZ, DOGE, LTC, LINK, BNB, 1000PEPE, OP, ARB, APE, PERP, STMX, CRV, SUI | MATIC |
| 2023-11 * | BTC, ETH, SOL, XRP, TRB, LINK, BCH, WLD, DOGE, AVAX, BNB, RUNE, LTC, LQTY, GALA, OP, 1000PEPE, ARB, SUI, ADA | MATIC |
| 2023-12 * | BTC, ETH, SOL, XRP, LINK, DOGE, AVAX, TRB, BNB, ARB, ADA, GALA, BLUR, DYDX, WLD, 1000PEPE, LTC, RUNE, DOT, SUI | MATIC |
| 2024-01 * | BTC, ETH, SOL, AVAX, XRP, ADA, DOGE, LINK, OP, BNB, TRB, ARB, INJ, DOT, FIL, NEAR, SEI, DYDX, ATOM, LTC | MATIC |
| 2024-02 * | BTC, ETH, SOL, SUI, ARB, AVAX, XRP, SEI, BNB, TIA, DOGE, LINK, OP, TRB, INJ, ETC, FIL, ADA, ENS, LTC | MATIC |
| 2024-03 * | BTC, ETH, SOL, LINK, XRP, ORDI, SUI, AVAX, BNB, ARB, ADA, DOGE, OP, FIL, SEI, INJ, ETC, TIA, STX, WLD | MATIC |
| 2024-04 * | BTC, ETH, SOL, DOGE, 1000PEPE, 1000SHIB, XRP, BNB, WLD, AVAX, 1000FLOKI, FIL, NEAR, ORDI, ARB, BCH, ADA, FTM, LTC, LINK | MATIC |
| 2024-05 * | BTC, ETH, SOL, DOGE, WIF, 1000PEPE, BNB, XRP, ORDI, BCH, NEAR, 1000SHIB, WLD, AVAX, LTC, FIL, ADA, FTM, ETC, ARB | MATIC |
| 2024-06 * | BTC, ETH, SOL, 1000PEPE, DOGE, WIF, TRB, PEOPLE, WLD, BNB, 1000SHIB, ORDI, XRP, NEAR, 1000BONK, AVAX, LINK, 1000FLOKI, ARB, BCH | RNDR |
| 2024-07 | BTC, ETH, SOL, 1000PEPE, PEOPLE, WIF, ORDI, BNB, DOGE, XRP, WLD, AVAX, 1000SHIB, JASMY, 1000FLOKI, BOME, 1000BONK, ONDO, INJ, FET | - |
| 2024-08 | BTC, ETH, SOL, 1000PEPE, XRP, WIF, WLD, 1000SATS, DOGE, ORDI, BNB, PEOPLE, 1000BONK, AVAX, 1000SHIB, ETHFI, ADA, FIL, 1000FLOKI, BOME | - |
| 2024-09 | BTC, ETH, SOL, 1000PEPE, WIF, XRP, 1000SATS, BNB, DOGE, NOT, ORDI, SUI, WLD, AVAX, TON, TIA, AAVE, CRV, BOME, FTM | - |
| 2024-10 | BTC, ETH, SOL, SUI, 1000PEPE, WIF, REEF, XRP, BNB, DOGE, 1000SATS, ORDI, FTM, FET, WLD, AAVE, AVAX, TIA, PEOPLE, TON | - |
| 2024-11 | BTC, ETH, SOL, 1000PEPE, SUI, DOGE, WIF, WLD, BNB, TIA, APT, XRP, 1000SHIB, BOME, ENA, TURBO, ORDI, SAGA, FTM, MEW | - |
| 2024-12 | BTC, ETH, DOGE, SOL, XRP, 1000PEPE, SUI, ADA, WIF, BNB, 1000SHIB, 1000BONK, XLM, WLD, AVAX, TIA, ENA, ORDI, NEAR, APT | - |
| 2025-01 | BTC, ETH, XRP, SOL, DOGE, 1000PEPE, SUI, BNB, LINK, ADA, WIF, HBAR, ENA, AVAX, NEIRO, WLD, AAVE, LTC, UXLINK, 1000SHIB | - |
| 2025-02 | BTC, ETH, SOL, XRP, DOGE, 1000PEPE, SUI, ADA, ENA, WIF, BNB, LINK, WLD, LTC, XLM, AVAX, HBAR, NEIRO, AAVE, ONDO | - |
| 2025-03 | BTC, ETH, SOL, XRP, DOGE, 1000PEPE, SUI, LTC, BNB, ADA, WIF, ENA, LINK, PNUT, ONDO, WLD, NEIRO, AVAX, AAVE, TAO | - |
| 2025-04 | BTC, ETH, SOL, XRP, DOGE, 1000PEPE, ADA, SUI, BNB, FARTCOIN, PNUT, AUCTION, AVAX, ENA, LINK, LTC, WIF, AAVE, WLD, BCH | - |
| 2025-05 * | BTC, ETH, SOL, XRP, DOGE, SUI, FARTCOIN, 1000PEPE, ADA, TRUMP, BNB, LINK, AVAX, ENA, WIF, LTC, CRV, ONDO, AAVE, TAO | EOS |
| 2025-06 | ETH, BTC, SOL, 1000PEPE, DOGE, XRP, SUI, TRUMP, MOODENG, WIF, ADA, FARTCOIN, ENA, BNB, VIRTUAL, LINK, AAVE, LTC, AVAX, NEIRO | - |
| 2025-07 | BTC, ETH, SOL, XRP, 1000PEPE, DOGE, SUI, FARTCOIN, WIF, ADA, AAVE, UNI, ENA, BNB, TRUMP, AVAX, BCH, LINK, VIRTUAL, MOODENG | - |
| 2025-08 | ETH, BTC, SOL, XRP, DOGE, 1000PEPE, SUI, PENGU, 1000BONK, ADA, FARTCOIN, ENA, WIF, BNB, UNI, LINK, AVAX, AAVE, TRUMP, LTC | - |
| 2025-09 | ETH, BTC, SOL, XRP, DOGE, LINK, ENA, SUI, 1000PEPE, ADA, BNB, FARTCOIN, AVAX, LTC, PENGU, HYPE, BIO, WIF, ARB, AAVE | - |
| 2025-10 | ETH, BTC, SOL, DOGE, XRP, BNB, AVAX, ENA, SUI, 1000PEPE, LINK, ADA, HYPE, WLD, MYX, FARTCOIN, LTC, PENGU, WIF, AAVE | - |
| 2025-11 | ETH, BTC, SOL, DOGE, BNB, XRP, ZEC, SUI, HYPE, 1000PEPE, ENA, LINK, AVAX, ADA, PUMP, LTC, TAO, FARTCOIN, WLD, PENGU | - |
| 2025-12 | ETH, BTC, SOL, ZEC, XRP, DOGE, BNB, SUI, HYPE, 1000PEPE, AVAX, LTC, LINK, ADA, FIL, PUMP, ENA, ICP, TAO, DASH | - |
| 2026-01 | BTC, ETH, SOL, ZEC, XRP, DOGE, PIPPIN, BNB, SUI, HYPE, 1000PEPE, ADA, AVAX, ASTER, BCH, LINK, ENA, FARTCOIN, AAVE, LTC | - |
| 2026-02 | BTC, ETH, SOL, XRP, RIVER, DOGE, ZEC, BNB, 1000PEPE, SUI, ADA, HYPE, AXS, PUMP, BCH, LINK, AVAX, PIPPIN, ENA, ASTER | - |
| 2026-03 | BTC, ETH, SOL, XRP, DOGE, BNB, ZEC, PIPPIN, HYPE, 1000PEPE, RIVER, SUI, ADA, BCH, AVAX, LINK, ASTER, FIL, WLFI, ENSO | - |
| 2026-04 | BTC, ETH, SOL, XRP, DOGE, RIVER, HYPE, BNB, ZEC, TAO, SIREN, 1000PEPE, ADA, SUI, PIPPIN, AVAX, LINK, BCH, FIL, DOT | - |
| 2026-05 | BTC, ETH, SOL, XRP, DOGE, ZEC, RAVE, HYPE, 1000PEPE, BNB, TAO, ADA, 币安人生, SUI, SIREN, AVAX, RIVER, LINK, ENA, NEAR | - |
| 2026-06 | BTC, ETH, SOL, ZEC, HYPE, XRP, DOGE, LAB, BNB, SUI, 1000PEPE, TON, NEAR, ADA, TAO, ONDO, LINK, AVAX, FIL, SKYAI | - |
| 2026-07 | BTC, ETH, SOL, HYPE, ZEC, XRP, WLD, DOGE, BNB, LAB, NEAR, ADA, 1000PEPE, SUI, BEAT, H, ENA, TAO, XLM, VELVET | - |
| 2026-08 | BTC, ETH, SOL, ZEC, XRP, HYPE, BANK, DOGE, BNB, LAB, AKE, ADA, 1000PEPE, WLD, NEAR, SUI, DEXE, AAVE, LINK, UNI | - |
| 2026-09 | BTC, ETH, SOL, XRP, HYPE, ZEC, BNB, DOGE, ADA, CYS, PUMP, TUT, LINK, ENA, 1000PEPE, BEAT, SUI, WLD, UNI, NEAR | - |
| 2026-10 | BTC, ETH, ZEC, SOL, XRP, HYPE, DOGE, NEAR, UNI, BNB, SUI, ENA, 1000PEPE, ADA, ARB, TAO, WLD, LINK, PUMP, FIL | - |
| 2026-11 | BTC, ETH, ZEC, SOL, NEAR, XRP, HYPE, DOGE, BNB, ENA, WLD, 1000PEPE, SUI, PUMP, UNI, BTW, ADA, FIL, AVAX, Q | - |
