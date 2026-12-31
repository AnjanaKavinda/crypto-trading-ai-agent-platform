"""Focused tests for the daily research check (E2c3).

Every API response here is a SYNTHETIC fake served by an in-memory transport;
none of it is real market data or a real snapshot.
"""

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from trading_platform_api.research import daily_check
from trading_platform_api.research.candles import format_candle_csv
from trading_platform_api.research.daily_check import (
    REQUIRED_INDICATORS,
    refresh_body,
    run_daily_check,
    to_markdown,
)
from trading_platform_api.research.fetch import SOURCE_ID

NOW = datetime(2026, 11, 26, 17, 30, 12, tzinfo=UTC)


def synthetic_snapshot(timeframe, *, quality="VALID", overrides=None):
    indicators = {
        name: {"status": "AVAILABLE", "reason_code": None, "result": {}}
        for name in REQUIRED_INDICATORS
    }
    indicators.update(overrides or {})
    return {
        "snapshot_id": "synthetic-snapshot",
        "as_of": "2026-11-26T16:00:00Z",
        "temporal_context": "CURRENT",
        "data_quality": {"status": quality, "report_id": "synthetic-report"},
        "candles": [{}] * 3,
        "indicators": indicators,
    }


FORWARD_RECORD = {
    "stage": "NOT_VALIDATED",
    "reason": "NO_HISTORICAL_VERDICT_RECORDED",
    "forward": {"closed_trades": 0},
}


def covered_history(url):
    """SYNTHETIC historical read that already covers the requested window."""
    as_of = url.split("as_of=")[1].replace("%3A", ":")
    return {
        "data_quality": {"status": "VALID"},
        "candles": [
            {"open_time": "2020-01-01T00:00:00Z", "close_time": "2020-01-02T00:00:00Z"},
            {"open_time": "2020-01-02T00:00:00Z", "close_time": as_of},
        ],
    }


# SYNTHETIC signal-engine run response (one recorded, one unavailable pair).
SIGNAL_RUN = {
    "items": [
        {
            "strategy_id": "range-reversion-4h",
            "version": 1,
            "instrument_id": "BTC-USDT-SPOT",
            "timeframe": "4h",
            "status": "STORED",
            "side": "NO_TRADE",
            "candle_close_time": "2026-11-26T16:00:00+00:00",
            "validation_stage": "FAIL",
            "actionable": False,
            "reason_codes": ["STRATEGY_FAILED_VALIDATION", "NO_ENTRY_SIGNAL"],
        },
        {
            "strategy_id": "trend-daily-regime",
            "version": 1,
            "instrument_id": "ETH-USDT-SPOT",
            "timeframe": "1d",
            "status": "ALREADY_RECORDED",
            "side": "NO_TRADE",
            "candle_close_time": "2026-11-26T00:00:00+00:00",
            "validation_stage": "FAIL",
            "actionable": False,
            "reason_codes": ["STRATEGY_FAILED_VALIDATION"],
        },
    ]
}


# SYNTHETIC LM1a outcome-job response (#650).
OUTCOME_RUN = {
    "examined": 3,
    "counts": {"STORED": 2, "PENDING": 1, "UNRESOLVABLE": 0},
    "reasons": {"HORIZON_NOT_REACHED": 1},
    "unresolvable": [],
}


class FakeTransport:
    def __init__(self, responses=None, history_covered=True):
        self.calls = []
        self.responses = responses or {}
        self.history_covered = history_covered

    def __call__(self, method, url, headers, body):
        self.calls.append((method, url, dict(headers), body))
        for fragment, response in self.responses.items():
            if fragment in url:
                status, payload = response
                return status, json.dumps(payload).encode()
        if url.endswith(daily_check.SIGNAL_ENGINE_PATH):
            return 200, json.dumps(SIGNAL_RUN).encode()
        if url.endswith(daily_check.SIGNAL_OUTCOMES_PATH):
            return 200, json.dumps(OUTCOME_RUN).encode()
        if method == "POST":
            timeframe = json.loads(body)["timeframe"]
            return 200, json.dumps(synthetic_snapshot(timeframe)).encode()
        if "/candles?" in url:
            if self.history_covered:
                return 200, json.dumps(covered_history(url)).encode()
            return 404, b'{"code": "SPOT_SNAPSHOT_NOT_FOUND"}'
        if "/api/research/forward/" in url:
            return 200, json.dumps(FORWARD_RECORD).encode()
        return 200, b'{"items": [], "next_cursor": null}'


