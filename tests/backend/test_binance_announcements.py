"""Focused tests for the best-effort Binance announcements reader (#516, PR 2).

``owner-answer:event-calendar-defaults``. Every response here is a SYNTHETIC
fixture in the shape of the binance.com list; no network is used.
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
from trading_platform_api.research.announcements import (
    ALL_USDM,
    LIST_PATH,
    USDM_UNNAMED,
    affected_markets,
)

URL = "/api/research/events/announcements"
T0 = int(datetime(2026, 12, 14, 10, 0, tzinfo=UTC).timestamp() * 1000)

# SYNTHETIC titles and codes, one list per catalog.
ARTICLES = {
    48: [("a" * 32, "Binance Futures Will Launch USDⓈ-M XYZUSDT Perpetual", T0)],
    49: [("b" * 32, "Binance Will Adjust the Leverage of BTCUSDT and ETHUSDT", T0 + 1)],
    157: [("c" * 32, "Binance Futures Scheduled System Maintenance", T0 + 2)],
    161: [("d" * 32, "Binance Will Delist DOGE/BTC and XAU Spot Pairs", T0 + 3)],
}


def payload(catalog_id: int, articles=None) -> dict:
    rows = ARTICLES[catalog_id] if articles is None else articles
    return {
        "code": "000000",
        "data": {
            "catalogs": [
                {
                    "catalogId": catalog_id,
                    "catalogName": f"SYNTHETIC catalog {catalog_id}",
                    "articles": [
                        {"code": code, "title": title, "releaseDate": released}
                        for code, title, released in rows
                    ],
                }
            ]
        },
        "success": True,
    }


@pytest.fixture(autouse=True)
def _fresh(monkeypatch):
    events_api._ANNOUNCEMENTS_CACHE.clear()
    monkeypatch.delenv(events_api.ANNOUNCEMENTS_ENV, raising=False)
    yield
    events_api._ANNOUNCEMENTS_CACHE.clear()


def serve(monkeypatch, handler) -> list[httpx.Request]:
    seen: list[httpx.Request] = []

    def record(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return handler(request)

    monkeypatch.setattr(
        events_api,
        "announcement_client",
        lambda: httpx.AsyncClient(transport=httpx.MockTransport(record)),
    )
    return seen


def ok(request: httpx.Request) -> httpx.Response:
    return httpx.Response(200, json=payload(int(request.url.params["catalogId"])))


def client() -> TestClient:
    app = create_app(
        settings=AppSettings(
            environment=DeploymentEnvironment.TEST, mode=OperatingMode.RESEARCH
        )
    )
    return TestClient(app, base_url="http://127.0.0.1")


@pytest.mark.parametrize(
    ("title", "affects"),
    [
        (
            "Binance Will Adjust the Leverage of BTCUSDT and ETHUSDT",
            ("BTCUSDT", "ETHUSDT"),
        ),
        ("Notice on SOL/USDT and XRP Margin Tiers", ("SOLUSDT", "XRPUSDT")),
        ("Binance Will List Dogecoin Options", ("DOGEUSDT",)),
        ("XAUUSDT Perpetual Trading Hours Update", ("XAUUSDT",)),
        ("BNB Smart Chain Network Upgrade", ("BNBUSDT",)),
        ("Binance Will Delist BTCDOMUSDT and 1000BTCUSDT", ()),  # longer tickers
        ("WBTC and SOLV Deposits Resume", ()),
        ("Binance Will Delist ABC/BTC and ABC/ETH Spot Pairs", ()),  # quotes only
        ("USDⓈ-M Futures System Upgrade on 2026-12-20", (ALL_USDM,)),
        ("Binance Futures Scheduled System Maintenance", (ALL_USDM,)),
        ("Wallet Maintenance for the ABC Network", ()),  # not futures
        # v2 (owner review of #736). Real catalog-49 title, 2026-12-15:
        (
            "Updates on Tick Size for Multiple USDⓈ-M Perpetual Futures Contracts",
            (USDM_UNNAMED,),
        ),
        # SYNTHETIC titles:
        (
            "Binance Futures Will Update Margin Tiers of Several Contracts",
            (USDM_UNNAMED,),
        ),
        (
            "Binance Futures Will Delist Multiple USDⓈ-M Perpetual Contracts",
            (USDM_UNNAMED,),
        ),
        ("Binance Futures Will Update the Leverage of ABCUSDT", ()),  # other coin named
        ("Binance Futures Will Update Margin Tiers of BTCUSDT", ("BTCUSDT",)),
        ("Binance Futures Will Launch USDⓈ-M Gold Perpetual Contract", ("XAUUSDT",)),
        ("Tether Gold (XAUT) Deposits Resume", ("XAUUSDT",)),  # name match by rule
        ("Binance Will List XYZ", ()),
    ],
)
def test_tag_rule(title, affects):
    assert affected_markets(title) == affects


def test_announcements_are_read_tagged_and_labelled_best_effort(monkeypatch):
    seen = serve(monkeypatch, ok)
    with client() as api:
        response = api.get(URL)
    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    body = response.json()
    assert body["status"] == "AVAILABLE"
    assert body["best_effort"] is True
    assert body["source"]["documented"] is False and body["source"]["keyless"] is True
    assert body["label"] == "RESEARCH — News, not evidence"
    assert body["authority"]["execution_authorized"] is False
    # Newest first; each tagged.
    assert [(i["id"][0], i["tag"], i["tag_label"]) for i in body["items"]] == [
        ("d", "markets", "DOGEUSDT, XAUUSDT"),
        ("c", "all_usdm", ALL_USDM),
        ("b", "markets", "BTCUSDT, ETHUSDT"),
        ("a", "none_of_yours", "none of yours"),
    ]
    assert body["items"][0]["link"] == (
        "https://www.binance.com/en/support/announcement/" + "d" * 32
    )
    assert body["items"][0]["category"] == "delisting"
    # Public, keyless, read-only GETs to the one list path only.
    assert sorted(int(r.url.params["catalogId"]) for r in seen) == [48, 49, 157, 161]
    for request in seen:
        assert request.method == "GET"
        assert request.url.host == "www.binance.com"
        assert request.url.path == LIST_PATH
        assert "x-mbx-apikey" not in request.headers
        assert "signature" not in request.url.params
        assert "cookie" not in request.headers


def test_reads_are_cached(monkeypatch):
    seen = serve(monkeypatch, ok)
    with client() as api:
        api.get(URL)
        body = api.get(URL, params={"limit": 1}).json()
    assert len(seen) == 4
    assert len(body["items"]) == 1


@pytest.mark.parametrize(
    ("handler", "reason"),
    [
        (lambda r: httpx.Response(403, text="denied"), "ANNOUNCEMENTS_HTTP_ERROR"),
        (
            lambda r: httpx.Response(200, text="<html>"),
            "ANNOUNCEMENTS_UNEXPECTED_SHAPE",
        ),
        (
            lambda r: httpx.Response(200, json={"code": "100001", "data": None}),
            "ANNOUNCEMENTS_UNEXPECTED_SHAPE",
        ),
        (
            lambda r: httpx.Response(
                200, json=payload(int(r.url.params["catalogId"]), [("x" * 32, "", T0)])
            ),
            "ANNOUNCEMENTS_UNEXPECTED_SHAPE",
        ),
        (
            lambda r: httpx.Response(
                200,
                json=payload(int(r.url.params["catalogId"]), [("x" * 32, "T", "soon")]),
            ),
            "ANNOUNCEMENTS_UNEXPECTED_SHAPE",
        ),
    ],
)
def test_failures_fail_closed_with_a_reason(monkeypatch, handler, reason):
    serve(monkeypatch, handler)
    with client() as api:
        response = api.get(URL)
    assert response.status_code == 200  # never blocks the desk
    body = response.json()
    assert body["status"] == "UNAVAILABLE"
    assert body["reason"] == reason
    assert body["detail"].startswith("Announcements unavailable — ")
    assert body["items"] == []
    assert body["best_effort"] is True


def test_one_failing_catalog_refuses_the_whole_list(monkeypatch):
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.params["catalogId"] == "161":
            return httpx.Response(503)
        return ok(request)

    serve(monkeypatch, handler)
    with client() as api:
        body = api.get(URL).json()
    assert (body["status"], body["items"]) == ("UNAVAILABLE", [])
    assert "catalog 161: HTTP 503" in body["detail"]


def test_unreachable_and_timeout(monkeypatch):
    def unreachable(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("no route", request=request)

    serve(monkeypatch, unreachable)
    with client() as api:
        assert api.get(URL).json()["reason"] == "ANNOUNCEMENTS_UNREACHABLE"
    events_api._ANNOUNCEMENTS_CACHE.clear()

    def slow(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("slow", request=request)

    serve(monkeypatch, slow)
    with client() as api:
        assert api.get(URL).json()["reason"] == "ANNOUNCEMENTS_TIMEOUT"


def test_disabled_reads_nothing(monkeypatch):
    seen = serve(monkeypatch, ok)
    monkeypatch.setenv(events_api.ANNOUNCEMENTS_ENV, "disabled")
    with client() as api:
        body = api.get(URL).json()
    assert (body["status"], body["reason"]) == ("UNAVAILABLE", "ANNOUNCEMENTS_DISABLED")
    assert seen == []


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


def test_unnamed_usdm_contract_change_is_served_as_open_to_check(monkeypatch):
    real = "Updates on Tick Size for Multiple USDⓈ-M Perpetual Futures Contracts"

    def handler(request: httpx.Request) -> httpx.Response:
        catalog = int(request.url.params["catalogId"])
        rows = [("e" * 32, real, T0 + 9)] if catalog == 49 else []
        return httpx.Response(200, json=payload(catalog, rows))

    serve(monkeypatch, handler)
    with client() as api:
        body = api.get(URL).json()
    assert body["tag_rule_version"] == "announcement-tags-v2"
    [item] = body["items"]
    assert (item["tag"], item["tag_label"]) == ("usdm_unnamed", USDM_UNNAMED)
    assert item["affects"] == [USDM_UNNAMED]
