# Old and new commit hashes

On 30 November 2026, before this project was published, the author and committer
names and emails were replaced in its first 40 commits. This protects personal
details. **It also changed every commit hash.**

The [trial log](phase-2-trials.jsonl) is a hash chain, so changing the old hashes in
it would break it. **The trial log, reports, progress notes, research code and commit
messages still use the old hashes.** Use this table to find the matching new commits.

## What was checked

- For each old commit, only the names, emails and parent hashes were replaced. The
  result matched the new commit **byte for byte, for all 40 commits**. Files, messages
  and dates didn't change.
- All 1,520 lines of the trial log pass its chain check.
- The rule fingerprints in the trial log were recalculated from the new commits, and
  **all of them match**:

| Old commit | New commit | Rule fingerprint starts with |
|---|---|---|
| `d1efd24` | `5353421` | `0b783b63146d` |
| `15ba070` | `c314980` | `4f6ff7b6cc4f` |
| `355c252` | `0f468b8` | `4f6ff7b6cc4f` |
| `8af8508` | `3e23957` | `a97b0afbad4c` |

**What you can check yourself:** you can recalculate those fingerprints with
`rules_fingerprint` in [version.py](../src/signalbot/version.py), and check the log
with `TrialLog.entries()` in [trials.py](../src/signalbot/research/trials.py).
**You can't fully verify the old hashes**, because that needs the original commits,
which are private. The log's chain also can't show whether its last lines were
removed or the whole file was replaced.

## All 40 commits, oldest first

