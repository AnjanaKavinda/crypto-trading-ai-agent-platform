"""Taker-buy volume kept in validated Spot and Futures candle files (#516).

Every response, row and figure here is SYNTHETIC (invented, labelled); the
fetches use a mock transport. No network, no real data.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import httpx
import pytest
from trading_platform_api.research.candles import (
    CSV_HEADER,
    CSV_HEADER_TAKER,
    CandleDataError,
    format_candle_csv,
    parse_candle_csv,
)
from trading_platform_api.research.fetch import fetch_klines
from trading_platform_api.research.futures_data import (
    HOUR_MS,
    dataset_document,
    fetch_futures_data,
)
from trading_platform_api.research.intraday_futures import check_file
from trading_platform_api.research.report import StudyError

START = datetime(2024, 1, 1, tzinfo=UTC)
BASE = int(START.timestamp() * 1000)
NOW = START + timedelta(hours=16, minutes=30)


def kline(i: int, *, taker: str = "0.4", full: bool = True) -> list:
    """A SYNTHETIC Binance kline array (12 fields, as Binance sends)."""
    row = [BASE + i * HOUR_MS, "100", "101", "99", "100", "1"]
    row += [BASE + (i + 1) * HOUR_MS - 1]
    if full:
        row += ["100", 7, taker, "40", "0"]
    return row


def client(*, taker: str = "0.4", full: bool = True) -> httpx.Client:
    def response(request):
        cursor = int(request.url.params["startTime"])
        if request.url.path.endswith("fundingRate"):
            rows = [
                {
                    "symbol": request.url.params["symbol"],
                    "fundingTime": BASE + i * 8 * HOUR_MS,
                    "fundingRate": "0.0001",
                }
                for i in range(2)
            ]
            return httpx.Response(
                200, json=[r for r in rows if r["fundingTime"] >= cursor]
            )
        rows = [kline(i, taker=taker, full=full) for i in range(16)]
        return httpx.Response(200, json=[r for r in rows if int(r[0]) >= cursor])

    return httpx.Client(transport=httpx.MockTransport(response))


def test_spot_fetch_keeps_taker_buy_volume() -> None:
    with client() as http:
        document = fetch_klines(
            symbol="BTCUSDT",
            timeframe="1h",
            start=START,
            now=NOW,
            client=http,
            pause_seconds=0,
        )
    lines = document.splitlines()
    assert lines[1] == ",".join(CSV_HEADER_TAKER)
    assert lines[2].endswith(",0.4,40")
    series = parse_candle_csv(document)
    assert len(series.candles) == 16


def test_spot_files_without_taker_columns_stay_valid() -> None:
    with client(full=False) as http:
        document = fetch_klines(
            symbol="BTCUSDT",
            timeframe="1h",
            start=START,
            now=NOW,
            client=http,
            pause_seconds=0,
        )
    assert document.splitlines()[1] == ",".join(CSV_HEADER)
    assert len(parse_candle_csv(document).candles) == 16


def test_spot_taker_volume_is_validated() -> None:
    rows = [
        (
            BASE + i * HOUR_MS,
            "100",
            "101",
            "99",
            "100",
            "1",
            BASE + (i + 1) * HOUR_MS - 1,
        )
        for i in range(3)
    ]
    ok = [row + ("0.4", "40") for row in rows]
    text = format_candle_csv(
        source="binance-spot-rest-klines",
        symbol="BTCUSDT",
        timeframe="1h",
        fetched_at=NOW,
        rows=ok,
    )
    assert len(parse_candle_csv(text).candles) == 3
    too_much = ok[:2] + [rows[2] + ("1.5", "150")]
    with pytest.raises(CandleDataError, match="taker-buy"):
        parse_candle_csv(
            format_candle_csv(
                source="binance-spot-rest-klines",
                symbol="BTCUSDT",
                timeframe="1h",
                fetched_at=NOW,
                rows=too_much,
            )
        )
    with pytest.raises(CandleDataError, match="mixed width"):
        format_candle_csv(
            source="binance-spot-rest-klines",
            symbol="BTCUSDT",
            timeframe="1h",
            fetched_at=NOW,
            rows=ok[:2] + rows[2:],
        )


def fetch(**kwargs) -> dict[str, str]:
    with client(**kwargs) as http:
        return fetch_futures_data(
            symbol="BTCUSDT",
            start=START,
            now=NOW,
            client=http,
            pause_seconds=0,
            include_mark=True,
            perp_only=True,
        )


def test_perpetual_klines_keep_taker_buy_volume_and_pass_the_reader(tmp_path) -> None:
    documents = fetch()
    header = {name: doc.splitlines()[1] for name, doc in documents.items()}
    assert header["klines"] == ",".join(CSV_HEADER_TAKER)
    # Premium-index and mark klines carry no meaningful taker volume.
    assert header["premium"] == header["mark"] == ",".join(CSV_HEADER)
    assert documents["klines"].splitlines()[2].endswith(",0.4,40")
    path = tmp_path / "BTCUSDT_klines_1h.csv"
    path.write_text(documents["klines"], encoding="utf-8", newline="\n")
    assert check_file(path, "BTCUSDT", "klines", "1h").rows == 16


def test_perpetual_taker_volume_above_the_volume_fails_closed() -> None:
    with pytest.raises(CandleDataError, match="taker-buy"):
        fetch(taker="2")


def test_older_seven_column_files_and_premium_rules(tmp_path) -> None:
    rows = "".join(
        f"{BASE + i * HOUR_MS},100,101,99,100,1,{BASE + (i + 1) * HOUR_MS - 1}\n"
        for i in range(3)
    )
    old = dataset_document(rows, symbol="BTCUSDT", dataset="klines", fetched_at=NOW)
    path = tmp_path / "old.csv"
    path.write_text(old, encoding="utf-8", newline="\n")
    assert check_file(path, "BTCUSDT", "klines", "1h").rows == 3
    wide = "".join(
        f"{BASE + i * HOUR_MS},-0.001,0,-0.002,-0.001,0,"
        f"{BASE + (i + 1) * HOUR_MS - 1},0,0\n"
        for i in range(3)
    )
    premium = dataset_document(
        wide, symbol="BTCUSDT", dataset="premium", fetched_at=NOW
    )
    path.write_text(premium, encoding="utf-8", newline="\n")
    with pytest.raises((StudyError, CandleDataError)):
        check_file(path, "BTCUSDT", "premium", "1h")


def test_taker_quote_above_the_quote_volume_fails_closed() -> None:
    """Codex #698: checked against provider field 7 before it is dropped."""

    def wide(i: int) -> list:
        row = kline(i)
        row[10] = "150"  # taker-buy quote 150 > quote volume 100
        return row

    def response(request):
        cursor = int(request.url.params["startTime"])
        if request.url.path.endswith("fundingRate"):
            return httpx.Response(200, json=[])
        rows = [wide(i) for i in range(16)]
        return httpx.Response(200, json=[r for r in rows if int(r[0]) >= cursor])

    with httpx.Client(transport=httpx.MockTransport(response)) as http:
        with pytest.raises(CandleDataError, match="quote volume"):
            fetch_klines(
                symbol="BTCUSDT",
                timeframe="1h",
                start=START,
                now=NOW,
                client=http,
                pause_seconds=0,
            )
        with pytest.raises(CandleDataError, match="quote volume"):
            fetch_futures_data(
                symbol="BTCUSDT",
                start=START,
                now=NOW,
                client=http,
                pause_seconds=0,
                perp_only=True,
            )
