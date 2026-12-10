"""Focused tests for EX5 research perpetuals and Futures intervals (#623).

Every response here is a labelled SYNTHETIC public response (in-memory httpx
transport); nothing reaches Binance and no value is real.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
import pytest
from test_futures_api import _clear_cache  # noqa: F401  (autouse fixture)
from trading_platform_api import futures_api
from trading_platform_api.research.candles import CandleDataError
from trading_platform_api.research.futures_data import (
    DATA_SYMBOLS,
    DEFAULT_FUNDING_SOURCE,
    FUTURES_INTERVALS,
    HOUR_MS,
    RESEARCH_PERP_SYMBOLS,
    SYMBOLS,
    fetch_futures_data,
    first_open_ms,
    max_halt_candles,
    validate_rows,
)
from trading_platform_api.timeframes import SPOT_TIMEFRAMES, is_aligned

LISTED = datetime(2026, 1, 5, 2, 10, tzinfo=UTC)  # SYNTHETIC listing time
FIRST_1H = int(datetime(2026, 1, 5, 3, tzinfo=UTC).timestamp() * 1000)
FIRST_15M = int(datetime(2026, 1, 5, 2, 15, tzinfo=UTC).timestamp() * 1000)
NOW = datetime(2026, 1, 6, 3, 10, tzinfo=UTC)  # 24 closed hours after FIRST_1H
END = int(datetime(2026, 1, 6, 3, tzinfo=UTC).timestamp() * 1000)
M15 = 15 * 60 * 1000


def perp_client(
    symbol: str = "DOGEUSDT",
    *,
    reported: int | None = None,
    extra_funding: tuple[int, ...] = (),
    seen: list[httpx.Request] | None = None,
) -> httpx.Client:
    """SYNTHETIC Binance USD-M public responses for one listed perpetual."""

    def response(request: httpx.Request) -> httpx.Response:
        assert request.method == "GET" and "X-MBX-APIKEY" not in request.headers
        if seen is not None:
            seen.append(request)
        path = request.url.path
        assert path.startswith("/fapi/"), "a research perpetual has no Spot leg"
        if path.endswith("exchangeInfo"):
            item = {
                "symbol": symbol,
                "contractType": "PERPETUAL",
                "quoteAsset": "USDT",
                "status": "TRADING",
                "onboardDate": int(LISTED.timestamp() * 1000),
            }
            return httpx.Response(200, json={"symbols": [item]})
        if path.endswith("fundingInfo"):
            listed = (
                []
                if reported is None
                else [{"symbol": symbol, "fundingIntervalHours": reported}]
            )
            return httpx.Response(200, json=listed)
        cursor = int(request.url.params["startTime"])
        if path.endswith("fundingRate"):
            step = (reported or 8) * HOUR_MS
            first = FIRST_1H + (-FIRST_1H) % step  # first settlement on the grid
            times = [*range(first, END, step), *extra_funding]
            rows = [
                {"symbol": symbol, "fundingTime": at, "fundingRate": "0.0001"}
                for at in sorted(times)
                if at >= cursor
            ]
            return httpx.Response(200, json=rows)
        interval = request.url.params["interval"]
        step = M15 if interval == "15m" else HOUR_MS
        premium = path.endswith("premiumIndexKlines")
        rows = [
            [
                at,
                *(("0.0001",) * 4 if premium else ("0.31", "0.32", "0.30", "0.315")),
                "0" if premium else "1000",
                at + step - 1,
            ]
            for at in range(
                first_open_ms(interval, int(LISTED.timestamp() * 1000)), END, step
            )
            if at >= cursor
        ]
        return httpx.Response(200, json=rows)

    return httpx.Client(transport=httpx.MockTransport(response))


def fetch(
    client: httpx.Client, symbol: str = "DOGEUSDT", **kw: object
) -> dict[str, str]:
    return fetch_futures_data(
        symbol=symbol,
        start=datetime(2025, 1, 1, tzinfo=UTC),
        now=NOW,
        client=client,
        pause_seconds=0,
        **kw,  # type: ignore[arg-type]
    )


def test_research_perps_are_data_symbols_not_carry_symbols() -> None:
    assert set(RESEARCH_PERP_SYMBOLS) == {
        "DOGEUSDT",
        "ADAUSDT",
        "AVAXUSDT",
        "LINKUSDT",
        "LTCUSDT",
        "DOTUSDT",
        "TRXUSDT",
        "BCHUSDT",
    }
    assert set(RESEARCH_PERP_SYMBOLS) <= set(DATA_SYMBOLS)
    assert not set(RESEARCH_PERP_SYMBOLS) & set(SYMBOLS)
    assert FUTURES_INTERVALS == SPOT_TIMEFRAMES and "15m" in FUTURES_INTERVALS


def test_unlisted_research_perp_uses_the_recorded_8h_default() -> None:
    """owner-answer:EX5-funding-default: fundingInfo does not list DOGEUSDT, so
    funding is validated on Binance's default 8h and the file says so."""
    with perp_client() as client:
        documents = fetch(client)
    assert set(documents) == {"klines", "premium", "funding"}
    header = documents["funding"].split("\n", 1)[0]
    assert "interval=8h" in header
    assert f"funding_interval_source={DEFAULT_FUNDING_SOURCE}" in header
    assert "listed_at=2026-01-05T02:10:00Z" in header
    assert "first_candle=2026-01-05T03:00:00Z" in header
    assert documents["klines"].split("\n")[2].startswith(str(FIRST_1H))


def test_reported_interval_still_comes_from_funding_info() -> None:
    with perp_client(reported=4) as client:
        header = fetch(client)["funding"].split("\n", 1)[0]
    assert "interval=4h" in header
    assert "funding_interval_source=binance-fundingInfo" in header


