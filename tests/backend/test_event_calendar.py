"""Focused tests for the event calendar and GET /api/research/events/upcoming.

#516 ``owner-answer:event-calendar-defaults``. The committed calendar file is
checked as it is; every other calendar here is a SYNTHETIC fixture.
"""

from __future__ import annotations

import json
from collections import Counter
from datetime import UTC, datetime, timedelta
from pathlib import Path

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
from trading_platform_api.docker_local import (
    PROXY_HEADER,
    load_docker_local_settings,
)
from trading_platform_api.main import create_app
from trading_platform_api.research import event_calendar
from trading_platform_api.research.event_calendar import (
    EventCalendarError,
    load_calendar,
    parse_calendar,
)

URL = "/api/research/events/upcoming"


def client() -> TestClient:
    app = create_app(
        settings=AppSettings(
            environment=DeploymentEnvironment.TEST, mode=OperatingMode.RESEARCH
        )
    )
    return TestClient(app, base_url="http://127.0.0.1")


def _lines() -> list[dict]:
    return [
        json.loads(line)
        for line in event_calendar.CALENDAR_PATH.read_text("utf-8").splitlines()
    ]


def _encode(records: list[dict]) -> bytes:
    return "".join(json.dumps(r) + "\n" for r in records).encode()


# --- the committed calendar --------------------------------------------------


# The sha256 of every calendar that was ever in use. Add a new one; never take one out:
# old signals are read by the file that counted then.
EVERY_CALENDAR = {
    "2a88ac67580a86dd7f8e9fc021f595a75ec4ae628fe31af1c44025c852475cdd",  # pragma: allowlist secret
}


def test_every_calendar_that_was_in_use_is_kept_with_the_day_it_counts_from():
    days = [day for day, _ in event_calendar.IN_USE]
    read = [load_calendar(path) for _, path in event_calendar.IN_USE]
    assert days == sorted(set(days))
    assert event_calendar.IN_USE[-1][1] == event_calendar.CALENDAR_PATH
    assert {one.sha256 for one in read} == EVERY_CALENDAR
    assert all(one.retrieved_at[:10] < day for one, day in zip(read, days, strict=True))
    first, now = event_calendar.calendars_in_use()[0], datetime(2027, 1, 5, tzinfo=UTC)
    second = (now, first[1])
    at = event_calendar.calendar_at
    assert at((first, second), now) is second[1]
    assert at((first,), first[0]) is first[1]
    assert at((first,), first[0] - timedelta(seconds=1)) is None


def test_committed_calendar_validates_and_matches_the_sources():
    calendar = load_calendar()
    counts = Counter(e.type for e in calendar.events)
    # BLS schedule pages: PPI 2026-12-15 + 12 of each in 2027; Fed: 7 decisions
    # in 2027 (Oct 26-27 is strategy-only, no December meeting).
    assert counts == {
        "cpi": 12,
        "nfp": 12,
        "ppi": 13,
        "fomc_decision": 7,
        "fomc_press": 7,
    }
    by_id = {e.id: e for e in calendar.events}
    # Winter (EST, UTC-5) and summer (EDT, UTC-4) are both explicit in the data.
    assert by_id["cpi-2027-01-13"].scheduled_utc == datetime(
        2027, 1, 13, 13, 30, tzinfo=UTC
    )
    assert by_id["cpi-2027-04-13"].scheduled_utc == datetime(
        2027, 4, 13, 12, 30, tzinfo=UTC
    )
    assert by_id["nfp-2027-11-05"].scheduled_utc == datetime(
        2027, 11, 5, 12, 30, tzinfo=UTC
    )
    assert by_id["fomc-decision-2027-03-17"].scheduled_utc == datetime(
        2027, 3, 17, 18, 0, tzinfo=UTC
    )
    assert by_id["fomc-press-2027-11-17"].scheduled_utc == datetime(
        2027, 11, 17, 19, 30, tzinfo=UTC
    )
    assert "fomc-decision-2027-10-27" not in by_id
    for event in calendar.events:
        if event.type.startswith("fomc"):
            assert (event.impact, event.time_basis) == ("high", "fed_practice")
        else:
            assert event.time_basis == "official_schedule"
            assert event.impact == ("medium" if event.type == "ppi" else "high")


# --- fail closed --------------------------------------------------------------


def _mutated(index: int, **changes) -> bytes:
    records = _lines()
    records[index] = {**records[index], **changes}
    return _encode(records)


