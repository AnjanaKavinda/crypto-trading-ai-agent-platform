"""Focused tests for today's Fear & Greed Index on the desk (#516, owner-answer:fear-greed).

Every vendor response here is a SYNTHETIC fixture in the shape of the
alternative.me ``/fng/`` answer; no network is used.
"""

from __future__ import annotations

from datetime import UTC, datetime

import httpx
import pytest
from fastapi.testclient import TestClient
from starlette.requests import Request
from test_docker_local import docker_environment  # noqa: F401
from trading_platform_api import events_api
from trading_platform_api.config import (
    AppSettings,
    DeploymentEnvironment,
    OperatingMode,
    load_app_settings,
)
from trading_platform_api.docker_local import PROXY_HEADER, load_docker_local_settings
from trading_platform_api.main import create_app
from trading_platform_api.research import fear_greed_today

URL = "/api/research/events/fear-greed"
TODAY = datetime(2026, 12, 21, tzinfo=UTC)
DAY = 86_400


def payload(*entries: tuple[object, object, object]) -> dict:
    """SYNTHETIC: (value, label, timestamp) per entry, newest first like the vendor."""
    return {
        "name": "Fear and Greed Index",
        "data": [
            {
                "value": value,
                "value_classification": label,
                "timestamp": stamp,
                "time_until_update": "3600",
            }
            for value, label, stamp in entries
        ],
        "metadata": {"error": None},
    }


STAMP = int(TODAY.timestamp())
OK = payload(("23", "Extreme Fear", str(STAMP)), ("41", "Fear", str(STAMP - DAY)))


@pytest.fixture(autouse=True)
def _fresh(monkeypatch):
    events_api._FEAR_GREED_CACHE.clear()
    monkeypatch.delenv(events_api.FEAR_GREED_ENV, raising=False)
    yield
    events_api._FEAR_GREED_CACHE.clear()


def serve(monkeypatch, handler) -> list[httpx.Request]:
    seen: list[httpx.Request] = []

    def record(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return handler(request)

    monkeypatch.setattr(
        events_api,
        "fear_greed_client",
        lambda: httpx.AsyncClient(transport=httpx.MockTransport(record)),
    )
    return seen


def at(monkeypatch, moment: datetime) -> None:
    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):  # type: ignore[override]
            return moment

    monkeypatch.setattr(events_api, "datetime", Clock)


def client() -> TestClient:
    app = create_app(
        settings=AppSettings(
            environment=DeploymentEnvironment.TEST, mode=OperatingMode.RESEARCH
        )
    )
    return TestClient(app, base_url="http://127.0.0.1")


def test_today_value_and_label_are_served_as_information(monkeypatch):
    seen = serve(monkeypatch, lambda request: httpx.Response(200, json=OK))
    at(monkeypatch, TODAY.replace(hour=9))
    with client() as api:
        response = api.get(URL)
    body = response.json()
    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    assert (body["status"], body["reason"], body["detail"]) == ("AVAILABLE", None, None)
    assert body["today"] == {
        "value": 23,
        "label": "Extreme Fear",
        "day": "2026-12-21",
        "stamped_at": "2026-12-21T00:00:00Z",
    }
    assert body["previous"]["value"] == 41 and body["previous"]["day"] == "2026-12-20"
    assert "not a signal" in body["label"]
    assert body["source"]["keyless"] is True
    assert set(body["authority"].values()) == {False}
    assert len(seen) == 1 and seen[0].url.host == "api.alternative.me"
    assert seen[0].url.params["limit"] == "7"


# SYNTHETIC: seven days, newest first (values and labels made up).
WEEK = [
    (str(v), label, str(STAMP - i * DAY))
    for i, (v, label) in enumerate(
        [
            (23, "Extreme Fear"),
            (41, "Fear"),
            (50, "Neutral"),
            (60, "Greed"),
            (80, "Extreme Greed"),
            (44, "Fear"),
            (52, "Neutral"),
        ]
    )
]


def test_recent_lists_the_vendors_last_7_days_marked_display_only(monkeypatch):
    seen = serve(monkeypatch, lambda request: httpx.Response(200, json=payload(*WEEK)))
    at(monkeypatch, TODAY.replace(hour=9))
    with client() as api:
        body = api.get(URL).json()
    assert len(seen) == 1  # the same request as today's value
    assert body["recent"]["label"] == "vendor history — display only"
    assert [(i["day"], i["value"], i["label"]) for i in body["recent"]["items"]] == [
        ("2026-12-21", 23, "Extreme Fear"),
        ("2026-12-20", 41, "Fear"),
        ("2026-12-19", 50, "Neutral"),
        ("2026-12-18", 60, "Greed"),
        ("2026-12-17", 80, "Extreme Greed"),
        ("2026-12-16", 44, "Fear"),
        ("2026-12-15", 52, "Neutral"),
    ]
    assert body["today"]["value"] == 23 and body["previous"]["value"] == 41


def test_one_bad_value_in_the_week_refuses_the_whole_answer(monkeypatch):
    week = [*WEEK[:5], ("4.5", "Fear", WEEK[5][2]), WEEK[6]]  # SYNTHETIC bad day 6
    serve(monkeypatch, lambda request: httpx.Response(200, json=payload(*week)))
    at(monkeypatch, TODAY.replace(hour=9))
    with client() as api:
        body = api.get(URL).json()
    assert (body["status"], body["reason"]) == (
        "UNAVAILABLE",
        "FEAR_GREED_UNEXPECTED_SHAPE",
    )
    assert body["today"] is None and body["recent"]["items"] == []