def synthetic_paxg_fetch(*, symbol, timeframe, start, now, research_only):
    assert (symbol, timeframe, research_only) == ("PAXGUSDT", "1d", True)
    assert start == daily_check.PAXG_HISTORY_START
    rows = []
    for offset in range((now.date() - start.date()).days):
        opened = int((start + timedelta(days=offset)).timestamp()) * 1000
        rows.append((opened, "100", "100", "100", "100", "1", opened + 86_400_000 - 1))
    return format_candle_csv(
        source=SOURCE_ID, symbol=symbol, timeframe=timeframe, fetched_at=now, rows=rows
    )


def run(transport, sleeps=None, paxg_fetch=synthetic_paxg_fetch):
    return run_daily_check(
        base_url="http://127.0.0.1:5173",
        transport=transport,
        now=lambda: NOW,
        paxg_fetch=paxg_fetch,
        sleep=(sleeps.append if sleeps is not None else lambda _: None),
    )


def test_all_ready_refreshes_every_pair_and_only_reads_otherwise():
    transport = FakeTransport()
    sleeps = []
    results = run(transport, sleeps)

    assert all(item.ready for item in results)
    posts = [call for call in transport.calls if call[1].endswith("/refresh")]
    assert [call[1].rsplit("/", 2)[1] for call in posts] == list(
        daily_check.INSTRUMENTS
    ) * 2
    [engine] = [call for call in transport.calls if "signal-engine" in call[1]]
    assert engine[:2] == (
        "POST",
        "http://127.0.0.1:5173/api/research/signal-engine/run",
    )
    assert engine[2]["Origin"] == "http://127.0.0.1:5173" and engine[3] is None
    [outcomes] = [call for call in transport.calls if "signal-outcomes" in call[1]]
    assert outcomes[:2] == (
        "POST",
        "http://127.0.0.1:5173/api/research/signal-outcomes/run",
    )
    assert outcomes[2]["Origin"] == "http://127.0.0.1:5173" and outcomes[3] is None
    assert transport.calls[-2:] == [engine, outcomes]
    assert all(call[2]["Origin"] == "http://127.0.0.1:5173" for call in posts)
    gets = [call for call in transport.calls if call[0] == "GET"]
    assert [
        call[1]
        for call in gets
        if "/candles?" not in call[1] and "/forward/" not in call[1]
    ] == [
        "http://127.0.0.1:5173/api/research/decision-journal?limit=20",
        "http://127.0.0.1:5173/api/research/strategy-signals"
        "?contract_id=C-026&schema_version=2&limit=20",
    ]
    assert [call[1] for call in gets if "/forward/" in call[1]] == [
        "http://127.0.0.1:5173/api/research/forward/trend-daily-regime?version=1",
        "http://127.0.0.1:5173/api/research/forward/range-reversion-4h?version=1",
    ]
    assert all("Origin" not in call[2] for call in gets)
    # Only refresh POSTs, the signal-engine run, the outcome job (LM1a) and
    # reads: nothing else is written.
    assert len(posts) + 2 == sum(call[0] == "POST" for call in transport.calls)
    assert len(sleeps) == 9 and all(value >= 1 for value in sleeps)
    one_day = next(
        item for item in results if item.name == "BTC-USDT-SPOT 1d indicators"
    )
    assert one_day.ready and one_day.detail == "all required available"


def test_refresh_window_is_aligned_to_closed_candles_and_bounded():
    four_hour = refresh_body("4h", NOW)
    assert four_hour == {
        "timeframe": "4h",
        "coverage_start": "2026-09-04T04:00:00Z",
        "coverage_end": "2026-11-26T16:00:00Z",
        "limit": 501,
    }
    # 1d is bounded by candle count: 501 daily candles (enough for SMA200 and
    # EMA500), not the 90-day window used below 1d.
    one_day = refresh_body("1d", NOW)
    assert one_day == {
        "timeframe": "1d",
        "coverage_start": "2025-07-13T00:00:00Z",
        "coverage_end": "2026-11-26T00:00:00Z",
        "limit": 501,
    }