@pytest.mark.parametrize(
    ("index", "changes", "message"),
    [
        (1, {"scheduled_utc": "2026-12-15T12:30:00Z"}, "is not"),  # wrong DST offset
        (1, {"type": "gdp"}, "unknown type"),
        (1, {"impact": "low"}, "unknown impact"),
        (1, {"time_basis": "fed_practice"}, "needs time_basis"),
        (1, {"source_url": "https://example.com/ppi"}, "source_url"),
        (1, {"superseded_by": "cpi-2027-01-13"}, "only for a cancelled"),
        (2, {"id": "ppi-2026-12-15"}, "duplicate"),
        (0, {"calendar_version": "event-calendar-v2"}, "version"),
    ],
)
def test_a_bad_line_refuses_the_whole_calendar(index, changes, message):
    with pytest.raises(EventCalendarError, match=message):
        parse_calendar(_mutated(index, **changes))


def test_out_of_order_events_are_refused():
    records = _lines()
    records[1], records[2] = records[2], records[1]
    with pytest.raises(EventCalendarError, match="time order"):
        parse_calendar(_encode(records))


def test_a_cancelled_event_is_kept_but_never_served_as_upcoming():
    records = _lines()
    records[1] = {**records[1], "status": "cancelled"}
    calendar = parse_calendar(_encode(records))
    moment = datetime(2026, 12, 15, 12, 0, tzinfo=UTC)
    assert any(e.id == "ppi-2026-12-15" for e in calendar.events)
    assert all(e.id != "ppi-2026-12-15" for e in calendar.upcoming(moment))


# --- the endpoint ---------------------------------------------------------------


def test_upcoming_at_a_moment_serves_countdown_and_warning():
    with client() as api:
        response = api.get(URL, params={"at": "2027-01-12T14:00:00Z", "limit": 3})
    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    body = response.json()
    assert body["label"] == "RESEARCH — News, not evidence"
    assert body["as_of_reference"] == "at"
    assert body["calendar"]["sha256"] == load_calendar().sha256
    assert [e["id"] for e in body["events"]] == [
        "cpi-2027-01-13",
        "ppi-2027-01-14",
        "fomc-decision-2027-01-27",
    ]
    nxt = body["next_high_impact"]
    assert nxt["id"] == "cpi-2027-01-13"
    assert nxt["seconds_to_event"] == 23 * 3600 + 30 * 60
    warning = body["decision_warning"]
    assert warning["level"] == "AMBER" and warning["blocking"] is False
    assert [e["id"] for e in warning["within_24h"]] == ["cpi-2027-01-13"]
    assert warning["within_60m"] == []
    assert body["authority"]["execution_authorized"] is False


def test_red_within_60_minutes_and_fed_practice_label():
    with client() as api:
        body = api.get(URL, params={"at": "2027-01-27T18:45:00Z"}).json()
    warning = body["decision_warning"]
    assert warning["level"] == "RED"
    assert [e["id"] for e in warning["within_60m"]] == [
        "fomc-decision-2027-01-27",
        "fomc-press-2027-01-27",
    ]
    assert warning["within_60m"][0]["time_basis_label"] == (
        "Fed practice, not official schedule"
    )


def test_a_ppi_alone_gives_no_warning():
    with client() as api:
        body = api.get(URL, params={"at": "2026-12-15T12:00:00Z"}).json()
    assert body["events"][0]["id"] == "ppi-2026-12-15"
    assert body["decision_warning"]["level"] == "NONE"


@pytest.mark.parametrize(
    ("at", "status", "code"),
    [
        ("2026-12-01T00:00:00Z", 422, "EVENT_CALENDAR_NOT_COVERED"),
        ("2028-01-02T00:00:00Z", 422, "EVENT_CALENDAR_NOT_COVERED"),
        ("2027-01-12T14:00:00", 422, "EVENT_AT_INVALID"),
        ("yesterday", 422, "EVENT_AT_INVALID"),
    ],
)
def test_upcoming_fails_closed(at, status, code):
    with client() as api:
        response = api.get(URL, params={"at": at})
    assert response.status_code == status
    assert response.json()["code"] == code


def test_an_invalid_calendar_file_is_503(monkeypatch, tmp_path: Path):
    broken = tmp_path / "event-calendar-v1.jsonl"
    broken.write_text('{"record": "header"}\n', "utf-8")
    monkeypatch.setattr(event_calendar, "CALENDAR_PATH", broken)
    monkeypatch.setattr(
        event_calendar, "load_calendar", lambda path=broken: load_calendar(path)
    )
    with client() as api:
        response = api.get(URL, params={"at": "2027-01-12T14:00:00Z"})
    assert response.status_code == 503
    assert response.json()["code"] == "EVENT_CALENDAR_INVALID"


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