| # | Old hash | New hash | Commit |
|---|---|---|---|
| 1 | `3d1357c8353392b37498bc9fbcb1053348b7e7a6` | `34ae29dbc08e27cc15c7b59a1a9e22be712a2887` | Add project guide, gitignore and env template |
| 2 | `6414eb2e23a0541a7052266cd576662600bb17c1` | `6b31a8e7388de0415942fc0fd089b84ffe8b7b24` | Add Context7 and CCXT MCP servers (public data only) |
| 3 | `68688d1031d57dbf7a9f41a6db7af6450232bf55` | `a4f91e843f7a78f0ad132f215dd9629ad19c5971` | Pin MCP server versions |
| 4 | `ba8361ea4d00e4eea79d1aee2835d26dfadabf67` | `c0b55e238eb0c1f0a92b224a2df44d4a2ac193b7` | Add project skeleton with validated config and logging |
| 5 | `b97bade73393f8f2e30c2ecd86c0414fbbdb40b1` | `952719d3da43d1af82fda9190edac913ee3095d7` | Add TimescaleDB, migrations and repository |
| 6 | `176a7edad474ae5ecd75e5b3033968d39637180f` | `fe71251ad0d58b839d3f318837353cbee6c743e4` | Add public-only exchange client with retries |
| 7 | `ed656bb77685dafa02484ced5181e38126a34603` | `6258620bfa9403eb32c60fdf16cfed8e816aa4e4` | Add watchlist selection |
| 8 | `388092aaaaf49e885376e62b37a74ba46ab9a499` | `dd02df5bb9796778907f1fde9ded3b8ea1d20ed7` | Add candle backfill for 15m, 30m and 1h |
| 9 | `9769eb461cc62310a024cffdd37c2e54b69a0344` | `24e4a5ea361da919545527401fdc7a7e07e2d61d` | Add funding and open interest collection |
| 10 | `7ddae71b2c4a905fdc8ecb44e56a2815c19b5327` | `888b9509a3225002a87eed9f44612a44830100b1` | Add updates, gap commands, freshness checks and scheduler |
| 11 | `ceed04acadad93b105180fd6213b2f383fd892f4` | `bb3b055342d0b7d6ac13b308cd84e59db6520abb` | Request 499 Binance candles per page to cut rate-limit cost |
| 12 | `dda9cc2dfca71ca49315394eb3a3c8f293b4071b` | `00539a47acb4530a68333d61f855e6d1527c1f64` | Add per-day verification of archive open interest times |
| 13 | `d54a68ace2e143880a06a1b2cb45bad03700658c` | `8e1f72338b733ec59afec99eb1aa7651efad6880` | Add open interest and shell editing rules to CLAUDE.md |
| 14 | `3b88cf952a640418334e3e13a2d5f7f67d4384e1` | `df20b4cae74cbac6a7e17bce7e2628928ca4b259` | Add read-only Postgres MCP |
| 15 | `588ef2b034ee822a7a0f9af9cfa8798206850ba0` | `34cf615075c05c388b29ea947dcbcf649629cf5e` | Add data-quality report for 29 November 2026 |
| 16 | `68b487c1b8ee399ba6276f7611250c26f5f132d4` | `79d0a7f9bd2b4db6c050d37c8c0466f4ddff44c1` | Exclude 15 Oct 2026 from verified OI and check OI values |
| 17 | `891b2786fa2b8a847bcf7704428e895be2a5beea` | `80897398871ebb661d7be2b072561e0839bb13a2` | Update data-quality report after the open interest fix |
| 18 | `6fad503f5fa61bbb48d6daa4c761fede701117d8` | `8edb9463e498738101510456151f457ab7e0468b` | Add approved Phase 2 plan and progress notes |
| 19 | `5d64179b5c0ec1e9a2bccdaeed42abfd4a6790cc` | `039aeb151ace7211f243c7209ad6717d795e5edd` | Add single open interest reader with live check and restricted login |
| 20 | `1b86a5001c34518b0a59a72be2131842faad62ef` | `1996a2d65c2d19f99180059121bca33f95cf4f4e` | Add holdout guard, point-in-time features and look-ahead tests |
| 21 | `cedd2e9b9da51308aa5e7f827d5f35f446db2286` | `189e0d557133c786d4ef8cc9d989788f19c5a886` | Add market regime filter |
| 22 | `6695b7d472c131a070e42ec78e9a52abf8c5f72e` | `b21a1e56d0095c2ad23cddea1dd32048161106f4` | Add trend pullback setup and signal scanner |
| 23 | `a106d51fccd254aabc3c524f8b6b503271c55974` | `c4472775dedc794491fe1d71d9f9f789331bd10f` | Add event-driven backtester with realistic costs |
| 24 | `9feceeae2de5c81732120ca851b08c04e7d03162` | `d82d7a55ba2b4cdd19c94ec1ed8ed0f4033f5e8b` | Add metrics, append-only trial log and reports |
| 25 | `23d697998e2a37ca0bc335c1b1294d43103fc6dd` | `d92bb00b0806e0c7ddab144f5c050d3f187d2c6e` | Add range breakout and failed breakout setups |
| 26 | `616e58c943e604312345ce6d51771a00f4d9264a` | `3e7ae86e48758789234a0bc5fe54930c1832803b` | Add daily archive download and past watchlists |
| 27 | `527d4bc4f53fafbfe8e2322ae0507958907e01b0` | `99dcd380d049fdca049309cd17257332a6351c72` | Add past watchlist checkpoint report |
| 28 | `a91d0ee60b5e6d4fb0fb4ff3b342ea08b5afa9a2` | `4cf15b3abaa842e7859cc957b541111185b03474` | Add final watchlists and pre-holdout 15m and funding import |
| 29 | `d1efd243a12fe4b9280f0a75a1507fc6b8ee10f1` | `5353421b525fdbde4fb3420ece43ad58ebe6883e` | Add walk-forward testing, baselines and unreliable candle exclusions |
| 30 | `70b951aee4c12864ec92fffbe5d7c0c2793147bb` | `9bcbd9c350dd2fd4c8f952576c784ec101d320e6` | Record first development run (buy-and-hold results are invalid) |
| 31 | `79244509cb0f282d4cbb43d9f334d054987d568e` | `76764882c6a01ef9efead1ea67bbd99dddbbc5b2` | Mark first development run invalid and record the replay |
| 32 | `463a0f3221029cad8d45771adf2ae48f8425a2e1` | `f18eb02957b27143e23ddeaab73a2f91f8695e19` | Record approval and plan for the step 9 fixes and rerun |
| 33 | `d14018a3d3f717e4433ded6559b103a69a194d58` | `60aaed53477cf4479ed74763fa50cdfda76dec6d` | Save result hashes before the slippage fix and archive the invalid report |
| 34 | `15ba070f0faed0a3601d15fb6fd4a2fe3c083fb1` | `c31498000495d1365463448412e7d097ed105927` | Fix slippage after missing candles and buy-and-hold NaN, add cost diagnostic |
| 35 | `ffede71ebbd7c3a497866c396fe91c987d4cfada` | `e6feb0a5b69ad8fc71f8f486fd910c2a5195129b` | Record second development run (not checked yet) |
| 36 | `355c2529e5dffdd6116d7aa2270262cc83a876d4` | `0f468b80a2f0a6f9383f147ac426b2ecff2751ba` | Track the development report's training scores |
| 37 | `e0e50d7a89c93da798219395ab8effbd8b6827c8` | `d6925f028ba708aad5475ce7d729c1a8137cce84` | Add second run checks and mark its buy-and-hold results invalid |
| 38 | `8af85084410fa8fb172ccc38e2905ccfde371a44` | `3e239571e144584ee2ca28558ae89f9ebe972e4a` | Stop buy-and-hold from using leverage, and add a command to run only it |
| 39 | `0b19c980282cad2bf54573f29c27aaf691ac569f` | `71d5479fc91f230d690e23bf60956e23e96f578a` | Record buy-and-hold rerun (not checked yet) |
| 40 | `6f17ed7f7d1487d3fb794239d4874e1dcd3c0e0c` | `c4719cdb516bce75cbd950385874282f122dc1e4` | Add corrected buy-and-hold results and record the verified backup |