@pytest.mark.parametrize(
    ("responses", "failed", "detail"),
    [
        (
            {
                "SOL-USDT-SPOT/refresh": (
                    503,
                    {"code": "PROVIDER_UNAVAILABLE", "title": "Provider down"},
                )
            },
            ["SOL-USDT-SPOT 4h refresh", "SOL-USDT-SPOT 1d refresh"],
            "HTTP 503 (PROVIDER_UNAVAILABLE; Provider down)",
        ),
        (
            {"decision-journal": (421, {"title": "Local access required"})},
            ["decision journal read"],
            "HTTP 421 (Local access required)",
        ),
        (
            {"strategy-signals": (500, {})},
            ["strategy-signal read"],
            "HTTP 500",
        ),
    ],
)
def test_http_failures_are_problems(responses, failed, detail):
    results = run(FakeTransport(responses))
    problems = [item for item in results if not item.ready]
    assert [item.name for item in problems] == failed
    assert all(item.detail == detail for item in problems)


def test_stale_quality_and_missing_indicator_are_problems():
    stale = synthetic_snapshot("4h", quality="STALE")
    warm = synthetic_snapshot(
        "4h",
        overrides={
            "rsi-14": {"status": "UNAVAILABLE", "reason_code": "X", "result": None}
        },
    )
    results = run(
        FakeTransport(
            {
                "BTC-USDT-SPOT/refresh": (200, stale),
                "ETH-USDT-SPOT/refresh": (200, warm),
            }
        )
    )
    problems = {item.name: item.detail for item in results if not item.ready}
    assert set(problems) == {
        "BTC-USDT-SPOT 4h quality",
        "BTC-USDT-SPOT 1d quality",
        "ETH-USDT-SPOT 4h indicators",
        "ETH-USDT-SPOT 1d indicators",
    }
    assert problems["BTC-USDT-SPOT 4h quality"].startswith("quality STALE")
    assert problems["ETH-USDT-SPOT 4h indicators"] == "rsi-14 UNAVAILABLE (X)"


def test_ema_500_is_required_on_4h_and_1d():
    # A 501-candle refresh warms up EMA 500 on both timeframes (E2e2).
    cold = synthetic_snapshot(
        "4h",
        overrides={
            "ema-500": {
                "status": "WARMUP",
                "reason_code": "INSUFFICIENT_WARMUP",
                "result": None,
            }
        },
    )
    results = run(FakeTransport({"XRP-USDT-SPOT/refresh": (200, cold)}))
    problems = [item.name for item in results if not item.ready]
    assert problems == ["XRP-USDT-SPOT 4h indicators", "XRP-USDT-SPOT 1d indicators"]


def test_unreachable_api_is_a_problem_not_a_crash():
    def transport(*args, **kwargs):
        raise ConnectionRefusedError("connection refused")

    results = run(transport, paxg_fetch=transport)
    assert results and not any(item.ready for item in results)
    assert results[0].detail.startswith("unreachable")


