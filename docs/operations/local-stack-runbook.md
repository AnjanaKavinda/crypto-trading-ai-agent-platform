# Local stack runbook

Day-to-day operation of the Spot and Futures research stack on your Windows PC
(Compose project `spot-research`, desk at `http://127.0.0.1:5173`). Research only:
live trading is off, there are no exchange keys and nothing here places an order.

Run every command in PowerShell from the main repository folder. First-time setup
is in the [README](../../README.md#run-the-implemented-spot-research-application-locally).

## Never do these

- `docker compose down -v`, `docker volume rm` or `docker volume prune`: they
  **permanently delete the research database**, decisions included.
- Put an exchange API key in `.env`, or share `.env`, `docker compose config` output
  or container environment listings. They hold local passwords.
- Repeat a failing command again and again, or edit database rows to clear an error.
  A refusal is the system failing closed: read the reason first.

## Start, stop, check

```powershell
docker compose up -d --wait        # start (also after a PC restart)
docker compose ps --all            # api, web, postgres healthy; migrate Exited (0)
docker compose stop                # stop, keeps everything
```

Is it working? This reads status only:

```powershell
$desk = "http://127.0.0.1:5173/api"
$s = Invoke-RestMethod "$desk/research/signal-engine/schedule"
$s | Select-Object enabled, reason, status, status_reason, next_due_close
$s.last_run | Select-Object status, kind, candle_close_time
$s.gaps | Select-Object -First 5
$s.spot_data_refresh.items | Where-Object stale | Select-Object instrument_id, timeframe, stale_reason
(Invoke-RestMethod "$desk/research/practice-signals?limit=1").engine | Select-Object status, disabled_reason, last_run
(Invoke-RestMethod "$desk/research/readiness").database
```

Healthy means: scheduler `RUNNING`, last run `OK`, no new gap, no stale pair and
practice engine `RUNNING`. The run log and gaps start empty after each API start.
For a minute or two after a start, `NOT_REFRESHED_SINCE_API_START` is normal.

## Each day

```powershell
.venv\Scripts\python -m trading_platform_api.research daily-check
```

- It refreshes the data, checks it, runs the signal engine and writes
  `research-output\daily-check-<UTC date>.md`. **READY** means nothing to do.
  **PROBLEM** names the failed line; use the table below.
- Nothing in this repository schedules it on the PC. Run it by hand.
- If the desk shows a research signal from a strategy at FORWARD_TESTING or better,
  use "Record my decision" to follow or skip it, linked to that signal, **before** its
  outcome is known. Otherwise there is nothing
  to record: NO_TRADE is the platform's answer.

## Back up

There are two kinds. Take one at least weekly and always before an update that adds a
migration. Keep a copy on another drive or machine: a backup on the same disk does
not survive that disk.

**Encrypted backup with a restore drill** (preferred; needs the one-time key setup in
[Windows backup and restore](windows-docker-local-backup.md#prepare-operator-configuration)).
The stack stays up:

```powershell
.venv\Scripts\python.exe -m trading_platform_api.lineage.docker_local_backup `
  --project spot-research --config <external backup.env> `
  --confirm-retained-project spot-research backup
.venv\Scripts\python.exe -m trading_platform_api.lineage.docker_local_backup `
  --project spot-research --config <external backup.env> `
  --confirm-retained-project spot-research restore-drill <key printed by backup>
```

The drill restores into a separate temporary database, compares every decision,
outcome and signal with the original, and removes only that temporary database. Right
after a backup expect `owner_records_not_in_backup=0`. A backup over 1 GiB is refused
and nothing is published; use the volume archive then. The backup is compressed: on
synthetic data it was 7 to 9 times smaller than the database size.

**Volume archive** (no setup, not encrypted, the stack must be stopped):

```powershell
$name = "spot-research_research-data-$(Get-Date -Format yyyy-MM-dd-HHmm).tgz"
$to = "D:\research-backups"
docker compose stop
docker run --rm -v spot-research_research-data:/from:ro -v "${to}:/to" `
  postgres:16-alpine tar czf "/to/$name" -C /from .
tar -tzf "$to\$name" | Select-String "PG_VERSION$" | Select-Object -First 1
Get-FileHash "$to\$name" -Algorithm SHA256
docker compose up -d --wait
```

Accept it only if `PG_VERSION` is listed. Note the size and hash with it.

The small record files (paper records, our Fear & Greed record, the owner's notes, the
marks of the one-time reads) have
[a nightly file of their own](windows-docker-local-backup.md#record-files-backup).
Neither kind includes `.env`, the encryption keys, `research-data\` or
`research-output\`. Keep the keys and a private copy of `.env` separately: without
the key an encrypted backup cannot be opened.

## Thin out old 15m and 1h snapshots

The desk stores a new 501-candle snapshot per pair after every 15m and 1h close:
about 600 and 200 MB a day. This command removes the old ones nothing uses. Nothing
runs it for you. Start with the dry run, which only reads:

```powershell
docker compose exec api python -m trading_platform_api.lineage.snapshot_retention
```

**The rule:** a 15m or 1h Spot snapshot goes only if it is older than 14 days, is not
the last one of its UTC day for that pair and timeframe, and nothing refers to it: no
decision, outcome, verdict, signal, practice signal or any other stored record. When a
reference is unclear the snapshot stays. Candles, and every 4h and 1d snapshot, are
never removed. The table counts each snapshot under the first reason that keeps it.

To remove what the dry run listed:

1. Take an encrypted backup and pass its drill (above), or a volume archive.
2. Choose a moment more than 10 minutes away from a 4h close. Refreshes and
   decisions wait while it runs; on synthetic data, 3,000 snapshots took 8 seconds.
3. Run:

   ```powershell
   docker compose exec api python -m trading_platform_api.lineage.snapshot_retention `
     --delete --confirm-retained-project spot-research
   ```

4. Take a new backup and pass its drill.

It is one transaction: `REFUSED` means nothing changed. Removed snapshots cannot be
brought back except from a backup. Afterwards the next backup is smaller, but the
database size does not drop: PostgreSQL keeps the freed space and reuses it.

## Update to the latest dev

Avoid the half hour after a 4h close (05:30, 09:30, 13:30, 17:30, 21:30 and 01:30 in
Colombo), so no signal run is interrupted.

```powershell
$before = git rev-parse HEAD
git status --short                 # must be empty; if not, stop and ask
git pull --ff-only origin dev
git diff --name-only $before HEAD -- apps/api/migrations/versions
```

1. If the last command lists a file, the update changes the database: **back up first**.
2. `docker compose up -d --build --wait`
3. Run the status commands above, then reload the desk with Ctrl+F5.

**Going back:** possible only when that last command listed nothing. Check out the
commit in `$before` and repeat step 2. After a migration, older code refuses to start
(`Can't locate revision`). Do not force it; a corrected version is the way forward.

## When something is wrong

Look at the reason first:

```powershell
docker compose ps --all
docker compose logs --since 30m api web migrate postgres
```

API application log lines are one JSON object each: read `level`, `event` and `details`.

| You see | Meaning | Do |
|---|---|---|
| Desk does not open | Docker Desktop is not running, or a service is unhealthy | Start Docker Desktop, then `docker compose up -d --wait` |
| `migrate` did not exit 0 | Database change failed; the API stays down on purpose | Keep the log. Do not retry with other code or touch the volume. Ask |
| Password error from postgres after editing `.env` | `.env` no longer matches the existing database | Put the original values back |
| No Telegram daily summary | PC, Docker or the API was down | Start the stack, then read the status. The missed summary then arrives marked "late". Missed closes stay recorded as gaps |
| `STALLED`, or `MISSED_CLOSE` gaps | The PC slept or the API was stopped | Nothing to repair: a missed close is never run late. If still `STALLED` after 15 minutes, `docker compose restart api` |
| `COLLECTION_NOT_ENABLED` | The Spot opt-in or a review reference is missing in `.env` | Restore those settings, then `docker compose up -d` |
| `RATE_LIMITED`, `PROVIDER_…`, `TIMED_OUT` | Binance is limiting, unreachable or slow | Wait; retries are automatic. Do not refresh by hand in a loop |
| Data marked stale or not `VALID` | The desk is refusing to treat old or bad data as current | Do not decide on it. Check the reason, then run the daily check |
| `SIGNALS_EVIDENCE_INVALID` or `SPOT_SNAPSHOT_PROVENANCE_INVALID` | A stored record failed its integrity check | Stop recording, keep the database as it is, take a volume archive, ask |
| Disk filling up | Database growth (about 215 MB a day) or research downloads | Check `readiness` database size, then [thin out old snapshots](#thin-out-old-15m-and-1h-snapshots). Never delete from the database or the volume in any other way |
| Recorder pull or archive PROBLEM | Server unreachable, or a file failed its check | See the [recorder runbook](of5-public-recorder-runbook.md) |
| A password, token or key was exposed | Treat it as compromised | Telegram: `/revoke` in @BotFather, then update `.env`. Proxy secret: new value, then `docker compose up -d --force-recreate` |

**Database lost or damaged.** Stop the stack and keep the volume and every backup
untouched. The restore drill proves that a backup can be read back, but replacing the
retained database from one has **not been rehearsed**, so do not improvise it. Ask for
it to be done step by step with the newest verified backup.

## Spot operational checkpoint (E9)

One pass over the whole Spot path on the real stack. It shows **platform readiness**
only. It says nothing about whether a strategy has an edge or about your results.

| # | Check | Passes when |
|---|---|---|
| 1 | Real provider to database | Daily check is READY for all five pairs at 4h and 1d |
| 2 | Database to desk | For each pair, the chart's last closed 4h candle has the same time and close as Binance's own chart, and the as-of time is current |
| 3 | Scheduler, unattended | Over 24 hours without a restart: every 4h and 1d run `OK`, no gap, no stale 15m or 1h pair at the end |
| 4 | Fails closed | With the network off for 30 minutes the desk marks data stale with a reason and shows nothing stale as current; it recovers by itself |
| 5 | Survives a restart | After `docker compose stop` and `up -d --wait`, earlier decisions and signals are unchanged |
| 6 | Backup | Encrypted backup verified, drill passed, `owner_records_not_in_backup=0` |
| 7 | Prospective measurement | Every BUY, SELL or EXIT signal at FORWARD_TESTING or better has a follow or skip decision linked to it before its outcome; "none so far" is a valid result, stated as such |

Check 4 causes missed or late data by design, so do it after check 3 and not across a
4h close. Check 6 uses the retained database and needs your go-ahead.

Post the result on #516 as `claude-note: spot-operational-checkpoint` with the commit,
the UTC start and end, and one line per check: PASS, FAIL or NOT RUN, with the value
seen. A check that was not run is never reported as a pass.
