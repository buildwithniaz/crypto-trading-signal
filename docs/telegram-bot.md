# Telegram bot

**Status (3 December 2026): live observation is built, but hasn't started.** The bot
has never been run, and scanning and Claude's review are off.

- **Migration 0009 was applied at 23:00 Dhaka time.** First, a verified backup was
  made: `D:\crypto-backups\crypto_signals_2026-12-03_165800Z.dump` (204,111,743 bytes,
  SHA-256 `b93ff5fc…9051e9`). A full restore matched all 23 tables' row counts. The
  copy in `G:\My Drive\Crypto Trading Bot Backups` has the same hash. Then
  `create_bot_user.py` ran again and kept the same password. Afterwards, only the
  version changed. The 8 bot tables are empty, the bot's login can only add reviews and
  scan records, and the MCP and research logins can't use the `bot` schema. The rules are in [live-observation-plan.md](live-observation-plan.md) and
[live-observation-details.md](live-observation-details.md).

- **Strategies:** H3, H3-fast and T6 send only "🔭 LIVE SIGNAL — OBSERVE ONLY" signals.
  A, B and C are no longer scanned live.
- **Round 2** was merged at `2f58b7c`. The research code is identical, and its
  fingerprint (`00ef2dcc5b77`) matches the H1/H3 report.
