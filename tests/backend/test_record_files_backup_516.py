"""The nightly record files backup (#516). Every file and key here is SYNTHETIC."""

import base64
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from trading_platform_api.lineage import record_files_backup as backup
from trading_platform_api.lineage.archive_storage import (
    ArchiveStorageError,
    ClientSideEncryption,
)

NOW = datetime(2026, 12, 29, 17, 35, tzinfo=UTC)
KEY = ClientSideEncryption("synthetic", {"synthetic": b"s" * 32})
MARKS = "synthetic-reads"
OPTIONAL = {name for name, may in backup.RECORDS.items() if may} | {MARKS}


def no_wait(_: float) -> None:
    pass


@pytest.fixture
def place(tmp_path: Path):
    folders = {name: tmp_path / "live" / name for name in (*backup.RECORDS, MARKS)}
    texts = {
        "hand-paper-record/freeze.json": '{"synthetic": 1}\n',
        "hand-paper-record/runs.jsonl": '{"run": 1}\n',
        "hand-paper-record/um-futures/A_15m.csv": "synthetic\n",
        "vt-ema-paper-record/first-run.json": "{}\n",
        "fear-greed-own-record/desk-daily.jsonl": '{"value": 1}\n',
        f"{MARKS}/read.json": '{"began": true}\n',
    }
    for key, text in texts.items():
        path = tmp_path / "live" / key
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(text.encode())
    root = tmp_path / "backups"
    root.mkdir()
    return folders, root


def made(place, now=NOW, sleep=no_wait):
    folders, root = place
    key, found = backup.make(folders, OPTIONAL, root, KEY, now=now, sleep=sleep)
    return root.joinpath(*key.split("/")), found


def state(folder: Path) -> dict[str, tuple[bytes, int]]:
    return {
        str(p): (p.read_bytes(), p.stat().st_mtime_ns)
        for p in folder.rglob("*")
        if p.is_file()
    }


def test_make_check_and_open_leave_the_originals_alone(place, tmp_path: Path):
    before = state(tmp_path / "live")
    path, found = made(place)
    assert path.relative_to(place[1]).as_posix() == (
        "record-files/2026/12/29/records-20261229T173500Z.zip"
    )
    assert found.warnings == []  # the notes folder may still be absent
    assert found.states["hand-paper-marks"] == "NOT_THERE"
    assert b"synthetic\n" not in path.read_bytes()  # encrypted
    one = backup.read_backup(path, KEY)
    target = tmp_path / "opened"
    assert backup.open_into(one, target, []) == len(before) == 6
    assert {
        p.relative_to(target).as_posix(): p.read_bytes()
        for p in target.rglob("*")
        if p.is_file()
    } == one.files
    assert state(tmp_path / "live") == before
    said = backup.compare_with_originals(one, place[0])
    assert all(line.endswith(": same") for line in said)
    with pytest.raises(backup.RecordFilesError, match="new or empty"):
        backup.open_into(one, target, [])


def test_a_changed_byte_a_wrong_key_or_another_name_is_refused(place, tmp_path: Path):
    path, _ = made(place)
    whole = path.read_bytes()
    other = ClientSideEncryption("synthetic", {"synthetic": b"x" * 32})
    with pytest.raises(ArchiveStorageError):
        backup.read_backup(path, other)
    renamed = tmp_path / "records (1).zip"
    renamed.write_bytes(whole)
    with pytest.raises(backup.RecordFilesError, match="--name"):
        backup.read_backup(renamed, KEY)
    assert backup.read_backup(renamed, KEY, path.name).files
    renamed.write_bytes(whole[:-20] + bytes([whole[-20] ^ 1]) + whole[-19:])
    with pytest.raises(ArchiveStorageError):
        backup.read_backup(renamed, KEY, path.name)


def test_a_file_being_written_is_waited_for(place):
    log = place[0]["hand-paper-record"] / "runs.jsonl"
    log.write_bytes(b'{"run": 1}\n{"ru')

    def finish(_: float) -> None:
        log.write_bytes(b'{"run": 1}\n{"run": 2}\n')

    path, found = made(place, sleep=finish)
    assert not found.warnings
    one = backup.read_backup(path, KEY)
    assert one.files["hand-paper-record/runs.jsonl"].endswith(b'{"run": 2}\n')