def test_report_and_cli_exit_code(tmp_path: Path, monkeypatch):
    from trading_platform_api.research.__main__ import main

    responses = {"strategy-signals": (500, {})}
    passed: dict[str, Any] = {}

    def fake_run(base_url, **kwargs):
        passed.update(kwargs)
        return run(FakeTransport(responses))

    monkeypatch.setattr(daily_check, "run_daily_check", fake_run)
    for key in ("RECORDER_SSH_HOST", "RECORDER_SSH_USER", "RECORDER_SSH_KEY"):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.chdir(tmp_path)  # no .env here: the recorder pull is not configured
    assert main(["daily-check", "--out", str(tmp_path)]) == 1
    # R1 on XAUUSDT (#633): the CLI passes its data folder and the committed
    # owner-supplied margin file by default.
    # The backup line is always there, and says so when nothing was looked at.
    unset = passed.pop("backup")()
    assert unset.ready and unset.detail.startswith("NOT CHECKED")
    unset = passed.pop("record_files")()
    assert unset.ready and unset.detail.startswith("NOT CHECKED")
    assert passed == {
        "xau_data": Path("research-data/xau-forward"),
        "xau_margin_tiers": Path("docs/research/data/xau-margin-tiers.json"),
        "desk_futures": Path("research-data/futures"),
        "events_data": Path("research-data/events"),  # #516 event reactions
        # vt-ema-paper-record-v1 (#516): its folder and F-VT's margin file.
        "vt_record_data": Path("research-data/vt-ema-paper-record"),
        "vt_margin_tiers": Path("research-data/futures/if1-margin-tiers.json"),
        # hand-paper-record-v1 (#516): runs once its freeze.json is there.
        "hand_record_data": Path("research-data/hand-paper-record"),
        "t1_paper_data": None,
        # order-flow-paper-v1 (#516): no line until its start.json is there.
        "order_flow_data": Path("research-data/order-flow-paper-v1"),
        "all_hours_data": Path("research-data/all-hours-paper-record-v1"),
        "recorder_pull": None,  # #699: runs only when RECORDER_SSH_* are configured
        "recorder_archive": None,  # also needs RECORDER_RAW_ARCHIVE_DIR
    }
    [report] = tmp_path.glob("daily-check-*.md")
    text = report.read_text("utf-8")
    assert "Overall: **PROBLEM** (1 problem(s), 38 checks)" in text
    assert "| strategy-signal read | PROBLEM | HTTP 500 |" in text
    assert "no decision, journal entry, outcome or order was recorded" in text
    assert (
        "| signal range-reversion-4h v1 BTC-USDT-SPOT 4h | READY | STORED: NO_TRADE"
        in text
    )

    monkeypatch.setattr(
        daily_check, "run_daily_check", lambda base_url, **_: run(FakeTransport())
    )
    assert main(["daily-check", "--out", str(tmp_path)]) == 0
    assert "Overall: **READY**" in report.read_text("utf-8")
    assert '"historical_verdict"' in report.read_text("utf-8")
    assert '"symbol": "PAXGUSDT"' in report.read_text("utf-8")


def test_markdown_escapes_pipes():
    text = to_markdown(
        [daily_check.CheckResult("x", False, "a|b")],
        generated_at=NOW,
        base_url="http://127.0.0.1:5173",
    )
    assert "| x | PROBLEM | a\\|b |" in text


def test_backfill_windows_are_fixed_and_bounded():
    # Strategy A (1d) warms up from 2026-05-10, inside the current 501-candle
    # 1d refresh (from 2025-07-13), so nothing needs backfilling.
    assert (
        daily_check.backfill_windows("1d", datetime(2026, 5, 10, tzinfo=UTC), NOW) == []
    )
    # An earlier start is backfilled in fixed 501-candle windows.
    assert daily_check.backfill_windows(
        "1d", datetime(2024, 1, 1, tzinfo=UTC), NOW
    ) == [
        (datetime(2024, 1, 1, tzinfo=UTC), datetime(2025, 5, 16, tzinfo=UTC)),
        (datetime(2025, 5, 16, tzinfo=UTC), datetime(2025, 7, 13, tzinfo=UTC)),
    ]
    # Strategy B (4h) is still inside the current 501-candle refresh.
    start_b = datetime(2026, 11, 21, 12, tzinfo=UTC)
    assert daily_check.backfill_windows("4h", start_b, NOW) == []
    later = datetime(2027, 3, 1, tzinfo=UTC)
    windows = daily_check.backfill_windows("4h", start_b, later)
    assert windows[0][0] == start_b
    assert all(b - a <= timedelta(days=80) for a, b in windows)
    assert all(a == b for (_, a), (b, _) in zip(windows, windows[1:]))


def test_missing_history_is_backfilled_and_forward_stage_reported(monkeypatch):
    # SYNTHETIC: pretend Strategy A warms up from 2024-01-01 so 1d history
    # falls outside the current 501-candle refresh.
    real_start = daily_check.history_start
    monkeypatch.setattr(
        daily_check,
        "history_start",
        lambda strategy: (
            datetime(2024, 1, 1, tzinfo=UTC)
            if strategy.strategy_id == "trend-daily-regime"
            else real_start(strategy)
        ),
    )
    transport = FakeTransport(history_covered=False)
    results = run(transport)
    backfills = [
        json.loads(call[3])
        for call in transport.calls
        if call[1].endswith("/refresh")
        and json.loads(call[3])["coverage_end"] < "2026-11"
    ]
    assert len(backfills) == 2 * len(daily_check.INSTRUMENTS)
    assert {
        (b["coverage_start"], b["coverage_end"], b["limit"]) for b in backfills
    } == {
        ("2024-01-01T00:00:00Z", "2025-05-16T00:00:00Z", 501),
        ("2025-05-16T00:00:00Z", "2025-07-13T00:00:00Z", 58),
    }
    stage = next(i for i in results if i.name == "forward stage trend-daily-regime v1")
    assert stage.ready and stage.detail.startswith("NOT_VALIDATED")
    assert all(item.ready for item in results)