def test_unlisted_perp_accepts_only_on_the_hour_extra_settlements() -> None:
    on_hour = FIRST_1H + 7 * HOUR_MS  # between the 08:00 and 16:00 settlements
    with perp_client(extra_funding=(on_hour,)) as client:
        documents = fetch(client)
    assert str(on_hour) in documents["funding"]
    off_grid = FIRST_1H + 7 * HOUR_MS + 30 * 60 * 1000
    with (
        perp_client(extra_funding=(off_grid,)) as client,
        pytest.raises(CandleDataError),
    ):
        fetch(client)


def test_15m_candles_start_at_the_listing_and_stop_before_the_forming_one() -> None:
    seen: list[httpx.Request] = []
    with perp_client(seen=seen) as client:
        documents = fetch(client, interval="15m")
    klines = documents["klines"]
    assert "interval=15m" in klines.split("\n", 1)[0]
    assert "first_candle=2026-01-05T02:15:00Z" in documents["funding"]
    rows = [line for line in klines.split("\n")[2:] if line]
    assert rows[0].startswith(str(FIRST_15M))
    assert int(rows[-1].split(",")[0]) == END - M15
    assert len(rows) == (END - FIRST_15M) // M15
    kline_calls = [r for r in seen if r.url.path.endswith("/klines")]
    assert kline_calls and all(r.url.params["interval"] == "15m" for r in kline_calls)


def test_carry_symbol_off_1h_has_no_spot_leg() -> None:
    """At 15m the carry Spot leg and common-halt rule do not apply."""
    with perp_client("BTCUSDT") as client:
        documents = fetch_futures_data(
            symbol="BTCUSDT",
            start=datetime.fromtimestamp(FIRST_1H / 1000, UTC),
            now=NOW,
            client=client,
            pause_seconds=0,
            interval="15m",
        )
    assert "spot" not in documents


def test_interval_grid_and_halt_limit() -> None:
    assert max_halt_candles("15m") == 12 and max_halt_candles("1h") == 3
    assert max_halt_candles("4h") == 0
    wednesday = int(datetime(2026, 1, 7, 5, tzinfo=UTC).timestamp() * 1000)
    weekly = first_open_ms("1w", wednesday)
    assert is_aligned("1w", weekly // 1000) and weekly >= wednesday
    assert weekly - wednesday < 7 * 24 * HOUR_MS
    three_day = first_open_ms("3d", wednesday)
    assert is_aligned("3d", three_day // 1000) and three_day >= wednesday

    def rows(skip: range) -> list[list[str]]:
        return [
            [str(at), "1", "1", "1", "1", "1", str(at + M15 - 1)]
            for n, at in enumerate(range(FIRST_15M, FIRST_15M + 40 * M15, M15))
            if n not in skip
        ]

    window = {"start_ms": FIRST_15M, "end_ms": FIRST_15M + 40 * M15}
    events = validate_rows(
        rows(range(10, 22)),
        symbol="DOGEUSDT",
        dataset="klines",
        interval="15m",
        **window,
    )
    assert any("12 missing candle(s)" in event for event in events)
    with pytest.raises(CandleDataError):
        validate_rows(
            rows(range(10, 23)),
            symbol="DOGEUSDT",
            dataset="klines",
            interval="15m",
            **window,
        )


def test_unsupported_interval_fails_closed() -> None:
    with perp_client() as client, pytest.raises(CandleDataError, match="interval"):
        fetch(client, interval="1M")


def test_api_serves_a_research_perp_at_15m(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from test_signal_engine import FakeSpot
    from test_spot_research_api import client_for

    with perp_client() as client:
        documents = fetch(client, interval="15m", include_mark=True)
    folder = tmp_path / "um-futures"
    folder.mkdir()
    for name, document in documents.items():
        interval = document.split(" interval=", 1)[1].split()[0]
        (folder / f"DOGEUSDT_{name}_{interval}.csv").write_text(
            document, encoding="utf-8", newline="\n"
        )
    monkeypatch.setenv(futures_api.ROOT_ENV, str(tmp_path))
    with client_for(FakeSpot()) as api:  # type: ignore[arg-type]
        listed = api.get("/api/research/futures/symbols").json()
        assert "DOGEUSDT" in listed["symbols"] and "15m" in listed["intervals"]
        body = api.get(
            "/api/research/futures/DOGEUSDT", params={"limit": 8, "interval": "15m"}
        )
        assert body.status_code == 200, body.text
        data = body.json()
        assert data["interval"] == "15m" and len(data["perp_candles"]) == 8
        first = data["perp_candles"][0]
        opened = datetime.fromisoformat(first["open_time"].replace("Z", "+00:00"))
        closed = datetime.fromisoformat(first["close_time"].replace("Z", "+00:00"))
        assert closed - opened == timedelta(minutes=15)
        funding = next(p for p in data["provenance"] if p["dataset"] == "funding")
        assert funding["funding_interval_source"] == DEFAULT_FUNDING_SOURCE
        # The 1h file was not fetched: fail closed, nothing guessed.
        assert api.get("/api/research/futures/DOGEUSDT").status_code == 404
        bad = api.get("/api/research/futures/DOGEUSDT", params={"interval": "1M"})
        assert bad.status_code == 422
        assert bad.json()["code"] == "FUTURES_INTERVAL_UNSUPPORTED"


def test_cli_rejects_a_non_tf1_futures_interval(
    capsys: pytest.CaptureFixture[str],
) -> None:
    from trading_platform_api.research.__main__ import main

    code = main(
        [
            "fetch",
            "--market",
            "um-futures",
            "--timeframe",
            "1M",
            "--symbols",
            "DOGEUSDT",
        ]
    )
    assert code == 2
    assert "15m" in capsys.readouterr().err
