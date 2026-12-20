# Issue #47 local backup operations

For the Windows/Docker Desktop one-shot worker and its protected external
configuration workflow, see
[Windows backup and restore through Docker Desktop](windows-docker-local-backup.md).

Phase 1 uses a local deployment and local filesystems. The backup directory
must be separate from the archive directory. This is a recovery copy on the
same machine, not off-device disaster recovery. Cloud storage, subscriptions,
and the ADR-0005 cloud-spend limits are deferred by ADR-0007.

## Configure

Install the API package in the environment used for the local PostgreSQL
instance. Set these values in an environment file outside the repository with
mode `0600`:

- `DATABASE_URL`: local PostgreSQL async URL for the source database.
- `TRADING_PLATFORM_LOCAL_ARCHIVE_ROOT`: local immutable archive root.
- `TRADING_PLATFORM_LOCAL_BACKUP_ROOT`: separate local backup root.
- `TRADING_PLATFORM_LOCAL_ENCRYPTION_ACTIVE_KEY_ID` and
  `TRADING_PLATFORM_LOCAL_ENCRYPTION_KEYS_JSON`: AES-256 keyring for backup
  encryption. Keep key material outside git and retain old key IDs while any
  bundles still use them.
- `TRADING_PLATFORM_PG_SERVICE_FILE`: path to a libpq service file with mode
  `0600`.
- `TRADING_PLATFORM_PG_DUMP_SERVICE`: libpq service name for the source
  database; its database name must match `DATABASE_URL` and its host must be
  loopback.

The command uses a libpq service name, never a password-bearing DSN in process
arguments. It rejects remote hosts and refuses overlapping archive and backup
roots.

## Run and schedule

Create one backup manually:

```sh
python -m trading_platform_api.lineage.local_backup_cli backup
```

It runs `pg_dump` in custom format, enumerates every archive object and
manifest referenced by `lineage_archive_members`, validates their database
digests, builds the bounded bundle, encrypts it with AES-GCM, writes it
immutably, then reads and verifies the full bundle. Any missing or corrupt
referenced object fails the run.

One bundle is bounded at 1 GiB and is built in memory: expect about seven
times the bundle size at peak (a 434 MB bundle used 3.2 GB). A larger database
fails the run and publishes nothing.

For a daily systemd user timer, copy the service and timer from
`scripts/systemd/` into `~/.config/systemd/user/`, adjust `WorkingDirectory`
and the Python environment path in the service, then run:

```sh
systemctl --user daemon-reload
systemctl --user enable --now trading-platform-local-backup.timer
systemctl --user list-timers trading-platform-local-backup.timer
```

Use `systemctl --user status trading-platform-local-backup.service` and
`journalctl --user -u trading-platform-local-backup.service` to inspect local
failures. Do not delete a prior backup until a later restore has been checked.

## Restore drill

On Windows/Docker Desktop, choose a previously absent database name beginning
with `trading_restore_`, add its loopback libpq service, and set
`TRADING_PLATFORM_PG_RESTORE_SERVICE`. Do not create or drop the database
manually. Use the documented Docker operator lifecycle:

```powershell
.venv\Scripts\python.exe -m trading_platform_api.lineage.docker_local_backup `
  --project <exact-compose-project> `
  --config <external-protected-backup.env> `
  --confirm-retained-project <exact-compose-project> `
  restore-drill daily/YYYY/MM/DD/backup-id.zip
```

For disposable `spot-test-*` projects, omit the retained-project confirmation.
The command requires an absent target, creates only that target, marks it with
the drill invocation identity, verifies the complete bundle before restoring,
checks the restored copy (below), and verifies the marker again before dropping
only the database it created. A pre-existing target is never overwritten or
dropped. The bundle and key remain retained.

What a passing drill proves:

- every restored lineage document matches its stored digest;
- one record of each kind decodes through `SqlAlchemyLineageStore`, and one
  quality report resolves with its whole snapshot (`resolved_c001`);
- every restored owner record is identical to the source's, row by row
  (`owner_records`): decisions, trade outcomes, imported verdicts, engine
  signals and outcomes, decision links, and practice signals, events and
  decisions.

`owner_records_not_in_backup` counts owner rows the source has and this backup
does not. Right after a backup it is 0; later it is what was recorded since. A
rising number means it is time for a new backup.

If verification fails, scoped cleanup is attempted. An ownership mismatch or
drop failure fails closed and reports the exact remaining disposable database;
do not use broad cleanup. The Windows lifecycle and recovery rules are detailed
in [Windows backup and restore through Docker Desktop](windows-docker-local-backup.md).

Product CI runs this flow against separate disposable local PostgreSQL source
and restore databases. It uses the actual encrypted backup and restore
commands, verifies restored C-001 archive resolution and retained lineage
references, and removes hot payloads only after the restore-side checks pass.
A passing Product CI run is reproducible drill evidence for this workflow;
operators should still perform a restore against their own local archive and
backup directories before using the manual source removal command.

The backup command and object-integrity unit tests do not replace a completed
restore drill. Automated hot-payload removal remains disabled. The manual
command below reruns the required backup, disposable restore, and
resolver/reference checks before each explicit source removal.

## Manually remove one eligible hot batch

Hot-payload removal is a one-time operator action. It is never run by the
daily backup timer. Configure both the local source settings and a separate,
empty `trading_restore_*` database/service as described above, then name the
exact immutable archive object key:

```sh
python -m trading_platform_api.lineage.local_backup_cli prune-hot \
  'spot-ohlcv/v1/date=YYYY-MM-DD/venue=.../instrument=.../<digest>.jsonl.gz' \
  --confirm
```

The command creates and verifies a fresh encrypted local backup, restores it
to the empty disposable target, and checks archive membership, the 90-day hot
window, cold digests, resolver results, and retained reference roots there.
Only after that transaction succeeds does it validate the same object and
membership against the source and remove the source hot rows in one database
transaction. If any check fails, that database transaction rolls back. The
source operation also requires the same member IDs as the validated restore.
The immutable lineage anchors, dependency edges, archive membership, and
append-only location events remain in place; `HOT_REMOVED` is recorded for
each removed payload. The disposable restore target is not created, dropped,
or automatically cleaned up by the command.

The command does not bypass the retained-analysis rule: if affected reference
roots cannot resolve exactly from the verified cold object, removal fails.
Keep the backup encryption key outside the repository. Local backup and
archive directories remain on one machine and do not protect against loss of
that machine.