def test_forward_stage_failure_is_a_problem():
    responses = {
        "forward/range-reversion-4h": (422, {"code": "FORWARD_HISTORY_INSUFFICIENT"})
    }
    results = run(FakeTransport(responses))
    failed = [item for item in results if not item.ready]
    assert [item.name for item in failed] == ["forward stage range-reversion-4h v1"]
    assert "FORWARD_HISTORY_INSUFFICIENT" in failed[0].detail


def test_paxg_data_failure_is_visible_and_does_not_change_spot_calls():
    def bad_data(**kwargs):
        return synthetic_paxg_fetch(**kwargs).rsplit("\n", 2)[0] + "\n"

    transport = FakeTransport()
    results = run(transport, paxg_fetch=bad_data)
    [failed] = [item for item in results if not item.ready]
    assert "PAXGUSDT" in failed.name
    assert "data unavailable" in failed.detail
    assert failed.evidence is None
    assert all("PAXG" not in call[1] for call in transport.calls)


def test_signal_engine_problems_are_visible_and_cli_exit_code(monkeypatch):
    from trading_platform_api.research.__main__ import main

    run_response = {
        "items": [
            {**SIGNAL_RUN["items"][0], "status": "CONFLICT"},
            {
                **SIGNAL_RUN["items"][1],
                "status": "UNAVAILABLE",
                "reason_codes": ["SPOT_SNAPSHOT_NOT_FOUND"],
            },
        ]
    }
    transport = FakeTransport({"signal-engine": (200, run_response)})
    checks = daily_check.signal_engine_checks(
        "http://127.0.0.1:5173", "http://127.0.0.1:5173", transport
    )
    assert [(c.ready, c.detail.split(";")[0]) for c in checks] == [
        (False, "CONFLICT"),
        (False, "UNAVAILABLE"),
    ]
    failed = FakeTransport({"signal-engine": (503, {"code": "X_UNAVAILABLE"})})
    [check] = daily_check.signal_engine_checks("http://h", "http://h", failed)
    assert not check.ready and "X_UNAVAILABLE" in check.detail
    monkeypatch.setattr(daily_check, "urllib_transport", FakeTransport())
    assert main(["signal-engine"]) == 0
    monkeypatch.setattr(daily_check, "urllib_transport", transport)
    assert main(["signal-engine"]) == 1


def test_signal_outcome_step_reports_counts_and_unresolvable_is_a_problem():
    """LM1a (#650): pending is normal; an unresolvable signal is a PROBLEM."""
    ok = daily_check.signal_outcome_check(
        "http://127.0.0.1:5173", "http://127.0.0.1:5173", FakeTransport()
    )
    assert ok.ready
    assert ok.detail.startswith("2 stored, 1 pending, 0 unresolvable of 3 signals")
    bad = dict(
        OUTCOME_RUN,
        counts={"STORED": 0, "PENDING": 0, "UNRESOLVABLE": 1},
        reasons={"REPLAY_HAS_NO_ENTRY_AT_SIGNAL": 1},
    )
    problem = daily_check.signal_outcome_check(
        "http://127.0.0.1:5173",
        "http://127.0.0.1:5173",
        FakeTransport({"signal-outcomes": (200, bad)}),
    )
    assert not problem.ready and "REPLAY_HAS_NO_ENTRY_AT_SIGNAL 1" in problem.detail
    down = daily_check.signal_outcome_check(
        "http://127.0.0.1:5173",
        "http://127.0.0.1:5173",
        FakeTransport({"signal-outcomes": (503, {"code": "X"})}),
    )
    assert not down.ready


