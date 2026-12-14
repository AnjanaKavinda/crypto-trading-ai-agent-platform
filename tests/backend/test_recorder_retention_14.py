"""Focused tests for the raw-retention setting (owner-answer:recorder-retention-14).

Every recorded file here is SYNTHETIC (test_recorder_summaries_699 fixtures).
"""

from __future__ import annotations

import json
from collections import namedtuple
from datetime import UTC, datetime
from pathlib import Path

import pytest
from test_recorder_summaries_699 import COMMIT, DAY, built  # noqa: F401
from trading_platform_api.recorder import retention as r

usage = namedtuple("usage", "total used free")
GB = 10**9


def _disk(monkeypatch: pytest.MonkeyPatch, free: int) -> None:
    monkeypatch.setattr(r.shutil, "disk_usage", lambda _: usage(500 * GB, 0, free))


def test_default_is_14_days_from_setting_or_argument() -> None:
    assert r.configured_keep_days(environ={}) == 14
    assert r.configured_keep_days(environ={r.KEEP_DAYS_ENV: "21"}) == 21
    assert r.configured_keep_days(10, environ={r.KEEP_DAYS_ENV: "21"}) == 10
    for bad in ("6", "two"):
        with pytest.raises(r.RetentionSettingError):
            r.configured_keep_days(environ={r.KEEP_DAYS_ENV: bad})


def test_14_days_keeps_a_day_7_would_delete(
    built: Path,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _disk(monkeypatch, 100 * GB)
    monkeypatch.delenv(r.KEEP_DAYS_ENV, raising=False)
    day9 = datetime(2026, 12, 9, 2, tzinfo=UTC)  # DAY is 8 days old
    status = r.maintain(built, COMMIT, clock=lambda: day9)
    assert status["deleted"] == []
    assert status["retention"] == {
        "configured_days": 14,
        "applied_days": 14,
        "fallback_reason": None,
    }
    assert status["nothing_deleted_reason"] == "No raw day is older than 14 days."
    assert any((built / "data" / "usdm" / DAY).iterdir())
    day16 = datetime(2026, 12, 16, 2, tzinfo=UTC)  # 15 days old: deleted
    later = r.maintain(built, COMMIT, clock=lambda: day16)
    assert DAY in [d["day"] for d in later["deleted"]]


def test_below_10_gb_free_falls_back_to_7_days_and_says_so(
    built: Path,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _disk(monkeypatch, 9 * GB)
    monkeypatch.delenv(r.KEEP_DAYS_ENV, raising=False)
    status = r.maintain(
        built, COMMIT, clock=lambda: datetime(2026, 12, 9, 2, tzinfo=UTC)
    )
    assert status["retention"]["applied_days"] == 7
    assert status["retention"]["fallback_reason"].startswith(
        "LOW_DISK_FALLBACK: 9.0 GB free, below 10 GB"
    )
    assert DAY in [d["day"] for d in status["deleted"]]
    stored = json.loads((built / r.STATUS_FILE).read_text())
    assert stored["retention"]["applied_days"] == 7
    assert r.storage_status(built)["retention"]["fallback_reason"].startswith(
        "LOW_DISK_FALLBACK"
    )


def test_at_10_gb_the_setting_holds(
    built: Path,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _disk(monkeypatch, 10 * GB)
    assert r.retention_days(built, 14)["applied_days"] == 14
    _disk(monkeypatch, 1 * GB)
    assert r.retention_days(built, 7)["fallback_reason"] is None  # already 7