def test_a_stale_answer_shows_no_recent_values(monkeypatch):
    serve(monkeypatch, lambda request: httpx.Response(200, json=payload(*WEEK)))
    at(monkeypatch, TODAY.replace(day=22, hour=2))
    with client() as api:
        body = api.get(URL).json()
    assert body["status"] == "STALE" and body["recent"]["items"] == []
    assert body["recent"]["label"] == "vendor history — display only"


def test_reads_are_cached(monkeypatch):
    seen = serve(monkeypatch, lambda request: httpx.Response(200, json=OK))
    at(monkeypatch, TODAY.replace(hour=9))
    with client() as api:
        api.get(URL)
        api.get(URL)
    assert len(seen) == 1


@pytest.mark.parametrize(
    ("moment", "status"),
    [
        (TODAY.replace(hour=23, minute=59), "AVAILABLE"),
        (TODAY.replace(day=22, hour=0, minute=59), "AVAILABLE"),
        (TODAY.replace(day=22, hour=1), "STALE"),
    ],
)
def test_a_value_without_a_newer_one_after_01_utc_is_stale(monkeypatch, moment, status):
    serve(monkeypatch, lambda request: httpx.Response(200, json=OK))
    at(monkeypatch, moment)
    with client() as api:
        body = api.get(URL).json()
    assert body["status"] == status
    if status == "STALE":
        assert body["reason"] == "FEAR_GREED_STALE"
        assert body["today"] is None and body["previous"] is None
        assert "2026-12-21" in body["detail"]


@pytest.mark.parametrize(
    ("handler", "reason"),
    [
        (lambda r: httpx.Response(503, text="busy"), "FEAR_GREED_HTTP_ERROR"),
        (lambda r: httpx.Response(200, text="<html>"), "FEAR_GREED_UNEXPECTED_SHAPE"),
        (
            lambda r: httpx.Response(200, json={"data": [], "metadata": {}}),
            "FEAR_GREED_UNEXPECTED_SHAPE",
        ),
        (
            lambda r: httpx.Response(
                200, json={"data": [], "metadata": {"error": "limit"}}
            ),
            "FEAR_GREED_VENDOR_ERROR",
        ),
        (
            lambda r: httpx.Response(
                200, json=payload(("101", "Extreme Greed", STAMP))
            ),
            "FEAR_GREED_UNEXPECTED_SHAPE",
        ),
        (
            lambda r: httpx.Response(200, json=payload(("50", "Calm", STAMP))),
            "FEAR_GREED_UNEXPECTED_SHAPE",
        ),
        (
            lambda r: httpx.Response(200, json=payload(("4.5", "Extreme Fear", STAMP))),
            "FEAR_GREED_UNEXPECTED_SHAPE",
        ),
        (
            lambda r: httpx.Response(
                200, json=payload(("50", "Neutral", STAMP + 2 * DAY))
            ),
            "FEAR_GREED_UNEXPECTED_SHAPE",
        ),
        (
            lambda r: httpx.Response(
                200,
                json=payload(("50", "Neutral", STAMP), ("52", "Neutral", STAMP + 60)),
            ),
            "FEAR_GREED_UNEXPECTED_SHAPE",
        ),
    ],
)
def test_failures_fail_closed_with_a_reason(monkeypatch, handler, reason):
    serve(monkeypatch, handler)
    at(monkeypatch, TODAY.replace(hour=9))
    with client() as api:
        body = api.get(URL).json()
    assert (body["status"], body["reason"]) == ("UNAVAILABLE", reason)
    assert body["today"] is None and body["previous"] is None
    assert body["detail"].startswith("Fear & Greed unavailable — ")


def test_unreachable_and_timeout(monkeypatch):
    def unreachable(request):
        raise httpx.ConnectError("SYNTHETIC: no route", request=request)

    serve(monkeypatch, unreachable)
    with client() as api:
        assert api.get(URL).json()["reason"] == "FEAR_GREED_UNREACHABLE"
    events_api._FEAR_GREED_CACHE.clear()

    def slow(request):
        raise httpx.ReadTimeout("SYNTHETIC: slow", request=request)

    serve(monkeypatch, slow)
    with client() as api:
        assert api.get(URL).json()["reason"] == "FEAR_GREED_TIMEOUT"


def test_disabled_reads_nothing(monkeypatch):
    seen = serve(monkeypatch, lambda request: httpx.Response(200, json=OK))
    monkeypatch.setenv(events_api.FEAR_GREED_ENV, "disabled")
    with client() as api:
        body = api.get(URL).json()
    assert (body["status"], body["reason"]) == ("UNAVAILABLE", "FEAR_GREED_DISABLED")
    assert body["fetched_at"] is None and seen == []


def test_only_in_local_research_mode():
    app = create_app(
        settings=AppSettings(
            environment=DeploymentEnvironment.TEST, mode=OperatingMode.PAPER
        )
    )
    with TestClient(app, base_url="http://127.0.0.1") as api:
        assert api.get(URL).status_code == 403


def test_staleness_follows_the_utc_day_not_the_stamp_time():
    """A value stamped late in its UTC day is still stale at 01:00 the next day."""
    late = fear_greed_today.Reading(50, "Neutral", TODAY.replace(hour=20))
    assert (
        fear_greed_today.stale_reason(late, TODAY.replace(day=22, hour=0, minute=59))
        is None
    )
    assert (
        fear_greed_today.stale_reason(late, TODAY.replace(day=22, hour=1)) is not None
    )


def test_parse_accepts_numbers_as_well_as_strings():
    found = fear_greed_today.parse_readings(
        payload((75, "Greed", STAMP - DAY), (80, "Extreme Greed", STAMP)), TODAY
    )
    assert [(r.value, r.label) for r in found] == [(80, "Extreme Greed"), (75, "Greed")]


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