def test_a_refresh_the_api_is_too_busy_for_is_asked_for_again():
    """E2 (#516): the API's own 15m/1h refresh may be running."""
    answers = [(429, b'{"code": "REFRESH_ALREADY_RUNNING"}')] * 2 + [(200, b"{}")]
    waited = []
    call = daily_check._waits_its_turn(lambda *_: answers.pop(0), waited.append)
    assert call("POST", "http://x/BTC-USDT-SPOT/refresh", {}, b"") == (200, b"{}")
    assert waited == [5.0, 5.0]

    # Nothing else is repeated, and it gives up in the end.
    asked = []

    def limited(code):
        def answer(*_):
            asked.append(code)
            return 429, code

        return daily_check._waits_its_turn(answer, waited.append)

    assert limited(b"PROVIDER_RATE_LIMITED")("POST", "x/refresh", {}, b"")[0] == 429
    assert len(asked) == 1
    assert limited(b"REFRESH_ALREADY_RUNNING")("POST", "x/refresh", {}, b"")[0] == 429
    assert len(asked) == 1 + 1 + daily_check.BUSY_ATTEMPTS


BACKUP_NOW = datetime(2026, 12, 28, 2, 10, tzinfo=UTC)  # 07:40 in Colombo
GOOD_LOG = "2026-12-27T23:03:00 status=OK exit=0"


def _synthetic_backup(root: Path, stamp: str, size: int = 400 * 10**6) -> None:
    """A SYNTHETIC, empty-content file with only the name and size of a backup."""
    day = root / "daily" / stamp[:4] / stamp[4:6] / stamp[6:8]
    day.mkdir(parents=True, exist_ok=True)
    with (day / f"daily-{stamp}Z.zip").open("wb") as file:
        file.truncate(size)


def _backup_line(tmp_path: Path, *lines: str, encoding: str = "utf-8"):
    log = tmp_path / "synthetic-backup.log"
    log.write_text("\n".join(lines) + "\n", encoding=encoding)
    result = daily_check.backup_check(tmp_path / "root", log, BACKUP_NOW)
    assert str(tmp_path) not in result.detail
    return result


def test_a_good_backup_is_ready_with_its_age_and_size(tmp_path: Path):
    _synthetic_backup(tmp_path / "root", "20261226T173000")
    _synthetic_backup(tmp_path / "root", "20261227T173000")
    result = _backup_line(tmp_path, GOOD_LOG)
    assert result.ready
    assert result.detail == (
        "last backup 2026-12-27 17:30 UTC, 8.7 hours old, 400 MB; "
        "last attempt OK; Google Drive copy not in the log"
    )


@pytest.mark.parametrize(
    ("stamp", "size", "expected"),
    [
        (None, 0, "no backup file found"),
        ("20261227T020959", 10**6, "over 24 hours old"),
        ("20261227T173000", 800 * 10**6 + 1, "above 800 MB"),
        ("20261227T173000", 0, "is empty"),
        ("20261229T173000", 10**6, "in the future"),
    ],
)
def test_a_bad_backup_file_is_a_problem(tmp_path: Path, stamp, size, expected):
    (tmp_path / "root").mkdir()
    if stamp is not None:
        _synthetic_backup(tmp_path / "root", stamp, size)
    result = _backup_line(tmp_path, GOOD_LOG)
    assert not result.ready
    assert expected in result.detail


@pytest.mark.parametrize(
    ("lines", "expected"),
    [
        # A retry that worked clears the failure; SKIP lines are no attempt.
        (["a status=FAILED exit=2", "b status=OK exit=0 try=2 drive=OK"], None),
        ([GOOD_LOG + " drive=OK", "c status=SKIP exit=0 reason=exists"], None),
        ([GOOD_LOG, "c status=SKIPPED drive=OK"], None),
        ([GOOD_LOG, "", "a line without fields"], None),
        ([GOOD_LOG, "d status=FAILED exit=2 try=3"], "status=FAILED exit=2"),
        (["d status=FAILED exit=2", "e status=SKIP exit=0"], "last attempt failed"),
        (["f status=OK exit=2"], "last attempt failed"),
        (["g status=SKIP exit=0"], "no attempt in the log"),
        ([GOOD_LOG + " size=1 drive=FAILED"], "Google Drive copy failed"),
        ([GOOD_LOG + " drive=FAILED", "c status=SKIP drive=SKIP"], "copy failed"),
    ],
)
def test_the_backup_log_is_read_by_its_last_attempt(tmp_path: Path, lines, expected):
    _synthetic_backup(tmp_path / "root", "20261227T173000")
    result = _backup_line(tmp_path, *lines)
    assert result.ready is (expected is None), result.detail
    assert (expected or "last attempt OK") in result.detail


