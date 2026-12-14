# Live observation: details decided while building

## Observation started

**2026-12-03 20:08:21 UTC (2026-12-04 02:08 Dhaka time).** The user approved it on 4
December 2026. The bot started with scanning on for H3, H3-fast and T6, and Opus
reviews on, with at most 10 a day.

- **Config commit:** `e25d253`. Research code fingerprint: `00ef2dcc5b77`. Plan
  SHA-256: `deea8bac9e16…`. Review prompt SHA-256: `99413744c2da…`. Review model:
  `claude-opus-5-5`.
- **First 4h close:** 2026-12-03 20:00 UTC was recorded as missed, because the bot
  started at 20:08 UTC, after the 150-second limit. The first scan is 2026-12-04
  00:00 UTC.
- **First T6 rebalance:** Monday 2026-12-07 00:00 UTC (06:00 Dhaka time).
- **Earliest end:** after 13 weeks (2027-03-04 20:08 UTC), and only once each strategy
  has 50 closed trades. **Hard stop:** 26 weeks (2027-06-03 20:08 UTC). With fewer than
  50 closed trades by then, the result is inconclusive.
- **The claude Pro login expires on 2026-12-31.** Until the user signs in again, every
  review is saved as "no review". This doesn't change any rule.

## Gaps while observing

Recorded as they happen. A gap never changes a rule. Each missed 4h close is in the
bot's own records and in `/stats`.

- **2026-12-03 20:17 UTC to 2026-12-04 09:11 UTC.** The collector and the bot both stopped
  about 10 minutes after observation started. Neither logged an error or a stop. The PC
  didn't restart. Most likely cause: they had been started from inside a Claude Code
  session, and ended when it tidied up. This isn't proven. The first try at restarting
  from the desktop launcher left no trace. They were restarted at 09:11 UTC by opening
  the same launcher through Explorer, so they don't depend on any session. Missed 4h
  closes: 2026-12-04 00:00, 04:00 and 08:00 UTC (20:00 had already been recorded as
  missed). The daily summary for 2026-12-04 wasn't sent. The collector caught up within
  two minutes, with no missing data.
- **2026-12-04 22:15 UTC to 2026-12-06 11:36 UTC.** The PC was powered off from the
  user's Windows account at 22:15 UTC. The bot's last scan was 2026-12-04 20:00 UTC, and
  the collector's last run was 22:02 UTC. Windows started again at 2026-12-05 13:12 UTC,
  then had an unexpected restart at 13:56 UTC. Nothing starts the programs automatically
  after a restart, and the PC was in Modern Standby for most of the time until
  2026-12-06 11:34 UTC. The programs were started again at 11:36 UTC. Missed 4h closes:
  nine, from 2026-12-05 00:00 to 2026-12-06 08:00 UTC. They weren't scanned afterwards,
  and won't be: a missed close stays missed.
- **2026-12-07 09:45 UTC to 2026-12-11 09:07 UTC (added on 2026-12-12, from the
  database).** The bot and the collector were both off, apart from under a minute at
  2026-12-11 03:12 UTC. The cause wasn't recorded at the time. Missed 4h closes: 24, from
  2026-12-07 12:00 to 2026-12-11 08:00 UTC, all recorded as missed. The bot also
  restarted on 2026-12-11 at 10:50 UTC, which missed no close.
- **2026-12-11 11:32 to 14:18 UTC, and 2026-12-12 02:32 to 05:27 UTC (added on
  2026-12-12, from the database).** The collector made no updates in either period, and
  the bot didn't scan the 2026-12-11 12:00 and 2026-12-12 04:00 UTC closes. Neither
  program restarted, so the old PC was most likely asleep. This isn't proven. **These
  two closes have no record at all,** so `/stats` doesn't count them as missed: the bot
  records missed closes only when it starts, or within 15 minutes of the close. They
  weren't scanned, and won't be.
