"""Focused tests for gold-study v1 Amendment 1 (#611, owner-answer:gold-amendment-1).

Every candle here is a labelled SYNTHETIC fixture (in-memory httpx transport);
nothing reaches Binance and no value is real.
"""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import httpx
import pytest
from test_gold_study import SHORT, paxg_csv
from trading_platform_api.research import __main__ as cli
from trading_platform_api.research.candles import CandleDataError, parse_candle_csv
from trading_platform_api.research.fetch import fetch_klines, scan_spot_document
from trading_platform_api.research.gold_study import (
    load_paxg,
    run_gold_study,
    to_markdown_gold,
)

FOUR_H = 4 * 3_600_000
FIRST = int(datetime(2020, 12, 21, tzinfo=UTC).timestamp() * 1000)
SHORT_AT = FIRST + 3 * FOUR_H  # 2020-12-21 12:00, as in the real fetch failure
NOW = datetime(2020, 12, 22, 0, 30, tzinfo=UTC)


def spot_client(*, short: int | None = SHORT_AT, drop: int | None = None):
    """SYNTHETIC PAXGUSDT 4h klines; ``short`` closes early at 13:47:24.506."""

    def response(request: httpx.Request) -> httpx.Response:
        assert request.url.params["symbol"] == "PAXGUSDT"
        rows = []
        for i in range(6):
            at = FIRST + i * FOUR_H
            if at == drop:
                continue
            close = at + FOUR_H - 1
            if at == short:
                close = at + 6_444_506  # 13:47:24.506
            rows.append([at, "1880", "1885", "1875", "1882", "3", close])
        start = int(request.url.params["startTime"])
        return httpx.Response(200, json=[r for r in rows if r[0] >= start])

    return httpx.Client(transport=httpx.MockTransport(response))


def fetch(client: httpx.Client, **kw: object) -> str:
    return fetch_klines(
        symbol="PAXGUSDT",
        timeframe="4h",
        start=datetime(2020, 12, 21, tzinfo=UTC),
        now=NOW,
        client=client,
        pause_seconds=0,
        research_only=True,
        **kw,  # type: ignore[arg-type]
    )


def test_exchange_short_candle_fails_closed_unless_accepted() -> None:
    with spot_client() as client, pytest.raises(CandleDataError, match="close_time"):
        fetch(client)
    with spot_client() as client:
        document = fetch(client, allow_exchange_short=True)
    assert f"{SHORT_AT},1880,1885,1875,1882,3,{SHORT_AT + 6_444_506}" in document


def test_missing_candle_still_fails_closed_when_short_is_accepted() -> None:
    with (
        spot_client(drop=FIRST + 4 * FOUR_H) as client,
        pytest.raises(CandleDataError, match="not contiguous"),
    ):
        fetch(client, allow_exchange_short=True)


def test_spot_scan_lists_every_anomaly_and_never_raises() -> None:
    with spot_client(drop=FIRST + 4 * FOUR_H) as client:
        document = fetch(client, validate=False)
    findings = scan_spot_document(
        document, research_only=True, allow_exchange_short=True
    )
    assert findings[0] == (
        "PAXGUSDT 4h: first candle 2020-12-21T00:00:00+00:00 (as Binance returned it)"
    )
    assert any("2020-12-21T12:00:00+00:00 closed early" in f for f in findings)
    assert any("gap of 1 candle(s) from 2020-12-21T16:00:00" in f for f in findings)
    assert any(f.startswith("WOULD FAIL:") for f in findings)
    with spot_client() as client:
        clean = scan_spot_document(
            fetch(client, validate=False), research_only=True, allow_exchange_short=True
        )
    assert not any(f.startswith("WOULD FAIL") for f in clean)


def test_cli_scan_writes_nothing_and_flag_is_gold_only(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    real = cli.fetch_klines

    def fake(**kw: object) -> str:
        with spot_client() as client:
            return real(client=client, now=NOW, pause_seconds=0, **kw)  # type: ignore[arg-type]

    monkeypatch.setattr(cli, "fetch_klines", fake)
    base = ["fetch", "--research-only", "--symbols", "PAXGUSDT", "--timeframe", "4h"]
    base += ["--start", "2020-12-21", "--data", str(tmp_path)]
    assert cli.main([*base, "--scan-only"]) == 1  # the short candle would fail
    assert "would FAIL closed" in capsys.readouterr().out
    assert cli.main([*base, "--scan-only", "--accept-exchange-short"]) == 0
    assert "would be accepted" in capsys.readouterr().out
    assert not list(tmp_path.iterdir())
    assert cli.main([*base, "--accept-exchange-short"]) == 0
    assert (tmp_path / "PAXGUSDT_4h.csv").exists()
    flag = "--accept-exchange-short"
    for bad in (
        ["fetch", "--symbols", "PAXGUSDT", "--timeframe", "4h", flag],
        [
            "fetch",
            "--research-only",
            "--symbols",
            "PAXGUSDT",
            "--timeframe",
            "1d",
            flag,
        ],
        ["fetch", "--research-only", "--symbols", "BTCUSDT", "--timeframe", "4h", flag],
        [
            "fetch",
            "--market",
            "um-futures",
            "--symbols",
            "XAUUSDT",
            "--timeframe",
            "1h",
            flag,
        ],
    ):
        assert cli.main(bad) == 2


def test_gold_report_lists_exchange_events(tmp_path: Path) -> None:
    first = datetime(2020, 8, 28, 12, tzinfo=UTC)
    text = paxg_csv(first, datetime(2021, 3, 31, 20, tzinfo=UTC))
    short_at = datetime(2020, 12, 21, 12, tzinfo=UTC)
    ms = int(short_at.timestamp() * 1000)
    text = text.replace(f",{ms + FOUR_H - 1}\n", f",{ms + 6_444_506}\n", 1)
    path = tmp_path / "PAXGUSDT_4h.csv"
    path.write_text(text, encoding="utf-8")
    series = load_paxg(path, SHORT)
    assert series.short_candles == (short_at,)
    report = run_gold_study(series, protocol=SHORT)
    assert report["dataset"]["exchange_events"] == [
        "PAXGUSDT 4h candle 2020-12-21T12:00:00+00:00 closed early "
        "(exchange-shortened); OHLCV used as published"
    ]
    assert report["dataset"]["GU"]["status"] == "AVAILABLE"
    assert any("Amendment 1" in item for item in report["limitations"])
    assert report["protocol"]["content_sha256"] == SHORT.content_sha256


def test_markdown_lists_gi_exchange_events() -> None:
    """SYNTHETIC GI summary: its 1h exchange_events reach the Markdown too."""
    first = datetime(2020, 8, 28, 12, tzinfo=UTC)
    path_text = paxg_csv(first, datetime(2021, 3, 31, 20, tzinfo=UTC))
    event = "PAXGUSDT 1h candle 2026-01-03T05:00:00+00:00 closed early"
    informational = {
        "status": "INFORMATIONAL_NEVER_JUDGED",
        "first_candle": "2026-01-01T00:00:00+00:00",
        "funding_interval": "4h",
        "funding_rate": None,
        "funding_share_positive": None,
        "funding_mean_annualised": None,
        "basis_vs_paxg_close": None,
        "exchange_events": [event],
    }
    report = run_gold_study(
        parse_candle_csv(path_text, research_only=True),
        informational=informational,
        protocol=SHORT,
    )
    assert event in to_markdown_gold(report)