def test_an_older_drive_copy_does_not_count_for_the_last_backup(tmp_path: Path):
    _synthetic_backup(tmp_path / "root", "20261227T173000")
    older = "2026-12-26T23:03:00 status=OK exit=0 drive=OK"
    result = _backup_line(tmp_path, older, GOOD_LOG, encoding="utf-16")
    assert result.detail.endswith("Google Drive copy not in the log")


def test_a_backup_log_that_mixes_encodings_is_read_to_its_end(tmp_path: Path):
    _synthetic_backup(tmp_path / "root", "20261227T173000")
    good = GOOD_LOG + " drive=OK\r\n"
    bad = "h status=FAILED exit=2 drive=FAILED\r\n"
    log = tmp_path / "synthetic-backup.log"
    kinds = ("utf-8", "utf-8-sig", "utf-16", "utf-16-le", "utf-16-be")
    for first in kinds:
        for second in kinds:
            for lines, ready in (((good, bad), False), ((bad, good), True)):
                log.write_bytes(lines[0].encode(first) + lines[1].encode(second))
                result = daily_check.backup_check(tmp_path / "root", log, BACKUP_NOW)
                assert result.ready is ready, (first, second, result.detail)
                assert ("status=FAILED exit=2" in result.detail) is not ready
                assert ("drive=FAILED" in result.detail) is not ready


def test_only_the_agreed_words_of_the_backup_log_reach_the_report(tmp_path: Path):
    _synthetic_backup(tmp_path / "root", "20261227T173000")
    result = _backup_line(tmp_path, "status=SECRET1 exit=SECRET2 drive=SECRET3")
    assert not result.ready
    assert "status=unknown exit=unknown" in result.detail
    assert "drive=unknown" in result.detail
    assert "SECRET" not in result.detail
    # An exit that is no number is not a good one, also after OK.
    assert not _backup_line(tmp_path, "status=OK exit=SECRET2").ready


def test_missing_backup_folder_log_or_option_is_a_problem(tmp_path: Path):
    log = tmp_path / "no.log"
    result = daily_check.backup_check(tmp_path / "root", log, BACKUP_NOW)
    assert not result.ready
    assert "the backup folder is not there" in result.detail
    assert "the backup log could not be read (FileNotFoundError)" in result.detail
    assert str(tmp_path) not in result.detail
    assert not daily_check.backup_check(tmp_path, None, BACKUP_NOW).ready
    assert not daily_check.backup_check(None, log, BACKUP_NOW).ready


def test_the_two_backups_never_speak_for_each_other(tmp_path: Path):
    root, database, records = (tmp_path / n for n in ("root", "a.log", "b.log"))
    _synthetic_backup(root, "20261227T173000")
    database.write_text(GOOD_LOG)
    records.write_text("status=FAILED exit=2")

    def lines():
        return (
            daily_check.backup_check(root, database, BACKUP_NOW),
            daily_check.record_files_check(root, records, BACKUP_NOW),
        )

    one, two = lines()
    assert one.name == "database backup" and one.ready
    assert two.name == "record files backup" and not two.ready
    assert "no backup file found" in two.detail and "last attempt failed" in two.detail
    # And the other way round.
    day = root / "record-files" / "2026" / "12" / "27"
    day.mkdir(parents=True)
    (day / "records-20261227T173500Z.zip").write_bytes(b"synthetic")
    (root / "daily" / "2026" / "12" / "27" / "daily-20261227T173000Z.zip").unlink()
    database.write_text("status=FAILED exit=1")
    records.write_text(GOOD_LOG + " drive=OK")
    one, two = lines()
    assert not one.ready and "no backup file found" in one.detail
    assert two.ready and two.detail.endswith("Google Drive copy OK")
    # A file made with warnings is named, and its Drive copy still counts.
    records.write_text(GOOD_LOG + " drive=OK\nstatus=WARNING exit=3 drive=FAILED")
    two = lines()[1]
    assert "made a file with warnings" in two.detail
    assert "Google Drive copy failed" in two.detail
    assert not daily_check.record_files_check(None, records, BACKUP_NOW).ready
