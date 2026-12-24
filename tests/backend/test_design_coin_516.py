"""The seventh design coin's volume medians (#516, rule 6).

Every file and volume here is SYNTHETIC and the public archive is a dictionary:
nothing is downloaded and no figure is real.
"""

from __future__ import annotations

import hashlib
import io
import json
import zipfile
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from trading_platform_api.research import design_coin as dc
from trading_platform_api.research.__main__ import _parser

COMMIT = "a" * 40
# The price fields are deliberately not numbers: reading one would fail.
PRICES = ["PRICE"] * 4


def row(day: date, volume: str, shift_ms: int = 0) -> str:
    at = (day - date(1970, 1, 1)).days * dc.DAY_MS + shift_ms
    rest = ["BASE", "CLOSE_TIME", volume, "COUNT", "TAKER", "TAKER", "0"]
    return ",".join([str(at), *PRICES, *rest])


def zipped(rows: list[str], header: bool) -> bytes:
    head = ["open_time,open,high,low,close,volume,close_time,quote_volume"]
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, "w") as archive:
        archive.writestr("x.csv", "\n".join((head if header else []) + rows) + "\n")
    return stream.getvalue()


def published(edit: Any = lambda coin, day, rows: rows) -> dict[str, bytes]:
    """A SYNTHETIC archive: coin n's volume is n x 1,000 + the day's number."""
    files: dict[str, bytes] = {}
    for n, coin in enumerate(dc.COINS, 1):
        for month in dc.MONTHS:
            day = date.fromisoformat(f"{month}-01")
            rows: list[str] = []
            while f"{day:%Y-%m}" == month:
                volume = str(n * 1000 + (day - dc.FIRST).days)
                rows += edit(coin, day, [row(day, volume)])
                day += timedelta(days=1)
            name = dc.file_name(coin, month)
            url = f"{dc.ARCHIVE}/{coin}/1d/{name}"
            files[url] = zipped(rows, header=month >= "2023")
            digest = hashlib.sha256(files[url]).hexdigest()
            files[f"{url}.CHECKSUM"] = f"{digest}  {name}\n".encode()
    return files


def test_window_and_files_are_the_rules() -> None:
    assert dc.DAYS == 1096 and len(set(dc.NAMES)) == 252
    assert (dc.MONTHS[0], dc.MONTHS[-1]) == ("2022-01", "2024-12")
    assert dc.MIN_VALID_DAYS == 1090


def test_fetch_then_measure(tmp_path: Path) -> None:
    files = published()
    asked: list[str] = []

    def fetch(url: str) -> bytes | None:
        asked.append(url)
        return files.get(url)

    manifest = dc.download(tmp_path / "new", fetch)
    assert len(manifest) == 252 and len(asked) == 504
    dc.download(tmp_path / "new", fetch)
    assert len(asked) == 504  # nothing is fetched twice
    report = dc.measure(tmp_path / "new", COMMIT)
    # 1,096 values from n x 1,000 up by one: the median is the middle two's mean.
    assert [c["median_daily_usdt_volume"] for c in report["coins"].values()] == [
        f"{n}547.5" for n in range(1, 8)
    ]
    assert all(
        c["days_used"] == 1096 and c["eligible"] for c in report["coins"].values()
    )
    assert report["tied_medians_2024"] == {}
    assert report["manifest_sha256"] == dc.manifest_sha256(manifest)
    digest, text = dc.write_pair(tmp_path / "out", dc.REPORT, report, dc.to_markdown)
    stored = (tmp_path / "out" / "design-coin-volume.json").read_bytes()
    assert hashlib.sha256(stored).hexdigest() == digest
    for part in (digest, COMMIT, report["manifest_sha256"], "| BCHUSDT | 7,547.5 |"):
        assert part in text
    assert str(tmp_path) not in text and str(tmp_path) not in stored.decode()
    assert "PRICE" not in text + json.dumps(report)