- **Tests (3 December):** all 1,845 passed (the 3 live exchange tests weren't run).
- **Before observation starts, ask the user about each of these:**
  1. ~~A verified backup, then migration 0009~~ Done on 3 December.
  2. ~~Sign-in and one real test review~~ Done on 3 December, 23:34 Dhaka time.
     `claude auth status` showed `authMethod: claude.ai` and `subscriptionType: pro`. A
     made-up H3 BTC long at $100,000 was reviewed in 20 seconds: VETO, 90/100, with 7
     sources. The run used no API key (`apiKeySource: none`), only web search and fetch,
     no MCP servers and `dontAsk`. The prompt hash matched. The veto was partly because
     the made-up price was far from the real one (about $52,000). Nothing was saved or
     sent. Reviews are still off in the config.
  3. (was 2) The user signs in with `claude auth login` (Pro), then one real test review.
  3. Updating the collector, a real scan's time and memory, and starting observation.

**Earlier status (2 December 2026):** steps 1-8 are done.

- **Step 7 (1 December):** all 1,544 tests passed, including 66 for the bot's tables,
  login and lock on a temporary database. The 3 live exchange tests weren't run. The
  research code's fingerprint still matches `main`.
- **Step 8 (2 December, 19:24-19:31 Bangladesh time):** the PC had shut down
  unexpectedly the day before, but the database had already been shut down cleanly, at
  17:57 on 1 December. It started with no errors or recovery, at version 0007, and with
  no `bot` schema or user. Then:
  - **Backup:** `D:\crypto-backups\crypto_signals_2026-12-02_132431Z.dump`
    (204,058,129 bytes, SHA-256 `ed2d3915…5495a`). `scripts/backup_database.ps1` restored
    it into a temporary container with no network. **All 18 tables' row counts matched**
    the live database, which didn't change during the backup. A copy and its `.sha256`
    are in `G:\My Drive\Crypto Trading Bot Backups`, with the same hash. The hash was
    checked on the PC's copy, before Google Drive finished uploading it.
  - **Migration 0008** was applied, and `scripts/create_bot_user.py` created
    `signalbot_bot`. Its password is only in this worktree's `.env`. The database now
    has the `bot` schema with 5 empty tables, and that user. Its version, size, users
    and schemas were checked afterwards: nothing else changed. The row counts weren't
    compared again, because the backup script doesn't save them.
  - **Permissions:** the bot's login can't read open interest values, delete messages
    or change candles. The MCP and research logins can't use the `bot` schema.
- **Until this branch is merged,** don't run Alembic against this database from the
  research folder, because that folder doesn't have migration 0008.
- **To undo before the bot is used:** `uv run alembic downgrade 0007` in this worktree,
  then remove `signalbot_bot` with `DROP OWNED BY` and `DROP ROLE`. Ask the user first.
  Once the bot has been used, this would delete its message log, so make a new backup
  first.

The bot sends test signals and a daily market summary to one person. It never places
orders. **No strategy has passed testing, so every signal is a test.**

## The test label

Every message about a signal starts with:

> 🧪 TEST — NOT VALIDATED, DO NOT TRADE

A setup only loses it if **both** of these are true:

1. `approved` in `config/settings.toml` lists that exact strategy and variant.
2. Its record in `config/promotions/` passes every check in `bot/promotion.py`:
   - Every development check passed.
   - **Either** the holdout passed, **or** paper trading passed. Paper trading only
     counts if the holdout can't confirm the setup, because there are too few trades or
     it's a portfolio. A failed holdout rules it out. The user must approve the paper
     trading rules **before** it starts, and they must cover sample size, results and
     drawdown.
   - The user approved the result.
   - The setup, research code, settings and every report still match.

**Development alone is never enough.** Any error keeps the label. The sender checks it
again before every message. A signal sent as a test keeps its label even if its setup is
approved later.

Round 2 must add its own rule sets. Until then, a record that uses them can't pass.

## Signals

- **Variants:** each strategy uses its first variant in the existing fixed order, not
  chosen by results.
- **Entry:** the open of the first full minute after delivery, within 15 minutes of the
  signal. The stop and cost rules are checked again, then the target is fixed. Backtests
  enter at the signal time, so **live results won't match them exactly.**
- **Limits:** the same as the backtest: one signal per coin, 5 in total and 3 in the same
  direction. Any signal left out is saved with the reason.
- **Prices:** closed 1m candles for the exact contract, with none missing. Recent ones
  must agree with a separate quote. Older ones must exactly match the collector's 15m
  candles. **If a check fails, there's no update.** These candles are never stored.
- **Exits:** if a candle reaches both the stop and target, it counts as a stop. If price
  opens past the stop, the worse price is used. The time limit uses the next open.
- **Costs:** results include estimated fees and slippage, plus actual funding rates.
  Slippage is estimated when the signal is made. The backtest also uses conditions at
  each fill, so its slippage can be higher.

**Never use live results to choose or change a strategy.** Once they've been seen, those
dates are no longer unseen data for later research. The scanner still never calculates
returns. No strategy backtests have been run on the holdout. Some data from those dates
was used for data-quality checks and early watchlist work. Live scans also use holdout
candles to warm up indicators, and the daily summary's funding comparison can include
holdout dates.

## Messages are never sent twice

Each attempt is saved before Telegram is contacted. Telegram can't recognise duplicates,
so the bot only retries when the message definitely wasn't delivered: it couldn't
connect, or Telegram gave a rate limit with a wait time.

After anything else, such as a timeout or crash, the message is marked **unconfirmed**
and never resent, so it could be missed. `/status` shows how many there are. An
unconfirmed signal is cancelled.

The bot's login can't delete anything, or change a saved message's text or any event.

## Adding other kinds of signal

The log, label, sender and tables don't depend on one coin, a target or a timeframe:

- **4h single-coin signals (H1):** use `kind="single"`, with no target and their own
  stop limits. They need a scanner, and publisher settings for those limits.
- **Weekly portfolios (H2):** use `kind="portfolio"`, with coins and weights in `plan`.
  They need a scanner, a publisher and a `Follower` added in `service.py`.

Both also need an approved rule set. Neither is built.

`review.py` is the place for an optional Claude review. It can only reject a signal or
add a note, and does nothing yet.

## Before it's used

Steps 1 and 2 below are done (see Status).

1. Run every test, including the archive downloaders (`httpx` moved to 0.28) and new
   tests of the bot's login on a test database. Confirm the research code's fingerprint
   hasn't changed.
2. Show the user the backup and migration steps, and wait for approval. Then back up the
   database and run:

   ```powershell
   uv run alembic upgrade head
   ```

   ```powershell
   uv run python scripts/create_bot_user.py
   ```

   After that, Alembic commands only work in folders that have migration 0008. Don't
   merge this branch while research is running.
3. Update the collector's data, and recheck its saved candles against Binance. Measure
   a real scan's time and peak memory.
4. Try the summary and commands. **Ask the user before turning on scanning.** Keep it off
   if signals can't reliably be sent within 5 minutes of the candle closing, or if the PC
   runs short of memory.

## Running it

**One click (4 December 2026):** on the desktop, "Start Crypto Bot" and "Stop Crypto Bot"
run `scripts/start_all.ps1` and `scripts/stop_all.ps1`. Both were tested.

- **Start:** waits for Docker (starting Docker Desktop if needed), runs `docker compose
  up -d --wait`, then opens the collector and the bot, each in its own window. A program
  that's already running isn't started again.
- **Stop:** asks the bot and the collector to stop by creating a request file in `logs/`.
  The bot waits for any message being sent, and the collector stops at its next sleep,
  never mid-update. Then `docker compose stop`, and a check that the database log says
  it shut down cleanly. If something is still running after 3 minutes, it asks before
  forcing it.
- **Startup retry:** if Telegram can't be reached when the bot starts, it retries for
  about 30 minutes. A refused token still stops it at once.
- **A stopped collector's maintenance** is logged as failed (`CancelledError`). This is
  expected. Saved data is kept, and maintenance runs again at the next start.

**By hand:**

Run the collector and the bot in separate terminals:

```powershell
uv run signalbot run
```

```powershell
uv run signalbot bot
```

Keep the PC awake. The bot needs `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID`,
`TELEGRAM_ADMIN_USER_ID` and `BOT_DB_PASSWORD` in `.env`. Its log is `logs/bot.log`.

To move to a VPS, run the same two commands as services. The bot uses polling, so it
doesn't need any open ports. Move the database and `.env` securely, and **stop the bot
on the PC first**. Its lock only works within one database, so it can't detect a second
bot that uses another one.
