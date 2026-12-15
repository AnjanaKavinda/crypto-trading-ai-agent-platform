"""Focused tests for the forward event-reaction log (#516 event calendar, PR 3).

``owner-answer:event-impact-analysis``, ``owner-answer:event-calendar-defaults``.
Every candle, kline response and announcement here is a SYNTHETIC fixture; no
network is used. The committed calendar file is used as it is.
"""

from __future__ import annotations

import gzip
import hashlib
import json
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient
from starlette.requests import Request
from test_docker_local import docker_environment  # noqa: F401
from trading_platform_api.config import (
    AppSettings,
    DeploymentEnvironment,
    OperatingMode,
    load_app_settings,
)
from trading_platform_api.docker_local import PROXY_HEADER, load_docker_local_settings
from trading_platform_api.futures_api import ROOT_ENV
from trading_platform_api.main import create_app
from trading_platform_api.research import daily_check, event_reactions
from trading_platform_api.research.announcements import (
    Announcement,
    AnnouncementsUnavailable,
)
from trading_platform_api.research.event_calendar import load_calendar
from trading_platform_api.research.event_reactions import (
    HOUR,
    MINUTE,
    Candle,
    KlineError,
    measure_baseline,
    measure_windows,
    median,
    parse_klines,
)

URL = "/api/research/events/reactions"
T = datetime(2026, 12, 15, 13, 30, tzinfo=UTC)  # ppi-2026-12-15 (calendar)
NOW = datetime(2026, 12, 16, 14, 0, tzinfo=UTC)  # T + 24h + 30m


def ms(moment: datetime) -> int:
    return int(moment.timestamp() * 1000)


def candle(at: datetime, o: str, h: str, low: str, c: str) -> Candle:
    return Candle(ms(at), Decimal(o), Decimal(h), Decimal(low), Decimal(c))


def flat(start: datetime, minutes: int, price: str = "100") -> dict[int, Candle]:
    """SYNTHETIC flat 1m candles: open = close = price, high +1, low -1."""
    p = Decimal(price)
    return {
        ms(start + MINUTE * i): Candle(ms(start + MINUTE * i), p, p + 1, p - 1, p)
        for i in range(minutes)
    }


# --- measures (hand-computed, SYNTHETIC) -------------------------------------


def test_windows_hand_computed():
    candles = flat(T - timedelta(minutes=60), 1500)
    candles[ms(T - timedelta(minutes=60))] = candle(
        T - timedelta(minutes=60), "95", "96", "94", "95"
    )
    candles[ms(T + MINUTE * 2)] = candle(T + MINUTE * 2, "100", "110", "98", "104")
    candles[ms(T + MINUTE * 4)] = candle(T + MINUTE * 4, "104", "105", "103", "105")
    windows = measure_windows(candles, T)
    # -60m: 100 / 95 - 1; range (101 - 94) / 100.
    assert windows["-60m"]["return"] == event_reactions.decimal_text(
        Decimal(100) / 95 - 1
    )
    assert windows["-60m"]["range"] == "0.070000000000"
    # +5m: close of T+4m 105 / 100 - 1; range (110 - 98) / 100.
    assert windows["+5m"] == {
        "status": "COMPLETE",
        "return": "0.050000000000",
        "range": "0.120000000000",
        "candles": 5,
        "expected": 5,
    }
    assert windows["+24h"]["return"] == "0.000000000000"  # last close 100
    assert windows["+24h"]["expected"] == 1440


def test_a_missing_candle_marks_only_its_windows_incomplete():
    candles = flat(T - timedelta(minutes=60), 1500)
    del candles[ms(T + timedelta(minutes=30))]
    windows = measure_windows(candles, T)
    assert windows["+15m"]["status"] == "COMPLETE"
    assert windows["+1h"]["status"] == "INCOMPLETE"
    assert windows["+1h"]["reason"].startswith(
        "1 missing 1m candle(s), first at 2026-12-15T14:00"
    )
    assert (windows["+1h"]["candles"], windows["+1h"]["expected"]) == (59, 60)
    assert windows["+4h"]["status"] == windows["+24h"]["status"] == "INCOMPLETE"


def test_no_anchor_candle_marks_every_window_incomplete():
    candles = flat(T - timedelta(minutes=60), 1500)
    del candles[ms(T)]
    windows = measure_windows(candles, T)
    assert {w["status"] for w in windows.values()} == {"INCOMPLETE"}
    assert "no anchor" in windows["-60m"]["reason"]


