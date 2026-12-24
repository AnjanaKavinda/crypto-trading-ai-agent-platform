# OF5 public-data recorder: deployment runbook

Issue #603 · plan `claude-correction:live-view-and-recorder-plan` on #516 ·
owner answer: run it on "a small cloud server".

The recorder runs 24/7 and records **Binance public market streams** for
BTCUSDT and ETHUSDT on Spot and USDⓈ-M. It has **no API keys, no account and no
order path**. What it records:

- aggregate trades
- order-book diff updates, sequence-checked against REST depth snapshots
- mark price and funding
- forced orders (liquidations)

Recorded data is **not evidence** until a later validation step (OF3/OF4)
accepts it.

**Only you can do the steps marked _OWNER_:** choosing a provider, creating
and paying for the server, and holding its login. Claude never receives the
server's address, passwords, SSH keys or provider credentials.

## What you get on disk (`/data` in the container)

| Path | Content |
| --- | --- |
| `data/<market>/<day>/<market>-<YYYYMMDDTHH>-<n>.jsonl.gz` | One gzip JSON-lines file per market per UTC hour. Each line is `{"recv_ms", "conn", "msg"}`, and `msg` is the exchange message unchanged. `n` counts restart segments within the hour. |
| `manifests/<day>.jsonl` | One line per **closed** file: SHA-256, bytes, record count, first/last receive time. A data file with no manifest line (crash before close) is not trusted. |
| `gaps.jsonl` | Every `DISCONNECTED`, `SEQUENCE_GAP`, `SNAPSHOT_NOT_BRIDGED` and `SNAPSHOT_FAILED`, and every restart: `STOPPED` on a clean shutdown and `STARTED` on start, with `since`, the last record time of the previous run's closed files (so a crash is covered too). Gaps are recorded, never filled or patched. |
| `health.json` | Heartbeat, rewritten every 10 s. Shows connection states, last message times, message counts, book states (`LIVE` / `SYNCING` / `AWAITING_SNAPSHOT`) and recent gaps. |
| `summaries/<day>/` | Per-day summaries (#699, step 8): per market and symbol, a per-minute footprint and 5 s book snapshots, plus `manifest.json` (sha256 of every summary file, the raw files read with their sha256, the day's recorder gaps, the code commit). Labelled "recorded (OF5) — not evidence". |
| `maintenance.json` | The last `maintain` run: days summarised, summary errors, the retention applied (`retention`), raw days deleted, old days kept and why, free disk. Also shown in `health.json` under `storage` and `disk`. |
| `retention.jsonl` | One line per deleted raw day: day, files, bytes, time. |

**Order-book rules (from Binance's documented sync procedure):**
- Every disconnect or sequence break is a gap, followed by a fresh REST snapshot and a re-sync.
- Each hour also records one REST snapshot per book. That lets every hourly file be rebuilt on its own.
- An extra REST snapshot is recorded when the last trade price comes within 25 % of the half-range from an edge of the last snapshot's price range, at most once a minute per book (#706). `health.json` counts them in `adaptive_snapshots_since_start`.
- Binance closes every stream connection after about 24 hours. Each of those reconnects appears as a short `DISCONNECTED` gap. That is expected, and it is recorded honestly.

## 1. Provision (_OWNER_)

1. Pick a provider and a region **where access to Binance public market data is permitted**. Use the same terms and region review you used for Spot collection.
2. **Size for the first-day measurement:** start with the smallest general-purpose VM that has 1 vCPU, 1–2 GB RAM, 30 GB disk and Ubuntu 24.04 LTS. Do not pick a long-term size or retention yet (see step 5).
3. **Security:**
   - Log in with an SSH key only.
   - Open **no inbound ports** except SSH, ideally only from your own IP.
   - The recorder needs outbound HTTPS/WSS only.
   - Put no exchange keys and no other secrets on the server.

## 2. Install

On the server:

```bash
sudo apt-get update && sudo apt-get install -y docker.io git
sudo usermod -aG docker "$USER"   # log out and back in once
git clone https://github.com/AnjanaKavinda/crypto-trading-ai-agent-platform.git
cd crypto-trading-ai-agent-platform
git checkout dev                   # or the merged commit you approved
docker build -f apps/api/Dockerfile.recorder \
  --build-arg CODE_COMMIT=$(git rev-parse HEAD) -t public-recorder .
sudo mkdir -p /srv/recorder && sudo chown 10001 /srv/recorder
```

## 3. Start

```bash
docker run -d --name public-recorder --restart unless-stopped \
  -v /srv/recorder:/data public-recorder
```

To stop it cleanly, run `docker stop public-recorder`. It closes the current files and writes their manifest lines.

## 4. Verify (first 10 minutes)

```bash
docker ps --filter name=public-recorder        # STATUS shows (healthy) after ~1 min
cat /srv/recorder/health.json                   # see the checklist below
ls -R /srv/recorder/data | head
tail -n 5 /srv/recorder/gaps.jsonl              # only the start-up entries expected
```

In `health.json`, check that:
- all three connections are `CONNECTED`;
- all four books are `LIVE`;
- `last_message_at` is within the last few seconds.

**If USDⓈ-M stays disconnected:** Binance serves USDⓈ-M trades, mark price and forced orders on `/market` and the book on `/public`. The URLs are in `apps/api/src/trading_platform_api/recorder/runner.py`. Report the error on #603; don't edit the server.

After the first full UTC hour, `manifests/<today>.jsonl` has one line per market.

## 5. Measure storage (after the first full UTC day), then decide retention

```bash
docker exec public-recorder python -m trading_platform_api.recorder \
  summary --out /data --day 2026-12-06        # the first complete UTC day
du -sh /srv/recorder
```

Post the `summary` JSON (bytes per market, files, records, gaps) on #603. Claude then posts the storage estimate and the retention and size options. **No retention setting is fixed before that measurement.** Measured on 2026-12-11/12: about 1.0–1.6 GB a day. The retention decision is `owner-answer:recorder-storage` on #516, set up in step 8. Until step 8 is enabled, nothing is deleted automatically, so watch free disk space (`df -h /`).

## 6. Update

```bash
cd crypto-trading-ai-agent-platform && git pull
docker build -f apps/api/Dockerfile.recorder \
  --build-arg CODE_COMMIT=$(git rev-parse HEAD) -t public-recorder .
docker stop public-recorder && docker rm public-recorder
docker run -d --name public-recorder --restart unless-stopped \
  -v /srv/recorder:/data public-recorder
```

The stop and start appear in `gaps.jsonl` as `STOPPED` and `STARTED` lines for each market (from the image that includes the restart-gap change; earlier images wrote nothing, see `claude-note:recorder-rebuild-dc7dbdb`). `STARTED` carries `since`, the last record time before the restart, and the summaries mark that whole hole as GAP (footprint minutes, book snapshots and liquidation minutes), never as a minute with fewer trades. The next file is a new segment. Existing files are never rewritten.

## 7. Backups and access

Copy closed files off the server with `rsync`/`scp` from your own machine, using your SSH key. Check copies against `manifests/*.jsonl` (`sha256sum`). Never copy a file that has no manifest line yet.

## 8. Summaries and raw retention (#699; 14 days from `owner-answer:recorder-retention-14`)

`maintain` runs **beside** the recorder (`docker exec`) and never changes raw recording. It does two things:

1. It builds `summaries/<day>/` for every finished UTC day that has none. A day counts as finished from 01:15 UTC the next day, once the next day's 00 h file is closed.
2. It deletes a raw day only when **all** of these hold:
   - the day is older than the retention setting: **14 days** by default (`RECORDER_RAW_KEEP_DAYS` in the container, or `maintain --keep-days N`, at least 7). **When the server has less than 10 GB free, that run keeps 7 days instead** and says so in `maintenance.json` and in `health.json` under `storage.retention` (`applied_days`, and `fallback_reason` starting `LOW_DISK_FALLBACK`);
   - its summaries exist and every file matches `manifest.json`;
   - they were built from exactly the raw files that the day's recorder manifest lists;
   - the summary has its liquidation files (schema v3). A v2 summary whose liquidation build failed keeps its raw day (`NO_LIQUIDATION_SUMMARY` in `maintenance.json`).

Before retention, `maintain` adds the two liquidation files to every v2 day whose raw files are still on the server (`liquidations_added`, or `liquidations_to_add` in a dry run; failures in `liquidation_errors`). Nothing else is rebuilt, and a v2 day whose raw files are gone stays v2, valid and readable.

A data file with no manifest line is never deleted (`unlisted_kept`). Recorder manifests, `gaps.jsonl` and summaries are never deleted.

**What a summary holds** (fixed, from `owner-answer:recorder-storage`):

| Kind | Content | Rows |
| --- | --- | --- |
| footprint | Per minute: buy- and sell-aggressor base volume and trade count per price row, from aggregate trades. | BTC 1 USDT, ETH 0.1 USDT |
| liquidations (perpetual only, schema v3) | Per minute and side (`long_liquidated` = forced SELL, `short_liquidated` = forced BUY): count, total base size (filled quantity `z`), total quote value (`z` × average price `ap`) and the largest single order (size and price), from the recorded `@forceOrder` messages; an order with `z` = 0 is skipped. A minute with none is an explicit zero row only when the perpetual market connection was connected for the whole minute (`markPrice@1s` heartbeats at most 5 s apart across it, and no recorder gap on that connection); otherwise it is `GAP`. **Lower bound:** Binance pushes at most the latest liquidation per symbol per second, so counts and sizes are a lower bound (`completeness: LOWER_BOUND_1_PER_SECOND` in the manifest and every API response). | — |
| book | Every 5 s: bid and ask size per row within ±0.5 % of mid, from a book rebuilt with the recorder's sequence rules. Only rows inside the last REST snapshot's 1000-level range (`lo`/`hi`) are listed. When one side has no level inside that range (the price has moved to or past its edge), the line is still listed with the covered rows nearest that edge and `outside_covered_range: "ask"` or `"bid"`; best bid and ask are then `null`, never estimated (#706). | BTC 5 USDT, ETH 0.5 USDT |

A minute or snapshot is `GAP` when its data cannot be proven complete, and the reason is given. GAPs are never filled or interpolated. The causes are:
- an aggregate-trade id jump;
- a book that is not synced, or a broken diff sequence;
- no later event to confirm the data;
- a `gaps.jsonl` entry.

### 8a. Deploy

Run step 6 (update) with the `--build-arg CODE_COMMIT=...` line shown there. Summaries are refused when the image has no commit, because the commit goes into every summary's provenance.

### 8b. First build for the days already recorded (dry run first)

The build must not slow the live recorder on the 1-vCPU server. It always runs at the lowest CPU priority (`nice -n 19`) and the idle I/O class (`ionice -c3`).

Put `nice` and `ionice` **after** `docker exec`. A priority set in front of `docker exec` applies only to the docker client: Docker starts the process inside the container itself, so the build would still run at normal priority.

`ionice -c3` takes effect only where the disk's I/O scheduler honours it (BFQ). On other schedulers it is harmless and `nice -n 19` still applies.

Run it at a quiet hour; 02:15 UTC is a good default.

```bash
docker exec public-recorder python -m trading_platform_api.recorder \
  maintain --out /data --dry-run          # days to build; would_delete; would_delete_after_build
before=$(wc -l < /srv/recorder/gaps.jsonl)  # recorder gaps so far
date -u +%FT%TZ                             # build start
docker exec public-recorder nice -n 19 ionice -c3 python -m trading_platform_api.recorder \
  summarize --out /data --day 2026-12-11    # one day first: a few minutes on 1 vCPU
date -u +%FT%TZ                             # build end
tail -n +$((before + 1)) /srv/recorder/gaps.jsonl   # recorder gaps recorded during the build
cat /srv/recorder/summaries/2026-12-11/manifest.json | head -80
```

`would_delete_after_build` lists the old raw days that a real run would first summarise and then delete, if their new summaries verify.

**After the build, check `gaps.jsonl`.** The `tail` line should print nothing. If it prints any gap between the build start and end, post those lines on #699 with the two times, and do not enable step 8c yet. The one gap that is not caused by the build is Binance's planned 24-hour `DISCONNECTED`, and only when it lines up with the connection's 24-hour cycle.

Post the `files` part of `manifest.json` for 2026-12-11 on #699. It shows the measured sizes and these counts:
- `minutes_ok` / `minutes_gap` and `trade_id_breaks`;
- `snapshots_ok` / `snapshots_gap`;
- `median_band_covered_fraction`: the share of the ±0.5 % band that the 1000-level snapshots actually covered (at most 1 since #706; before that, row rounding could push it slightly above 1);
- `snapshots_partial`: snapshots listed with one side `outside_covered_range` (counted within `snapshots_ok`).

Claude checks these before you enable retention. A large `trade_id_breaks` count on USDⓈ-M, or a low covered fraction on Spot, is reported there rather than hidden.

### 8b2. After #706: rebuild the summaries for the raw days still on the server

Summaries built before #706 (schema `of5-recorder-summary-v1`) listed a whole-snapshot `EMPTY_SIDE` GAP where one side had moved outside the covered range. Rebuild them from the raw files, which are all still on the server because retention is off. A rebuild replaces a v1 summary folder only after the new build has completed; the raw files are untouched. A v1 summary never verifies, so retention could never delete its raw day anyway.

1. Deploy the new image (step 6 with `--build-arg CODE_COMMIT=...`). From then on the recorder also takes the adaptive snapshots.
2. List what will be rebuilt:

   ```bash
   docker exec public-recorder python -m trading_platform_api.recorder maintain --out /data --dry-run
   ```

   `summaries_to_build` should name every recorded day, including 2026-12-11.
3. Rebuild one day at a time at the lowest priority, checking `gaps.jsonl` as in 8b:

   ```bash
   for day in 2026-12-11 2026-12-12 2026-12-13; do   # every day listed in step 2
     before=$(wc -l < /srv/recorder/gaps.jsonl)
     docker exec public-recorder nice -n 19 ionice -c3 python -m trading_platform_api.recorder \
       summarize --out /data --day "$day"
     tail -n +$((before + 1)) /srv/recorder/gaps.jsonl
   done
   ```

4. Post the `files` counts of each new `manifest.json` on #699, together with `adaptive_snapshots_since_start` from `health.json`. The counts are `snapshots_ok`, `snapshots_partial`, `snapshots_gap` and `median_band_covered_fraction`. Days recorded **before** the new image keep the hourly-only snapshots, so their partial counts stay high; days recorded after it should show far fewer.
5. Once Claude has checked the counts, enable step 8c.

### 8c. Enable daily maintenance

On the server, `crontab -e`, add one line. It runs daily at 02:15 UTC, a quiet hour, at the lowest CPU and I/O priority inside the container. If your server clock is not UTC, change the hour.

```cron
15 2 * * * docker exec public-recorder nice -n 19 ionice -c3 python -m trading_platform_api.recorder maintain --out /data >> $HOME/recorder-maintain.log 2>&1
```

Check the next day:
- `cat /srv/recorder/maintenance.json`;
- `tail /srv/recorder/retention.jsonl`;
- in `health.json`: `storage.nothing_deleted_reason`, and `disk.warning`, which reads `LOW_DISK` when free space is below 20 %;
- `gaps.jsonl` has no new gap between 02:15 UTC and the run's `updated_at` in `maintenance.json`.

With 14-day retention, the disk should settle at about 14–22 GB of raw files plus about 20 MB a day of summaries (at two coins). Check your disk size in `disk.total_bytes` (and `disk.free_bytes`) in `maintenance.json`: on a disk of about 50 GB, about 20–28 GB stays free, so the 10 GB fallback to 7 days should not normally trigger. It guards against growth, for example more coins. Check `storage.retention` in `health.json` after each run. That 20 MB figure is a synthetic estimate; 8b gives the measured one.

### 8c2. Rebuild the server image: 14-day retention (#724) and liquidation summaries

One rebuild covers both `owner-answer:recorder-retention-14` and the liquidation summaries (`owner-answer:recorder-fields` 2).

1. Run step 6 (update) on the server, with the `--build-arg CODE_COMMIT=...` line. No new `docker run` option is needed: 14 days is the default. To choose another value, add `-e RECORDER_RAW_KEEP_DAYS=<days>` to the `docker run` line (at least 7).
2. Preview with a dry run: `docker exec public-recorder python -m trading_platform_api.recorder maintain --out /data --dry-run`.
   - Its `retention` shows `configured_days: 14` and `applied_days: 14` (or 7, with `fallback_reason`, if the disk is below 10 GB free).
   - `liquidations_to_add` lists the v2 days that still have raw files; they get their liquidation files on the next real run.
   - `kept` lists only days **older than the retention setting** that are kept, with the reason. While no raw day is older than 14 days it is empty, and `nothing_deleted_reason` reads "No raw day is older than 14 days." A v2 day older than that shows as kept with `NO_LIQUIDATION_SUMMARY` in a dry run, because the dry run does not add the liquidation files.
3. The 02:15 UTC cron line (8c) is unchanged. After the next run, check `liquidations_added` and that `liquidation_errors` is empty in `maintenance.json`, and post the `orders`, `minutes_ok` and `minutes_gap` counts of one day's two liquidation files (from its `manifest.json`) on #516.

### 8c3. Coin measurement: extra perpetual symbols (item (d), #516)

The recorder records `RECORDER_SYMBOLS` on the perpetual market and `RECORDER_SPOT_SYMBOLS` on Spot. Both default to `BTCUSDT,ETHUSDT`, so nothing changes until they are set. Any other symbol needs an entry in the committed file `apps/api/src/trading_platform_api/recorder/data/recorder-symbol-ticks.json`; without one the recorder, the summaries, the pull and the desk API refuse it.

**Rows** (`owner-answer:orderflow-a-build-rows` item 3, the same rule as the Track A reducer):
- BTCUSDT and ETHUSDT keep footprint 1 / 0.1 USDT and book 5 / 0.5 USDT.
- Every other symbol (the Track A coins and XAUUSDT), per UTC day: footprint row = the largest 1, 2 or 5 × 10^k that is ≤ 0.02 % of the **previous day's close** in the same market; book row = 5 × footprint row.
- The previous close is the price of the last aggregate trade (highest id) the recorder recorded on the previous day. It is read from that day's summary manifest (`closes`), or from its raw files when every one of them verifies. If that last trade is before 23:55 UTC (the recording ended early), the row still follows it and the day's `rows` entry says so: `close_source_note: LAST_RECORDED_TRADE_STALE` with `last_trade_at`.
- With no previous close (the first day of a symbol, or a previous day whose raw files are gone or do not verify), that symbol's footprint and book are GAP all day (`NO_PREVIOUS_CLOSE`). Nothing is guessed.
- Each day's `manifest.json` records the rows used and their previous close under `rows`. The desk API reads each day's row from there. A requested row must be a multiple of every day's row in the range; the default is their least common multiple.
- The ticks file keeps each symbol's `tickSize` for reference only; it holds no rows for these symbols.

**Step 1 (_OWNER_ PC, once): the ticks file.**
1. Write the ticks file. It reads Binance's public `/fapi/v1/exchangeInfo` (no key); no klines are needed:

   ```powershell
   .venv\Scripts\python -m trading_platform_api.recorder ticks --symbols SOLUSDT,XRPUSDT,BNBUSDT,DOGEUSDT,XAUUSDT
   ```

   It prints each symbol's tick and the file's sha256. It writes nothing if any symbol is missing from the response.
2. Post the printed lines and the file on #516. Claude opens a Lane E PR that commits the file unchanged.

**Step 2 (server, after that PR merges): one measured day.**
1. Run step 6 (update; it also covers #726's restart gaps). Add `-e RECORDER_SYMBOLS=BTCUSDT,ETHUSDT,SOLUSDT,XRPUSDT,BNBUSDT,DOGEUSDT,XAUUSDT` to the `docker run` line. Spot stays BTCUSDT and ETHUSDT. Check `health.json`: 3 connections CONNECTED and 11 books LIVE (4 Spot + 7 perpetual).
2. Sample CPU and memory every 10 minutes for the measured day:

   ```bash
   nohup sh -c 'while true; do echo "$(date -u +%FT%TZ),$(docker stats --no-stream --format "{{.CPUPerc}},{{.MemUsage}}" public-recorder)" >> $HOME/recorder-stats.csv; sleep 600; done' >/dev/null 2>&1 &
   ```

3. After the first full UTC day **D** with all symbols, and after that night's `maintain` has built D's summaries, run the command below. (The partial start day has no previous close for the new symbols, so their footprint and book are GAP that day; D's rows come from the start day's last trade.)

   ```bash
   docker cp $HOME/recorder-stats.csv public-recorder:/tmp/recorder-stats.csv
   docker exec public-recorder python -m trading_platform_api.recorder measure --out /data --day D --stats-log /tmp/recorder-stats.csv --archive-free-gb <free GB on your D: drive>
   ```

   For each market and symbol it gives messages, uncompressed bytes, raw bytes and summary bytes. Raw bytes are each file's compressed size shared out by the symbols' uncompressed shares; the day's total is exact. It also gives CPU and memory (mean and max), raw bytes at 14-day retention against the server disk, and the PC archive rate with days until the 20 GB floor.
4. Stop the sampler (`pkill -f recorder-stats.csv`) and post the JSON on #516. Keeping or dropping each symbol is an owner decision; nothing changes automatically. To go back, run step 6 without `-e RECORDER_SYMBOLS`.

### 8c4. USD-M only: BTCUSDT, ETHUSDT, SOLUSDT, BNBUSDT (`owner-answer:orderflow-hybrid-r1` 1d)

Apply this only after the owner gives the go-ahead on #516. `RECORDER_SPOT_SYMBOLS=none` records no Spot. An empty value still means `BTCUSDT,ETHUSDT`, and `RECORDER_SYMBOLS=none` is refused. SOLUSDT and BNBUSDT are already in the committed ticks file.

1. Run step 6 (update), adding `-e RECORDER_SYMBOLS=BTCUSDT,ETHUSDT,SOLUSDT,BNBUSDT -e RECORDER_SPOT_SYMBOLS=none` to the `docker run` line.
2. Check `health.json`:
   - 2 connections CONNECTED (`usdm-market`, `usdm-public`), with no `spot` connection;
   - 4 books LIVE (`usdm:` only);
   - `gaps.jsonl` gets the new `STARTED` line for `usdm` only. The old run's `STOPPED` line is written for both markets.
3. After the next `maintain`:
   - The day Spot stopped is summarised with Spot up to the stop (GAP after it). Its Spot symbols come from the previous day's summary.
   - If that build is refused (no previous summary with Spot), build that one day by hand with the Spot symbols it recorded: `docker exec -e RECORDER_SPOT_SYMBOLS=BTCUSDT,ETHUSDT public-recorder python -m trading_platform_api.recorder summarize --out /data --day <day>`.
   - Later days list `spot: []` in their manifest and have no Spot files.
4. **Nothing already recorded is deleted.** Raw Spot files, summaries, pulled days and archives stay. Raw days are still deleted only after their summaries verify.
   - On the desk, Spot days before the switch draw as before.
   - Later Spot days are refused with 404 `RECORDER_NOT_RECORDED`.
5. To go back, run step 6 without the two `-e` settings.

### 8d. Pull to your PC (_OWNER_ setup, once)

`recorder-pull` copies each new `summaries/<day>/` from the server to `<research root>/recorder/<day>/`, where the research root is `TRADING_PLATFORM_FUTURES_RESEARCH_HOST_DIR` from the environment or `.env` (default `research-data`). That is the folder the stack mounts for the desk API, so with `TRADING_PLATFORM_FUTURES_RESEARCH_HOST_DIR=./research-data/futures` the days land in `research-data/futures/recorder/`. `--dest` overrides it. It works in this order:
1. It copies `manifest.json` first, then every file the manifest lists.
2. It checks every file's sha256 against the manifest.
3. It moves the day into place only when all of them match.

A mismatch rejects the whole day, and nothing of it is kept. The pull itself never copies raw files; the raw-day archive below does, when it is configured.

A day you already hold as v2 is upgraded once the server's copy is v3 (with liquidations): the pull reads the server's manifest, copies the whole v3 day, verifies every file and only then replaces the local day folder (`UPGRADED`). `pull-log.jsonl` records the replaced manifest's sha256. Summaries are derived from the raw files, so nothing is lost. While the server's copy is still v2, the day stays `ALREADY_VERIFIED`.

The server's address, user and key path stay on your PC. Put them in your local `.env`, which is never committed:

```bash
RECORDER_SSH_HOST=<your server address>
RECORDER_SSH_USER=<your login>
RECORDER_SSH_KEY=C:/Users/<you>/.ssh/<your key>
# optional: RECORDER_REMOTE_DIR=/srv/recorder/summaries
```

Listing the server's summaries, the pull's first step, stops after **60 s** and is tried **once more** (on 2026-12-22 and 2026-12-24 it hung until the 300 s limit). Each attempt is a line in `pull-log.jsonl` (`list_summaries`, outcome, seconds), with no address, user or path. A retried run also prints one line per attempt. If both attempts fail, the pull fails as before, with the same message, and nothing changes.

Connect once by hand with `ssh` first, so the server is in your `known_hosts`. The pull runs in batch mode with strict host-key checking: an unknown or changed host key fails closed, and no password prompt ever appears. Its output and the daily-check report never print the address, user or key.

```bash
python -m trading_platform_api.research recorder-pull     # PULLED / ALREADY_VERIFIED / REJECTED per day
```

**Raw-day archive (`owner-answer:recorder-fields` 1):** set `RECORDER_RAW_ARCHIVE_DIR` in the same local `.env` (for example `RECORDER_RAW_ARCHIVE_DIR=D:/of5-raw`), and `recorder-pull` and `daily-check` also copy every **finished** raw day still on the server into it, in the recorder's own layout (`data/<market>/<day>/…` and `manifests/<day>.jsonl`). The server's raw root is the folder holding `summaries/` (the parent of `RECORDER_REMOTE_DIR`, default `/srv/recorder`).
1. It copies the day's recorder manifest first. If the drive's free space after the day's listed bytes would drop below **20 GB**, the day is refused (`REFUSED FREE_SPACE_FLOOR`) before any data file is copied.
2. It copies each listed file into `<archive>/.staging/<day>/` and checks its sha256 and size against the manifest. A staged file that already verifies is reused. A file that fails is moved, never deleted, to `<archive>/.rejected/<day>/<name>.<UTC time>` and copied once more. If that copy also fails, the day is refused and reported (`REJECTED`).
3. Only then are the files moved into place, with `manifests/<day>.jsonl` last. That file marks the day archived, and `archive-log.jsonl` gets one line. An archived day is never copied or overwritten again.

Nothing is ever deleted, on the server or on the drive; clear `.rejected/` by hand once you have looked at it. Days you copied by hand in the same layout count as archived when every listed file is present with its size. The full sha256 check runs when a day is archived; the daily check then confirms each archived day's files are present with their sizes.

**Daily check:** when the three `RECORDER_SSH_*` values are set, `daily-check` also runs the pull as one line ("recorder pull …"). With `RECORDER_RAW_ARCHIVE_DIR` set it adds "recorder raw archive …": the days archived this run, the days in the archive and the drive's free space. It is a PROBLEM when free space is below 20 GB, when a day was refused or rejected, or when a finished day older than 5 days that is still on the server is not archived (server retention deletes after 14 days, or 7 when its disk is low). Days already deleted on the server are not counted. A rejected day or an unreachable server is a PROBLEM. When they are not set, the step is skipped.

**Desk API (read-only):** the local stack serves the pulled days from `<research root>/recorder`, which it sees through the research mount (`TRADING_PLATFORM_FUTURES_RESEARCH_HOST_DIR`, default `./research-data`). Every response is labelled "recorded (OF5) — not evidence".
- `GET /api/research/recorder/days`: the pulled days and whether each verifies.
- `GET /api/research/recorder/{spot|usdm}/{BTCUSDT|ETHUSDT}/footprint?start=…&end=…&timeframe=1h&row=10`: footprint aggregated exactly from the per-minute summaries.
  - `row` must be a multiple of 1 USDT (BTC) or 0.1 USDT (ETH).
  - A bar containing any GAP minute is GAP, with no rows.
- `GET /api/research/recorder/usdm/{BTCUSDT|ETHUSDT}/liquidations?start=…&end=…&timeframe=1h`: liquidations per side aggregated exactly from the per-minute summaries, labelled `completeness: LOWER_BOUND_1_PER_SECOND`. A bar containing any GAP minute is GAP. A day without liquidation files (v2) returns 404 `LIQUIDATIONS_NOT_SUMMARISED`.
- `GET /api/research/recorder/{market}/{symbol}/book?start=…&end=…&row=5&every=5`: 5 s book snapshots for the heatmap.
  - A coarser row is listed only when it lies wholly inside the covered range.
  - At most 4320 snapshots per request.

A day that is not pulled returns 404. A day whose files do not match their manifest returns 422. Nothing is filled or fetched.
