"""The daily check's line on ``t1-10-against-30-paper-v1`` (#516). SYNTHETIC status files:
no real run, no result."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from trading_platform_api.research import broad_t1_paper_record as record
from trading_platform_api.research.daily_check import t1_paper_check

NOW = datetime(2027, 2, 3, 2, 10, tzinfo=UTC)  # 07:40 Colombo


def status(ran: datetime = NOW - timedelta(hours=23), **more: Any) -> dict[str, Any]:
    return {
        "record_id": record.STUDY,
        "label": record.LABEL,
        "status": "RECORDING",
        "ran_at": ran.isoformat().replace("+00:00", "Z"),
        "start": "2027-01-10T00:00:00Z",
        "end": "2029-01-10T00:00:00Z",
        "complete_to": "2027-02-02T00:00:00Z",
        "fetch_failed": [],
        "missing_rows": 0,
        "payments_not_verified": [],
        "archive_refused": {},
        "payment_list_failed": [],
        "changed_rows": 0,
        "coins_gone": [],
        "open_trades": {"10 days": 1, "30 days": 2},
        "safety_stop": None,
        "checking_days": ["2029-02-08"],
        "decided": None,
    } | more


def lay(folder: Path, **files: Any) -> Path:
    for name, what in files.items():
        (folder / f"{name}.json").write_text(json.dumps(what), encoding="utf-8")
    return folder


def test_the_records_own_line_is_shown_and_nothing_is_written(tmp_path: Path) -> None:
    lay(tmp_path, freeze={}, start={}, status=status())
    before = {p: (p.read_bytes(), p.stat().st_mtime_ns) for p in tmp_path.iterdir()}
    found = t1_paper_check(NOW, tmp_path)
    assert found.ready and found.name.startswith(record.STUDY)
    assert found.detail == record.line_of(status()).removeprefix(f"{record.STUDY}: ")
    assert "RECORDING" in found.detail and "2029-02-08" in found.detail
    after = {p: (p.read_bytes(), p.stat().st_mtime_ns) for p in tmp_path.iterdir()}
    assert after == before


def test_before_the_start_it_says_frozen_and_a_wrong_folder_is_a_problem(
    tmp_path: Path,
) -> None:
    assert not t1_paper_check(NOW, tmp_path / "typo").ready
    lay(tmp_path, freeze={})
    found = t1_paper_check(NOW, tmp_path)
    assert found.ready and found.detail == "frozen, not started"
    lay(tmp_path, start={})
    assert not t1_paper_check(NOW, tmp_path).ready


@pytest.mark.parametrize(
    ("made", "words"),
    [
        (status(NOW - timedelta(hours=47)), "last ran 47 hours ago"),
        (status(NOW + timedelta(hours=1)), "dated in the future"),
        (status(status="BEHIND", fetch_failed=["BTCUSDT"]), "holds it up"),
        (status(record_id="another"), "another record"),
        ({"record_id": record.STUDY}, "not readable"),
        ([], "not readable"),
    ],
)
def test_what_needs_a_look_is_a_problem(tmp_path: Path, made: Any, words: str) -> None:
    found = t1_paper_check(NOW, lay(tmp_path, freeze={}, start={}, status=made))
    assert not found.ready and words in found.detail
    assert str(tmp_path) not in found.detail


@pytest.mark.parametrize("state", ["DECIDED", "DISCONTINUED"])
def test_a_record_that_is_over_needs_no_daily_step(tmp_path: Path, state: str) -> None:
    made = status(NOW - timedelta(days=9), status=state)
    assert t1_paper_check(NOW, lay(tmp_path, freeze={}, start={}, status=made)).ready