def test_median():
    assert median([Decimal(3), Decimal(1), Decimal(2)]) == Decimal(2)
    assert median([Decimal(4), Decimal(1), Decimal(2), Decimal(3)]) == Decimal("2.5")


def test_baseline_excludes_event_hours_and_counts_unchecked():
    calendar = load_calendar()
    # CPI 2027-02-11 13:30 UTC; the event hour is 13:00 on a Thursday.
    hour = datetime(2027, 2, 11, 13, tzinfo=UTC)
    hours = {}
    for week in range(1, 9):
        at = hour - timedelta(days=7 * week)
        hours[ms(at)] = candle(at, "100", str(100 + week), "100", "100")
    result = measure_baseline(hours, hour, calendar)
    # 2027-01-14 13:00 is within 2h of PPI 2027-01-14 13:30 -> excluded.
    # Weeks before 2026-12-15 (coverage start) cannot be checked.
    assert result["hours_excluded_event"] == 1
    assert result["hours_used"] == 7
    assert result["hours_unchecked"] == 0  # back to 2026-12-17, inside coverage
    # Ranges week/100 for weeks 1-3 and 5-8: the median is 0.05.
    assert result["median_1h_range"] == "0.050000000000"
    # CPI 2027-01-13: 4 of its 8 baseline weeks fall before 2026-12-15.
    early = datetime(2027, 1, 13, 13, tzinfo=UTC)
    early_hours = {
        ms(early - timedelta(days=7 * w)): candle(
            early - timedelta(days=7 * w), "100", "101", "100", "100"
        )
        for w in range(1, 9)
    }
    assert measure_baseline(early_hours, early, calendar)["hours_unchecked"] == 4


def test_parse_klines_refuses_malformed_rows():
    start, end = T, T + MINUTE * 2
    good = [ms(T), "1", "2", "0.5", "1.5", "9", ms(T) + 59_999]
    assert len(parse_klines(json.dumps([good]).encode(), MINUTE, start, end)) == 1
    for bad in (
        [ms(T), "1", "2", "0.5", "1.5", "9", ms(T) + 1],  # close time
        [ms(T) + MINUTE.seconds * 5000, "1", "2", "0.5", "1.5", "9", 0],  # window
        [ms(T), "1", "0.9", "0.5", "1.5", "9", ms(T) + 59_999],  # high < close
        [ms(T), "-1", "2", "0.5", "1.5", "9", ms(T) + 59_999],  # price
    ):
        with pytest.raises(KlineError):
            parse_klines(json.dumps([bad]).encode(), MINUTE, start, end)


# --- the daily-check run ----------------------------------------------------------


def synthetic_klines(params: dict, *, drop: set[int] | None = None) -> bytes:
    """SYNTHETIC klines for a request: open = close = 100, high 101, low 99."""
    step = ms(T + (MINUTE if params["interval"] == "1m" else HOUR)) - ms(T)
    rows = []
    for at in range(params["startTime"], params["endTime"] + 1, step):
        if drop and at in drop:
            continue
        rows.append(
            [at, "100", "101", "99", "100", "1", at + step - 1, "0", 1, "0", "0", "0"]
        )
    return json.dumps(rows).encode()


ANN_TIME = datetime(2026, 12, 15, 2, 0, 30, tzinfo=UTC)


def announcement(code: str, tag_title: str) -> Announcement:
    from trading_platform_api.research.announcements import affected_markets

    return Announcement(
        code=code,
        title=tag_title,
        published=ANN_TIME,
        catalog_id=157,
        catalog_name="SYNTHETIC maintenance",
        category="maintenance",
        affects=affected_markets(tag_title),
    )


ITEMS = [
    announcement("a" * 32, "Binance Futures Scheduled System Maintenance"),  # all_usdm
    announcement("b" * 32, "Wallet Maintenance for the ABC Network"),  # none of yours
]


