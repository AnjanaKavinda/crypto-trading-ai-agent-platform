"""Focused tests for the XAUUSDT funding-gap rule (#629).

owner-answer:xauusdt-funding-gap on #516. Every row and response here is a
labelled SYNTHETIC public response; nothing reaches Binance and no value is
real.
"""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import pytest
from test_futures_api import _clear_cache  # noqa: F401  (autouse fixture)
from test_gold_perp_data import FIRST, fetch, gold_client
from trading_platform_api import futures_api
from trading_platform_api.research.candles import CandleDataError
from trading_platform_api.research.futures_data import HOUR_MS, validate_rows

STEP = 4 * HOUR_MS  # SYNTHETIC 4h funding grid, as Binance reports for XAUUSDT
START = FIRST + HOUR_MS  # 04:00 UTC, a regular settlement
COUNT = 20


def funding(skip: set[int], symbol: str = "XAUUSDT") -> list[str]:
    rows = [[str(START + i * STEP), "0.00005"] for i in range(COUNT) if i not in skip]
    return validate_rows(
        rows,
        symbol=symbol,
        dataset="funding",
        start_ms=START,
        end_ms=START + COUNT * STEP,
        funding_ms=STEP,
    )


def test_one_missing_settlement_is_an_event_with_no_funding() -> None:
    events = funding({5})
    assert events == [
        "XAUUSDT missing funding settlement 2026-01-06T00:00:00+00:00:"
        " none published by Binance; no funding paid or received"
    ]


def test_three_separate_gaps_pass_and_a_fourth_fails_closed() -> None:
    assert len(funding({2, 6, 10})) == 3
    with pytest.raises(CandleDataError, match="more than 3"):
        funding({2, 6, 10, 14})


def test_two_missing_in_a_row_fail_closed() -> None:
    with pytest.raises(CandleDataError, match="2 regular funding settlements"):
        funding({6, 7})


def test_a_missing_final_settlement_still_fails_closed() -> None:
    with pytest.raises(CandleDataError, match="missing observation"):
        funding({COUNT - 1})


def test_other_symbols_keep_the_strict_rule() -> None:
    with pytest.raises(CandleDataError):
        funding({5}, symbol="BTCUSDT")
    with pytest.raises(CandleDataError):
        funding({5}, symbol="DOGEUSDT")


def test_off_grid_settlement_still_fails_closed() -> None:
    rows = [[str(START + i * STEP), "0.00005"] for i in range(COUNT) if i != 5]
    rows.insert(5, [str(START + 5 * STEP + 30 * 60 * 1000), "0.00005"])
    with pytest.raises(CandleDataError):
        validate_rows(
            rows,
            symbol="XAUUSDT",
            dataset="funding",
            start_ms=START,
            end_ms=START + COUNT * STEP,
            funding_ms=STEP,
        )


def test_fetch_accepts_the_gap_and_the_api_reports_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The SYNTHETIC history lacks the 08:00 settlement (as Binance's lacks
    2026-06-24 04:00): the file holds no row for it and the API lists it."""
    from test_signal_engine import FakeSpot
    from test_spot_research_api import client_for

    with gold_client(missing_funding=True) as client:
        documents = fetch(client, include_mark=True)
    assert str(FIRST + 5 * HOUR_MS) not in documents["funding"]  # nothing invented
    folder = tmp_path / "um-futures"
    folder.mkdir()
    for name, document in documents.items():
        interval = document.split(" interval=", 1)[1].split()[0]
        (folder / f"XAUUSDT_{name}_{interval}.csv").write_text(
            document, encoding="utf-8", newline="\n"
        )
    monkeypatch.setenv(futures_api.ROOT_ENV, str(tmp_path))
    with client_for(FakeSpot()) as api:  # type: ignore[arg-type]
        body = api.get("/api/research/futures/XAUUSDT", params={"limit": 6})
    assert body.status_code == 200, body.text
    provenance = next(p for p in body.json()["provenance"] if p["dataset"] == "funding")
    assert provenance["accepted_exchange_events"] == [
        "XAUUSDT missing funding settlement 2026-01-05T08:00:00+00:00:"
        " none published by Binance; no funding paid or received"
    ]


def test_gold_informational_lists_the_gap_and_counts_it_as_zero(
    tmp_path: Path,
) -> None:
    """Codex review on #630: GI keeps the gap's audit trail and its annualised
    funding mean counts the missing slot as no funding (SYNTHETIC data)."""
    from decimal import Decimal

    from trading_platform_api.research.candles import format_candle_csv
    from trading_platform_api.research.gold_study import (
        GoldStudyProtocol,
        gold_informational,
    )

    with gold_client(missing_funding=True) as client:
        documents = fetch(client)
    folder = tmp_path / "um-futures"
    folder.mkdir()
    for name, document in documents.items():
        interval = document.split(" interval=", 1)[1].split()[0]
        (folder / f"XAUUSDT_{name}_{interval}.csv").write_text(
            document, encoding="utf-8", newline="\n"
        )
    paxg = tmp_path / "PAXGUSDT_1h.csv"
    paxg.write_text(
        format_candle_csv(
            source="synthetic",
            symbol="PAXGUSDT",
            timeframe="1h",
            fetched_at=datetime(2026, 1, 6, tzinfo=UTC),
            rows=[
                (at, "2650", "2651", "2649", "2650", "1", at + HOUR_MS - 1)
                for at in range(FIRST, FIRST + 12 * HOUR_MS, HOUR_MS)
            ],
        ),
        encoding="utf-8",
    )
    gi = gold_informational(tmp_path, paxg, GoldStudyProtocol())
    assert gi["status"] == "INFORMATIONAL_NEVER_JUDGED", gi
    assert gi["funding_events"] == [
        "XAUUSDT missing funding settlement 2026-01-05T08:00:00+00:00:"
        " none published by Binance; no funding paid or received"
    ]
    # Two published settlements of 0.00005 and one missing slot (zero), 4h grid.
    assert gi["funding_mean_annualised"] == (
        Decimal("0.0001") / Decimal(3) * Decimal(365 * 6)
    )