- **2026-12-12 14:03 UTC to 18:11 UTC: the move to a new PC.** The collector and the bot
  were stopped on the old PC at 14:03 UTC, and the database was backed up afterwards, at
  15:53 UTC. They were started on the new PC at 18:11 UTC. Missed 4h close: 2026-12-12
  16:00 UTC. It won't be scanned afterwards. The collector caught up within a minute,
  and by 18:18 UTC all 126 series were fresh. See "Changes while observing".
- **2026-12-13 and 2026-12-14: six outages on the new PC.** The bot was off for these
  times (UTC), and the collector with it:

  | From | To | Cause | Missed 4h close |
  |---|---|---|---|
  | 12-13 02:26 | 12-13 03:25 | Unexpected shutdown | None |
  | 12-13 04:10 | 12-13 04:17 | Normal restart from the Start menu | None |
  | 12-13 06:24 | 12-13 07:45 | Unexpected shutdown | None |
  | 12-13 10:31 | 12-13 11:20 | Unexpected shutdown | None |
  | 12-13 21:53 | 12-14 02:34 | Unexpected shutdown | **12-14 00:00** |
  | 12-14 10:55 | 12-14 11:22 | Unexpected shutdown | None |

  The PC is a desktop with no battery. Windows recorded no crash code or crash dump for
  the five unexpected shutdowns, so power cuts are the most likely cause. This isn't
  proven. Before the fourth one, the internet had already failed at 2026-12-13 20:02 UTC,
  just after the 20:00 scan, so there was no market data or Telegram from then until
  2026-12-14 02:34 UTC. The bot and the collector started again each time.
- **Missed T6 rebalance: Monday 2026-12-14 00:00 UTC.** It fell in the fourth unexpected
  shutdown. The close is recorded as missed, wasn't scanned afterwards, and won't be, so
  T6 chose no new positions that week. Its open position (AKE, from 2026-12-07) continues
  until its stop or the next rebalance, on 2026-12-21 at 00:00 UTC. The daily summary
  for 2026-12-14 was sent late, at 02:35 UTC.

## Changes while observing

None of these changes a strategy rule, the review prompt, the model, a limit or any
strategy code. Each needed the user's approval.

- **2026-12-06, auto-start at sign-in (approved by the user).** A Task Scheduler task,
  "Start Crypto Bot at sign-in", runs the desktop launcher "Start Crypto Bot.cmd" one
  minute after the user signs in to Windows (`scripts/register_autostart.ps1`). The
  Start script skips a program that's already running, and now also saves its output
  in `logs/start_all.log`. Tested at 11:43 and 11:47 UTC with both programs running:
  the same processes before and after, and no second copy. The running bot and
  collector weren't restarted.
- **2026-12-06, no standby from the buttons while plugged in (approved by the user).**
  In Windows' Balanced plan, on AC power, the power button, lid and sleep button now do
  nothing. Battery settings are unchanged, so on battery the power button still
  starts standby, which pauses the bot. Holding the power button down still forces
  the PC off. The standby events since 2026-12-05 were all started by the power
  button (event 506, reason 1), with the lid open and the PC on battery.
- **2026-12-12, moved to a new PC (approved by the user).** The same Claude account
  (Pro login, no API key), the same rules, review model (`claude-opus-5-5`), review
  prompt, limits and code: no file in `src` or `config` has changed since
  the config commit `e25d253`. The observation continues, with the same start, earliest
  end and hard stop. The code came from a git bundle, and the database from
  `crypto_signals_2026-12-12_155331Z.dump` (checksum matched, TimescaleDB 2.28.3,
  migration 0009). The full test suite passed on the new PC (1,858 tests). Before the
  start, the old PC's programs were stopped and its sign-in tasks turned off. Both
  programs were started from the desktop launcher through Explorer. The auto-start
  task and the AC power button settings were set up again on the new PC. The Claude
  login there expires on 2027-01-11, which replaces the 2026-12-31 date above.