def test_capture_is_append_only_and_deduplicated(tmp_path: Path):
    root = tmp_path / "events"
    first = event_reactions.capture_announcements(root, lambda: ITEMS, NOW)
    again = event_reactions.capture_announcements(root, lambda: ITEMS, NOW)
    assert (first["new"], again["new"]) == (2, 0)
    lines = event_reactions.read_jsonl(root / "announcements.jsonl")
    assert [line["tag"] for line in lines] == ["all_usdm", "none_of_yours"]
    assert {line["tag_rule_version"] for line in lines} == {"announcement-tags-v2"}

    def unavailable():
        raise AnnouncementsUnavailable(
            "ANNOUNCEMENTS_HTTP_ERROR", "catalog 48: HTTP 403"
        )

    run = event_reactions.capture_announcements(root, unavailable, NOW)
    assert (
        run["status"] == "UNAVAILABLE" and run["reason"] == "ANNOUNCEMENTS_HTTP_ERROR"
    )
    assert (
        len(event_reactions.read_jsonl(root / "announcements.jsonl")) == 2
    )  # nothing invented
    runs = event_reactions.read_jsonl(root / "announcement-runs.jsonl")
    assert [r["status"] for r in runs] == ["AVAILABLE", "AVAILABLE", "UNAVAILABLE"]


def test_reactions_run_is_idempotent_and_isolates_failures(tmp_path: Path):
    root = tmp_path / "events"
    event_reactions.capture_announcements(root, lambda: ITEMS, NOW)
    calendar = load_calendar()
    xau_gap = {ms(T + timedelta(minutes=10))}
    calls: list[dict] = []
    fail_announcement = {"on": True}

    def fetch(url: str, params: dict) -> bytes:
        calls.append(params)
        assert url == "https://fapi.binance.com/fapi/v1/klines"
        start = params["startTime"]
        if fail_announcement["on"] and start == ms(
            datetime(2026, 12, 15, 1, 0, tzinfo=UTC)
        ):
            raise httpx.ConnectError("SYNTHETIC outage")
        if params["symbol"] == "XAUUSDT" and params["interval"] == "1m":
            return synthetic_klines(params, drop=xau_gap)
        return synthetic_klines(params)

    counts = event_reactions.run_reactions(root, calendar, fetch, NOW)
    assert counts["measured"] == ["ppi-2026-12-15"]
    assert counts["incomplete"] == ["ppi-2026-12-15"]  # XAUUSDT gap
    assert len(counts["failed"]) == 1 and counts["failed"][0].startswith(
        "binance-" + "a" * 32
    )
    assert counts["pending"] > 0  # future calendar events
    # One request per market and interval: 1m -60m..+24h is 1,500 candles.
    ppi_calls = [c for c in calls if c["startTime"] == ms(T - timedelta(minutes=60))]
    assert len(ppi_calls) == 7 and {c["limit"] for c in calls} == {1500}
    assert (ppi_calls[0]["endTime"] - ppi_calls[0]["startTime"] + 1) // 60_000 == 1500
    [record] = event_reactions.read_jsonl(root / "reactions.jsonl")
    xau = record["markets"]["XAUUSDT"]
    assert xau["status"] == "INCOMPLETE"
    assert xau["windows"]["+5m"]["status"] == "COMPLETE"
    assert xau["windows"]["+15m"]["status"] == "INCOMPLETE"
    btc = record["markets"]["BTCUSDT"]
    assert btc["windows"]["+1h"] == {
        "status": "COMPLETE",
        "return": "0.000000000000",
        "range": "0.020000000000",
        "candles": 60,
        "expected": 60,
    }
    assert btc["baseline"]["status"] == "AVAILABLE"
    raw = gzip.decompress((root / btc["raw_1m"]["file"]).read_bytes())
    assert hashlib.sha256(raw).hexdigest() == btc["raw_1m"]["sha256"]
    assert record["calendar_sha256"] == calendar.sha256

    # Next run: the failed announcement is caught up; nothing is duplicated.
    fail_announcement["on"] = False
    later = event_reactions.run_reactions(
        root, calendar, fetch, NOW + timedelta(days=1)
    )
    assert later["measured"] == ["binance-" + "a" * 32]
    again = event_reactions.run_reactions(
        root, calendar, fetch, NOW + timedelta(days=1)
    )
    assert again["measured"] == [] and again["failed"] == []
    records = event_reactions.read_jsonl(root / "reactions.jsonl")
    assert [r["event_id"] for r in records] == ["ppi-2026-12-15", "binance-" + "a" * 32]
    ann = records[1]
    assert ann["event_type"] == "binance_maintenance"
    assert ann["anchor_minute_utc"] == "2026-12-15T02:00:00Z"  # publish time, floored
    assert "publish time" in ann["time_note"]
    # The untagged ("none of yours") announcement is never measured.
    assert not any(r["event_id"].startswith("binance-" + "b") for r in records)


