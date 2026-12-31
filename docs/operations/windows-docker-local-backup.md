# Windows backup and restore through Docker Desktop

This procedure runs the existing Issue #47 encrypted backup CLI in a
short-lived Linux container sharing the selected PostgreSQL container's
network namespace. It does not publish PostgreSQL, start the application, run
migrations, or access an exchange/provider. The host configuration is external
to the repository and is checked before Docker is invoked.

## Use disposable data first

Run and review the isolated Product CI acceptance test from the repository
root:

```powershell
.venv\Scripts\python.exe tests/docker/test_local_stack.py
```

The test creates its own uniquely named `spot-test-*` Compose project, source
database, PostgreSQL volume, encryption key, and restore database. It exercises
encrypted backup publication, full readback verification, and restoration of a
known probe row, then removes only the owned disposable project. It compares
the retained `spot-research` container, network, and volume identities before
and after. The test never reads repository `.env` and must not be pointed at
`spot-research`.

## Prepare operator configuration

Only use this section for an explicitly authorized operator backup or restore.
The implementation PR and disposable acceptance test do not authorize an
operation on retained research data.

1. Create an external configuration directory, separate from the repository,
   the archive root, and the encrypted backup root. The archive root must be
   the one already used by the selected database. The two data roots must
   already exist and must not contain one another.
2. Create a dedicated `backup.env` with exactly these settings:

   - `DATABASE_URL`: `postgresql+asyncpg://USER:PERCENT_ENCODED_PASSWORD@127.0.0.1:5432/DATABASE`. # pragma: allowlist secret
     The URL must identify the selected Compose database. Use a URL-encoded
     password here; the corresponding libpq service uses its raw password.
   - `TRADING_PLATFORM_LOCAL_ARCHIVE_ROOT`: existing archive root.
   - `TRADING_PLATFORM_LOCAL_BACKUP_ROOT`: separate existing bundle directory.
   - `TRADING_PLATFORM_LOCAL_ENCRYPTION_ACTIVE_KEY_ID`: selected key ID.
   - `TRADING_PLATFORM_LOCAL_ENCRYPTION_KEYS_JSON`: JSON keyring with
     base64-encoded 32-byte AES keys. Obtain and retain keys through the
     operator's approved secret-management process.
   - `TRADING_PLATFORM_PG_SERVICE_FILE`: external `pg_service.conf` path.
   - `TRADING_PLATFORM_PG_DUMP_SERVICE`: source section name.
   - `TRADING_PLATFORM_PG_RESTORE_SERVICE`: optional for backup; required for
     restore and must name an empty `trading_restore_*` database.

   Illustrative template (replace every angle-bracket value; this is not a
   ready-to-run configuration):

   ```dotenv
   DATABASE_URL=postgresql+asyncpg://<user>:<url-encoded-password>@127.0.0.1:5432/<source-database> # pragma: allowlist secret
   TRADING_PLATFORM_LOCAL_ARCHIVE_ROOT="C:/private/trading/archive"
   TRADING_PLATFORM_LOCAL_BACKUP_ROOT="C:/private/trading/backups"
   TRADING_PLATFORM_LOCAL_ENCRYPTION_ACTIVE_KEY_ID=<key-id>
   TRADING_PLATFORM_LOCAL_ENCRYPTION_KEYS_JSON={"<key-id>":"<base64-32-byte-key>"}
   TRADING_PLATFORM_PG_SERVICE_FILE="C:/private/trading/pg_service.conf"
   TRADING_PLATFORM_PG_DUMP_SERVICE=source
   TRADING_PLATFORM_PG_RESTORE_SERVICE=trading_restore_local
   ```

   The restore service setting may be omitted until a restore drill. Do not
   keep the illustrative placeholders in the real file. Do not copy application
   `.env` settings into this dedicated file.

3. Put only the configured source and, when needed, restore sections in
   `pg_service.conf`. Each section must specify `host=127.0.0.1`, `port=5432`,
   the exact database and user, and the matching password. Do not put a
   password-bearing connection string in a command.