- **Planned, not built: a Telegram alert after missed closes.** It waits until after
  T6's first rebalance (2026-12-07 00:00 UTC) and the user's approval. When the bot
  starts and records missed 4h closes, it sends one plain message (no label, as it isn't
  a signal) listing them in UTC and Dhaka time, saying they won't be scanned, and
  giving the uptime share. A close missed or failed while the bot is running gets the
  same alert. Each message has a fixed key made from the closes, so a restart never
  repeats it. It goes through the message log like every other message. No database
  change is needed. The restart would happen through the Stop and Start scripts,
  between 4h closes, and be recorded here.

These details were decided while building the code, **before observation started**.
They don't change any rule in [live-observation-plan.md](live-observation-plan.md),
which was committed by itself first (`d22b7bf`). They're fixed from now on, like the
rules themselves.

## All strategies

- **4h closes only:** the bot scans at 00, 04, 08, 12, 16 and 20 UTC. T6's Monday 00:00
  rebalance is one of these. It waits up to 2 minutes for the collector's candles, and
  doesn't start a scan more than 150 seconds after the close.
- **Missed closes are recorded:** each 4h close is saved once as done, failed, paused or
  missed. When the bot starts, every close since the last record counts as missed, but
  only after the first recorded scan. `/stats` shows these counts and how much of the
  time the bot was running.
- **The old strategies (A, B and C)** are no longer scanned live.

## H3 and H3-fast

- **Code:** both use round 2's `find_signals` and `find_trends` from `2f58b7c`,
  unchanged. The research fingerprint is still `00ef2dcc5b77`.
- **H3-fast's channel:** a 30-bar channel is added to the bot's own copy of the 4h
  table, using round 2's `channel` function. The research code isn't changed.
- **Funding:** as in the existing scanner, a coin with stale funding has no signal, even
  though H3 doesn't use funding. It's needed to estimate costs.

## T6

- **ATR history:** T6 loads only the last **60 days** of 15m candles for each coin. ATR
  depends slightly on where its history starts, so this is fixed.
- **Stale data:** a coin with stale candles or funding, or no trading in its last 6h
  bar, can't be picked.
- **No regime is shown** in its messages, because T6 doesn't use one.
- **A coin picked in the other direction** first closes its old position. It can be
  picked again at the next rebalance.
- **If the watchlist is stale at a rebalance,** there's no rebalance. Positions continue
  until their stops, or until the next rebalance.

## Claude review

- **Login check first:** before any review, the bot runs `claude auth status --json`. If
  claude isn't signed in, or isn't using a subscription login, every signal gets "no
  review", and no prompt is sent.
- **Output:** claude runs with `--output-format stream-json --verbose`. The answer is
  only used if the run says it didn't use an API key (`apiKeySource` is `none`) and
  ended in success.
- **Model: Opus (`claude-opus-5-5`), fixed for the whole observation.** The user
  decided this on 4 December 2026. The command passes `--model claude-opus-5-5`, and
  an answer from any other model is saved as "no review". The config only allows
  this model. Changing it would end the observation, and a new one would start.
- **What claude sees:** only the coin, direction, strategy, timeframe, signal time, price
  and stop, as JSON after the fixed prompt.
- **The daily limit** counts every time claude is run since 00:00 UTC, including
  failures.
- **Where it appears:** the review has its own line in the signal message, always as
  one line. For T6, each new position's review is listed under it in the rebalance
  message.
- **Saved records:** each review is saved with its signal, in one transaction, before the
  message is sent. The bot's database login can only add reviews, never change them.
- **No path with a username:** the config uses `~/.local/bin/claude.exe`.
  `live-observation-plan.md` still shows the full Windows path. Remove it before the
  repository is made public, in a change that doesn't touch any rule.

## /stats

- **Drawdown for H3 and H3-fast:** the largest fall in the running total of R, with
  trades in the order they closed.
- **T6's portfolio record:** trades in the order they closed. Each risks 0.5% of the
  record's equity, capped at its weight × its stop distance. This is approximate,
  because positions that overlap are counted one after another.
- **The four groups:** a signal without a review, or with a failed one, is in "no
  review".