def test_a_file_that_never_settles_or_opens_is_named_and_the_rest_saved(
    place, monkeypatch
):
    log = place[0]["hand-paper-record"] / "runs.jsonl"
    log.write_bytes(b'{"run": 1}\n{"ru')
    real = Path.read_bytes

    def locked(path: Path) -> bytes:
        if path.name == "first-run.json":
            raise PermissionError("synthetic lock")
        return real(path)

    monkeypatch.setattr(Path, "read_bytes", locked)
    path, found = made(place)
    assert found.warnings == [
        "hand-paper-record/runs.jsonl: saved while something was writing to it",
        "vt-ema-paper-record/first-run.json: NOT SAVED (PermissionError)",
    ]
    one = backup.read_backup(path, KEY)
    assert one.unsteady == {"hand-paper-record/runs.jsonl"}
    assert len(one.files) == 5
    # The half line of last night is no reason for a warning tonight.
    monkeypatch.undo()
    log.write_bytes(b'{"run": 1}\n{"run": 2}\n')
    assert made(place, NOW + timedelta(days=1))[1].warnings == []


def test_what_disappears_or_loses_old_lines_is_named(place):
    folders, _ = place
    made(place)
    log = folders["fear-greed-own-record"] / "desk-daily.jsonl"
    log.write_bytes(log.read_bytes() + b'{"value": 2}\n')
    assert made(place, NOW + timedelta(days=1))[1].warnings == []  # it only grew
    log.write_bytes(b'{"value": 2}\n')
    (folders[MARKS] / "read.json").unlink()
    folders[MARKS].rmdir()
    gone = f"{MARKS}/read.json: was saved before and is not there now"
    assert made(place, NOW + timedelta(days=2))[1].warnings == [
        gone,
        "fear-greed-own-record/desk-daily.jsonl: older lines are gone or changed",
    ]
    assert made(place, NOW + timedelta(days=3))[1].warnings == [gone]  # every night
    folders, root = place
    accepted = {"now": NOW + timedelta(days=4), "accept_missing": True}
    assert not backup.make(folders, OPTIONAL, root, KEY, **accepted)[1].warnings
    assert made(place, NOW + timedelta(days=5))[1].warnings == []


def test_a_folder_a_day_is_saved_for_three_nights_and_then_only_watched(place):
    folders, _ = place
    folder = folders["order-flow-paper-v1"]
    (folder / "live").mkdir(parents=True)
    (folder / "live" / "2027-02-01.jsonl").write_bytes(b'{"kind": "start"}\n')

    def keys(found) -> list[str]:
        return [k.split("/", 1)[1] for k in found.files if k.startswith("order-flow")]

    for night in range(1, 6):
        day = folder / "check" / f"2027-02-0{night}"
        day.mkdir(parents=True)
        (day / "rows.jsonl").write_bytes(b'{"synthetic": 1}\n')
        found = made(place, NOW + timedelta(days=night))[1]
        assert found.warnings == []
        days = [f"check/2027-02-0{n}/rows.jsonl" for n in range(1, night + 1)][-3:]
        assert keys(found) == [*days, "live/2027-02-01.jsonl"]
    (folder / "check" / "2027-02-01" / "rows.jsonl").unlink()  # an old one, watched
    assert made(place, NOW + timedelta(days=6))[1].warnings == [
        "order-flow-paper-v1/check/2027-02-01/rows.jsonl: was saved before and is not"
        " there now"
    ]


def test_a_wrong_folder_is_never_a_quiet_success(place, monkeypatch, tmp_path: Path):
    folders, root = place
    wrong = folders | {"hand-paper-record": tmp_path / "typo"}
    assert made((wrong, root))[1].warnings == [
        "hand-paper-record: the folder is not there"
    ]
    nothing = {name: tmp_path / "typo" for name in folders}
    with pytest.raises(backup.RecordFilesError, match="Nothing was made"):
        made((nothing, tmp_path / "other"))
    monkeypatch.setattr(backup, "LIMIT_BYTES", 20)
    with pytest.raises(backup.RecordFilesError, match="probably wrong"):
        made(place, NOW + timedelta(days=1))
    assert len(list(root.rglob("*.zip"))) == 1


def test_an_empty_record_folder_is_named_but_empty_notes_and_marks_are_not(place):
    folders, _ = place
    for name in ("vt-ema-paper-record", "fear-greed-own-record", MARKS):
        for path in folders[name].iterdir():
            path.unlink()
    folders["hand-paper-marks"].mkdir()
    assert made(place)[1].warnings == [
        "vt-ema-paper-record: no record file is in the folder",
        "fear-greed-own-record: no record file is in the folder",
    ]


def test_a_damaged_last_file_does_not_hide_what_is_missing(place):
    made(place)
    newest, _ = made(place, NOW + timedelta(days=1))
    newest.write_bytes(newest.read_bytes()[:-1])
    (place[0][MARKS] / "read.json").unlink()
    gone = f"{MARKS}/read.json: was saved before and is not there now"
    damaged = f"{newest.name}: this record file cannot be opened"
    assert made(place, NOW + timedelta(days=2))[1].warnings == [damaged, gone]
    assert made(place, NOW + timedelta(days=3))[1].warnings == [gone]
    for path in place[1].rglob("*.zip"):
        path.write_bytes(b"synthetic damage")
    said = made(place, NOW + timedelta(days=4))[1].warnings
    assert len(said) == 5 and "nothing to compare with" in said[-1]