4. Protect both files with Windows ACLs. They must be regular non-reparse
   files owned by the current user. Allow only the current user, SYSTEM, and
   Administrators; do not grant access to Users, Everyone, or inherited broad
   principals. The runner checks this before reading the files and fails
   closed if the ACL check cannot run. Store encryption keys outside the repo
   and retain every key needed by existing bundles.

   Each ACL protection or verification process has a 60-second deadline to
   allow Windows PowerShell cold startup. Timeout, launch failure, or a rejected
   ACL still stops the operation without retry; Docker preflight retains its
   separate 10-second deadline.

   To replace inherited access with only the allowed principals on each file,
   run this PowerShell snippet after creating the files (it prints no file
   contents or secret values). Each SID is passed as a `SecurityIdentifier`, not
   as a string: Windows PowerShell 5.1 reads a plain string as an account name
   and fails with `IdentityNotMappedException`.

   ```powershell
   $currentSid = [Security.Principal.WindowsIdentity]::GetCurrent().User.Value
   foreach ($file in @($configPath, $servicePath)) {
       $acl = Get-Acl -LiteralPath $file
       $acl.SetAccessRuleProtection($true, $false)
       foreach ($rule in @($acl.Access)) {
           [void]$acl.RemoveAccessRuleSpecific($rule)
       }
       foreach ($sid in @($currentSid, 'S-1-5-18', 'S-1-5-32-544')) {
           $rule = [Security.AccessControl.FileSystemAccessRule]::new(
               [System.Security.Principal.SecurityIdentifier]::new($sid),
               [Security.AccessControl.FileSystemRights]::FullControl,
               [Security.AccessControl.AccessControlType]::Allow
           )
           [void]$acl.AddAccessRule($rule)
       }
       Set-Acl -LiteralPath $file -AclObject $acl
   }
   ```

   Set `$configPath` and `$servicePath` in the same PowerShell session to the
   two exact file paths. The runner independently verifies ownership and ACLs
   before use; do not continue if it rejects either file.
5. Verify the source database name/user against the selected Compose service
   and confirm its PostgreSQL data volume is the expected project volume. The
   runner checks the project/service labels, health, private port boundary,
   volume name, database, user, and expected network before it starts a worker.
   It rejects remote Docker contexts and requires an explicit project name.

The host runner reads the config and service file into memory, passes a
temporary restricted worker environment by file path, and mounts the service
file read-only. The worker stages it in a private Linux temporary directory
with mode `0600`. On POSIX hosts the worker uses the caller's numeric user and
group IDs so created bundles remain operator-owned. On Windows it runs as root
inside the isolated Linux container because Docker Desktop bind mounts use the
Windows user's ACLs; Linux capabilities are dropped and privilege escalation
is disabled. This does not grant Windows Administrator access. The worker is
removed after completion. Secrets are not printed in command arguments or
output; Docker daemon administrators remain trusted as described by ADR-0009
and ADR-0013.

## Explicit operator commands

From the repository root, back up a selected project:

```powershell
# If the repository's Python environment has not installed the project yet:
.venv\Scripts\python.exe -m pip install -e .

.venv\Scripts\python.exe -m trading_platform_api.lineage.docker_local_backup `
  --project <exact-compose-project> `
  --config <external-protected-backup.env> `
  --confirm-retained-project <exact-compose-project> `
  backup
```

`--confirm-retained-project spot-research` is required for every operation on
`spot-research`, the backup included. Omit it for a disposable `spot-test-*` project.

The command builds the dedicated worker image, runs only against the selected
healthy PostgreSQL container, and prints the verified bundle key and digest.
Accept a backup only when the command succeeds. Preserve the resulting bundle
and its decryption keys.

For an operator restore drill, choose a previously absent database name that
starts with `trading_restore_` and add its matching protected libpq service
section. Do not create the database yourself. Set
`TRADING_PLATFORM_PG_RESTORE_SERVICE` in the config, then run the lifecycle
command against a bundle that the preceding backup command reported verified:

```powershell
.venv\Scripts\python.exe -m trading_platform_api.lineage.docker_local_backup `
  --project <exact-compose-project> `
  --config <external-protected-backup.env> `
  --confirm-retained-project <exact-compose-project> `
  restore-drill <verified-bundle-key>
```

Omit `--confirm-retained-project` for a disposable `spot-test-*` project. For
`spot-research`, the exact repeated project value is mandatory and constitutes
only target confirmation; separate owner authorization is still required.