def test_daily_check_lines(tmp_path: Path):
    root = tmp_path / "events"

    def unavailable():
        raise AnnouncementsUnavailable(
            "ANNOUNCEMENTS_TIMEOUT", "catalog 49: no answer in time"
        )

    lines = daily_check.event_reaction_checks(
        root, NOW, unavailable, lambda url, params: synthetic_klines(params)
    )
    capture, reactions = lines
    assert capture.ready is True and "announcements unavailable" in capture.detail
    assert reactions.ready is True
    assert reactions.detail.startswith("done 1 (new 1), pending ")
    assert "incomplete 0, failed 0" in reactions.detail

    def broken(url, params):
        raise httpx.ConnectError("SYNTHETIC outage")

    lines = daily_check.event_reaction_checks(
        root, NOW + timedelta(days=60), lambda: [], broken
    )
    assert lines[1].ready is False and "failed" in lines[1].detail

    # A damaged capture file is a PROBLEM line, never a crash of the daily check.
    (root / "announcements.jsonl").write_text('{"tag": "markets"}\n', "utf-8")
    lines = daily_check.event_reaction_checks(root, NOW, lambda: [], broken)
    assert lines[1].ready is False and lines[1].detail.startswith("not run (KeyError")


# --- the endpoint -----------------------------------------------------------------


def client() -> TestClient:
    app = create_app(
        settings=AppSettings(
            environment=DeploymentEnvironment.TEST, mode=OperatingMode.RESEARCH
        )
    )
    return TestClient(app, base_url="http://127.0.0.1")


def test_reactions_endpoint_summary(tmp_path: Path, monkeypatch):
    root = tmp_path / "events"
    event_reactions.capture_announcements(root, lambda: ITEMS, NOW)
    event_reactions.run_reactions(
        root, load_calendar(), lambda url, params: synthetic_klines(params), NOW
    )
    monkeypatch.setenv(ROOT_ENV, str(tmp_path))
    with client() as api:
        response = api.get(URL)
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "RECORDED" and body["records_total"] == 2
    assert body["descriptive_only"] is True
    assert "publish time" in body["time_note"]
    assert (
        body["minimums"]["fomc_press"] == 8
        and body["minimums"]["binance_maintenance"] == 12
    )
    btc = next(
        g
        for g in body["summary"]
        if (g["event_type"], g["market"]) == ("ppi", "BTCUSDT")
    )
    assert btc == {
        "event_type": "ppi",
        "market": "BTCUSDT",
        "window": "+1h",
        "n": 1,
        "minimum": 12,
        "average_1h_range": "0.020000000000",
        "baseline_median": "0.020000000000",
        "baseline_n": 1,
        "status": "too few to conclude (need 12)",
    }
    assert body["last_announcement_run"]["status"] == "AVAILABLE"
    assert body["authority"]["execution_authorized"] is False
    with client() as api:
        only = api.get(
            URL, params={"event_type": "binance_maintenance", "limit": 1}
        ).json()
    assert [e["event_id"] for e in only["events"]] == ["binance-" + "a" * 32]
    assert {g["event_type"] for g in only["summary"]} == {"binance_maintenance"}


def test_reactions_endpoint_fails_closed(tmp_path: Path, monkeypatch):
    monkeypatch.delenv(ROOT_ENV, raising=False)
    with client() as api:
        assert api.get(URL).json()["code"] == "EVENT_REACTIONS_NOT_CONFIGURED"
    monkeypatch.setenv(ROOT_ENV, str(tmp_path))
    with client() as api:
        assert api.get(URL).json()["status"] == "NO_RECORDS_YET"
    (tmp_path / "events").mkdir()
    (tmp_path / "events" / "reactions.jsonl").write_text(
        '{"record_version": "x"}\n', "utf-8"
    )
    with client() as api:
        response = api.get(URL)
    assert response.status_code == 422
    assert response.json()["code"] == "EVENT_REACTIONS_INVALID"


def test_docker_gate_allows_the_origin_less_get(docker_environment):  # noqa: F811
    secret = docker_environment["LOCAL_PROXY_SECRET"]
    settings = load_docker_local_settings(load_app_settings())

    def scope(path: str, method: str = "GET") -> dict:
        return {
            "type": "http",
            "method": method,
            "path": path,
            "headers": [
                (b"host", b"127.0.0.1:5173"),
                (PROXY_HEADER.encode(), secret.encode()),
            ],
        }

    assert settings.accepts(Request(scope(URL)))
    assert not settings.accepts(Request(scope(URL, "POST")))
    assert not settings.accepts(Request(scope(f"{URL}/extra")))