def test_missing_and_invalid_days_are_counted_never_filled(tmp_path: Path) -> None:
    lost = {dc.FIRST + timedelta(days=n) for n in range(7)}

    def edit(coin: str, day: date, rows: list[str]) -> list[str]:
        if coin == "ADAUSDT" and day in lost:
            return []
        if coin == "AVAXUSDT" and day in lost:
            return {
                1: rows * 2,  # duplicated
                2: [row(day, "NaN")],
                3: [row(day, "-1")],
                4: [row(day, "5", shift_ms=1)],  # off the daily grid
                5: [row(day, "")],
                6: [row(day, "0")],  # valid: nothing traded
            }.get(day.day, rows)
        return rows

    dc.download(tmp_path, published(edit).get)
    coins = dc.measure(tmp_path, COMMIT)["coins"]
    ada, avax = coins["ADAUSDT"], coins["AVAXUSDT"]
    assert (ada["days_used"], ada["days_missing"], ada["eligible"]) == (1089, 7, False)
    assert ada["median_daily_usdt_volume"] == "1551"
    assert (avax["days_used"], avax["days_missing"]) == (1091, 1)
    assert (ada["zero_volume_days"], avax["zero_volume_days"]) == (0, 1)
    assert (avax["days_invalid"], avax["stray_rows"], avax["eligible"]) == (4, 1, True)


def test_1090_days_is_enough_and_a_tie_shows_2024(tmp_path: Path) -> None:
    def edit(coin: str, day: date, rows: list[str]) -> list[str]:
        if coin == "LTCUSDT" and day < dc.FIRST + timedelta(days=6):
            return []
        if coin in ("DOTUSDT", "TRXUSDT"):
            late = "9" if coin == "TRXUSDT" and day.year == 2024 else "7"
            return [row(day, late if day.year == 2024 else "7")]
        return rows

    dc.download(tmp_path, published(edit).get)
    report = dc.measure(tmp_path, COMMIT)
    assert report["coins"]["LTCUSDT"]["days_used"] == 1090
    assert report["coins"]["LTCUSDT"]["eligible"]
    assert report["tied_medians_2024"] == {"DOTUSDT": "7", "TRXUSDT": "9"}


def test_it_fails_closed(tmp_path: Path) -> None:
    files = published()
    other = tmp_path / "other"
    other.mkdir()
    (other / "keep.txt").write_text("someone else's")
    with pytest.raises(dc.ReadOnlyError, match="other files"):
        dc.download(other, files.get)
    assert [p.name for p in other.iterdir()] == ["keep.txt"]

    name = dc.NAMES[0]
    url = f"{dc.ARCHIVE}/ADAUSDT/1d/{name}"
    with pytest.raises(dc.ReadOnlyError, match="CHECKSUM"):
        dc.download(tmp_path / "bad", {**files, url: b"changed"}.get)
    with pytest.raises(dc.ReadOnlyError, match="not in the public archive"):
        dc.download(tmp_path / "gone", {k: v for k, v in files.items() if k != url}.get)
    with pytest.raises(dc.ReadOnlyError, match="fetch first"):
        dc.measure(tmp_path / "bad", COMMIT)

    data = tmp_path / "data"
    dc.download(data, files.get)
    (data / name).write_bytes(b"changed")
    with pytest.raises(dc.ReadOnlyError, match="not the file"):
        dc.measure(data, COMMIT)


def test_the_valid_day_rule_stands_alone() -> None:
    assert dc.valid_volume(["12.5"]) == Decimal("12.5")
    assert dc.valid_volume(["0"]) == 0
    for bad in ([], ["1", "1"], ["x"], ["Infinity"], ["-0.1"]):
        assert dc.valid_volume(bad) is None


def test_the_command_hides_local_paths(
    tmp_path: Path, monkeypatch: Any, capsys: Any
) -> None:
    from trading_platform_api.research import provenance

    monkeypatch.setattr(provenance, "code_commit", lambda git: COMMIT)
    args = _parser().parse_args(["design-coin", "--stage", "measure"])
    assert (args.data, args.out) == (
        Path("research-data/design-coin-1d"),
        Path("research-output/design-coin"),
    )
    blocked = tmp_path / "file"
    blocked.write_text("")
    monkeypatch.setattr(dc, "measure", lambda data, commit: {"coins": {}})
    monkeypatch.setattr(dc, "to_markdown", lambda report, digest: "")
    given = SimpleNamespace(stage="measure", data=tmp_path, out=blocked)
    assert dc.run_command(given) == 2
    shown = capsys.readouterr()
    assert "refused" in shown.err and str(tmp_path) not in shown.err + shown.out