The drill validates the selected healthy, unpublished PostgreSQL service and
requires the target to be absent and different from the source. It creates the
target, records an invocation-specific database comment, verifies the complete
encrypted bundle and referenced archive objects, restores the dump, checks the
restored documents, and compares the journal, outcome and signal records with
the source row by row (see
[what a passing drill proves](issue-47-backup-bundle.md#restore-drill)). It
only reads the source. It then rechecks the ownership comment and drops only
that database. The bundle and encryption key remain in place.

If the target already exists, the command refuses it without modification. If
restore or lineage verification fails, cleanup still runs. If the ownership
comment cannot be proven or dropping the target fails, cleanup fails closed and
reports the exact remaining `trading_restore_*` database; inspect that database
before any later operator action and never substitute a broad cleanup command.
The one-shot worker is removed through its independently labelled cleanup path.
The runner never invokes migrations or the `prune-hot` command.

## Record files backup

Some records are files, not database rows, so the backup above does not hold them:
the two paper records, our own Fear & Greed record, the owner's notes on paper trades
and the marks of the one-time reads. `record_files_backup` puts them into one small
file a night, encrypted with the same key and the same `backup.env`. It needs neither
Docker nor the database, and it only reads the records.

```powershell
$records = @(
  "--hand-paper-record", "<folder>", "--vt-ema-paper-record", "<folder>",
  "--fear-greed-own-record", "<folder>", "--hand-paper-marks", "<folder>")
.venv\Scripts\python.exe -m trading_platform_api.lineage.record_files_backup `
  --config <external backup.env> make @records
```

It writes `record-files/YYYY/MM/DD/records-<UTC time>Z.zip` under the backup root, whole
or not at all, and reads it back before it says `Record files verified`. The folders of
the one-time marks are found by the program.

| Exit | Meaning | In the nightly log |
|---|---|---|
| 0 | Good | `status=OK exit=0` |
| 3 | A file was made and must be copied too, but a `WARNING` line needs a look | `status=WARNING exit=3` |
| 2 | Nothing was made | `status=FAILED exit=2` |

- **Warnings:** a record's folder is not there (the notes and the marks may be absent
  until they first exist), the folder of a paper record or of the Fear & Greed record is
  empty, a file saved before is gone, a `.jsonl` log lost older lines, an earlier record
  file cannot be opened (the newest one that opens is then used to compare),
  a file could not be read or was still being written after five tries, or a link or a
  file that may hold a secret was left out.
- **Live order-flow paper record** (`order-flow-paper-v1`): add
  `"--order-flow-paper-v1", "<folder>"` to `$records` once its folder exists. Until then
  the nightly step runs without it. Its log, day files and tables are saved every night.
  The daily check's folder of one day (`check/YYYY-MM-DD`) never changes, so only the
  three newest are in a file: each day stands in several nights' files.
- **A missing file is named every night.** If it is meant to be gone, run `make` once by
  hand with `--accept-missing`.
- **The record `t1-10-against-30-paper-v1`** runs from a checkout of its own. Once it is
  frozen, add `"--t1-10-against-30-paper", "<its folder>"` to `$records`. The nightly
  command works without it too, but then the record is not saved. Once named, its folder
  must be there. `record.lock` is left out.
- **Its own log:** never write these lines into the database backup's log. The daily
  check reads them with `--records-log` and reports the two backups apart.
- **Nothing is deleted** by the command, neither records nor older files.

**Check or open one file**, for example one downloaded again from the cloud copy:

```powershell
.venv\Scripts\python.exe -m trading_platform_api.lineage.record_files_backup `
  --config <external backup.env> check <file> --compare @records
.venv\Scripts\python.exe -m trading_platform_api.lineage.record_files_backup `
  --config <external backup.env> open <file> --to <new empty folder>
```

`check` writes nothing. `--compare` also says for each file whether the original is the
same now. `open` refuses a folder that holds anything or lies near the originals. The
encryption is tied to the file's name: if a download was renamed, add
`--name records-<UTC time>Z.zip`.

**Putting a record back** is a separate step that needs the owner's yes. Add a mark of a
one-time read only when it is missing. Never replace one with an older copy: a read that
has happened could then look as if it had not.

## Retained data boundary

Do not use the operator commands on `spot-research` as part of routine testing
or post-merge verification. A retained-data operation requires separate,
explicit owner authorization after the disposable test passes and the exact
backup source, archive root, encryption keys, and restore target have been
verified. This issue does not authorize migration `0008`, backup/restore of
retained data, source deletion, project teardown, or volume replacement.