def test_links_secrets_and_unfinished_files_stay_out(place, tmp_path: Path):
    folder = place[0]["hand-paper-record"]
    for name in (".env", "backup.env", "server.key", "freeze.json.part"):
        (folder / name).write_text("SYNTHETIC-SECRET")
    (tmp_path / "outside.json").write_text("{}")
    (folder / "link.json").symlink_to(tmp_path / "outside.json")
    path, found = made(place)
    assert len(found.warnings) == 4
    assert len(backup.read_backup(path, KEY).files) == 6


def test_open_refuses_places_near_the_originals(place, tmp_path: Path):
    one = backup.read_backup(made(place)[0], KEY)
    marks = place[0][MARKS]
    for target in (
        marks / "new",
        marks.parent,
        tmp_path / "x" / "hand-paper-record" / "new",
    ):
        with pytest.raises(backup.RecordFilesError, match="too near"):
            backup.open_into(one, target, [marks])
    assert not backup._safe("a/../../b") and not backup._safe("a/c:/b")


def test_the_command_uses_the_backup_settings_and_names_no_folder(
    place, tmp_path: Path, monkeypatch, capsys
):
    folders, root = place
    monkeypatch.setattr(backup, "marks_folders", lambda: {MARKS: folders[MARKS]})
    monkeypatch.setattr(backup.settings, "_validate_protected_file", lambda path: None)
    keys = json.dumps({"synthetic": base64.b64encode(b"s" * 32).decode()})
    values = dict.fromkeys(backup.settings._REQUIRED_ENV_KEYS, "synthetic") | {
        "TRADING_PLATFORM_LOCAL_BACKUP_ROOT": str(root),
        "TRADING_PLATFORM_LOCAL_ENCRYPTION_ACTIVE_KEY_ID": "synthetic",
        "TRADING_PLATFORM_LOCAL_ENCRYPTION_KEYS_JSON": f"'{keys}'",
    }
    config = tmp_path / "backup.env"
    config.write_text("".join(f"{k}={v}\n" for k, v in values.items()))
    options = [f"--{name}={folders[name]}" for name in backup.RECORDS]
    base = ["--config", str(config)]
    assert backup.main([*base, "make", *options]) == 0
    [path] = root.rglob("records-*.zip")
    assert backup.main([*base, "check", str(path), "--compare", *options]) == 0
    assert backup.main([*base, "open", str(path), "--to", str(tmp_path / "new")]) == 0
    assert backup.main([*base, "open", str(path), "--to", str(root / "new")]) == 2
    options[0] = f"--hand-paper-record={tmp_path / 'typo'}"
    assert backup.main([*base, "check", str(path), "--compare", *options]) == 3
    assert backup.main([*base, "check", str(tmp_path / "records-none.zip")]) == 2
    said = capsys.readouterr()
    assert "Record files verified: key=record-files/" in said.out
    assert "hand-paper-marks: not there" in said.out
    assert str(tmp_path) not in said.out + said.err


def test_a_record_in_its_own_checkout_is_saved_once_it_is_named(
    place, tmp_path: Path, monkeypatch, capsys
):
    folders, root = place
    name = "t1-10-against-30-paper"
    monkeypatch.setattr(backup, "marks_folders", lambda: {MARKS: folders[MARKS]})
    monkeypatch.setattr(backup, "load_settings", lambda config: (root, KEY))
    options = ["--config", "x", "make"]
    options += [f"--{one}={folders[one]}" for one in backup.RECORDS]
    assert backup.main(options) == 0  # the nightly job as it is today
    assert name not in capsys.readouterr().out
    for path in root.rglob("records-*.zip"):
        path.unlink()
    own = tmp_path / "another checkout" / name
    (own / "runs").mkdir(parents=True)
    for part in ("freeze.json", "start.json", "status.json", "runs/000000.json.gz"):
        (own / part).write_bytes(b"synthetic\n")
    (own / "record.lock").write_bytes(b"")
    assert backup.main([*options, f"--{name}={own}"]) == 0
    said = capsys.readouterr().out
    assert f"{name}: 4 file(s)" in said and str(tmp_path) not in said
    [path] = root.rglob("records-*.zip")
    saved = backup.read_backup(path, KEY).files
    assert f"{name}/runs/000000.json.gz" in saved and f"{name}/record.lock" not in saved
    path.unlink()
    assert backup.main([*options, f"--{name}={tmp_path / 'typo'}"]) == 3


def test_the_marks_folders_are_those_of_the_three_programs():
    folders = backup.marks_folders()
    assert len(folders) == 3
    assert all(path.parent == Path.home() for path in folders.values())
