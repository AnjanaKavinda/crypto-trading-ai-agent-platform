"""Focused tests for gold-study v1 (EX3, #611).

All candles, funding rates and results here are SYNTHETIC fixtures; none is
real market data, a real signal or a real study result.
"""

from __future__ import annotations

import dataclasses
import json
import math
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path

import pytest
from trading_platform_api.research.__main__ import main
from trading_platform_api.research.candles import format_candle_csv, parse_candle_csv
from trading_platform_api.research.gold_study import (
    GOLD_CANDIDATES,
    GoldStudyProtocol,
    gold_hist_verdict,
    run_gold_study,
    to_markdown_gold,
)

BAR = timedelta(hours=4)
# A short SYNTHETIC calendar with the same structure as the real protocol.
SHORT = GoldStudyProtocol(
    gu_start="2020-08-28T12:00:00+00:00",
    gu_last_open="2020-12-31T20:00:00+00:00",
    gd_start="2021-01-01T00:00:00+00:00",
    gd_last_open="2021-03-31T20:00:00+00:00",
)


def paxg_csv(first: datetime, last: datetime, *, drop: datetime | None = None) -> str:
    """SYNTHETIC trending, oscillating PAXG 4h candles."""
    rows = []
    at, i = first, 0
    while at <= last:
        if at != drop:
            # Slow swings (period 300 bars) so every candidate trades.
            wave = Decimal(f"{60 * math.sin(2 * math.pi * i / 300):.2f}")
            close = Decimal(1900) + Decimal(i) / Decimal(100) + wave
            opening = close - Decimal("0.5")
            ms = int(at.timestamp() * 1000)
            rows.append(
                (
                    ms,
                    str(opening),
                    str(close + 1),
                    str(opening - 1),
                    str(close),
                    "3",
                    ms + 4 * 3_600_000 - 1,
                )
            )
        at += BAR
        i += 1
    return format_candle_csv(
        source="synthetic",
        symbol="PAXGUSDT",
        timeframe="4h",
        fetched_at=datetime(2026, 12, 5, tzinfo=UTC),
        rows=rows,
    )


def series(**kw: object):
    first = datetime(2020, 8, 28, 12, tzinfo=UTC)
    last = datetime(2021, 3, 31, 20, tzinfo=UTC)
    return parse_candle_csv(paxg_csv(first, last, **kw), research_only=True)  # type: ignore[arg-type]


def test_protocol_is_exactly_the_pre_registration() -> None:
    p = GoldStudyProtocol()
    assert (p.candidates_k, p.bootstrap_resamples, p.bootstrap_seed) == (
        3,
        20_000,
        20261205,
    )
    assert p.bootstrap_lower_quantile == Decimal("0.05") / 3
    assert (p.min_gu_trades, p.max_gu_drawdown, p.max_gd_drawdown) == (
        20,
        Decimal("0.15"),
        Decimal("0.20"),
    )
    assert p.gu_start.startswith("2020-08-28T12:00")
    assert p.gu_last_open.startswith("2021-09-29T20:00")
    assert p.gd_start.startswith("2021-09-30T00:00")
    assert p.gd_last_open.startswith("2026-11-26T20:00")
    described = {cid: s.describe() for cid, s in GOLD_CANDIDATES}
    assert described["G1"]["strategy_id"] == "ema-cross-4h"
    assert (described["G1"]["fast_period"], described["G1"]["slow_period"]) == (20, 50)
    assert described["G2"]["strategy_id"] == "donchian-4h-120-60"
    assert (described["G2"]["entry_period"], described["G2"]["exit_period"]) == (
        120,
        60,
    )
    assert described["G3"]["strategy_id"] == "tsmom-4h-180"
    assert described["G3"]["lookback"] == 180
    assert len({s.content_sha256 for _, s in GOLD_CANDIDATES}) == 3


def test_study_judges_gu_and_gd_and_reports_every_candidate() -> None:
    report = run_gold_study(series(), protocol=SHORT)
    assert report["label"] == "RESEARCH EVIDENCE ONLY - NO TRADING AUTHORITY"
    assert [r["candidate_id"] for r in report["candidates"]] == ["G1", "G2", "G3"]
    for row in report["candidates"]:
        gu = row["sets"]["GU"]
        assert row["verdict"]["status"] in {"GOLD_HIST_PASS", "INCONCLUSIVE", "FAIL"}
        assert gu["bootstrap_index"] == int(Decimal("0.05") / 3 * 20000)
        assert "weekend_split" in gu and "hurdle" in row["sets"]["GD"]
        # Trades happen, and none enters before warm-up or ends outside GU.
        assert gu["trade_records"]
        for trade in gu["trade_records"]:
            assert trade["entry_time"] >= "2020-08-28T12:00:00Z"
            assert trade["exit_time"] <= "2021-01-01T00:00:00Z"
    assert not any(report["authority"].values())
    assert report["GI_informational"]["status"] == "UNAVAILABLE"
    markdown = to_markdown_gold(report)
    assert "gold-study v1" in markdown and "| G3 |" in markdown


def test_gu_data_failure_means_no_historical_pass() -> None:
    gap = datetime(2020, 10, 1, tzinfo=UTC)
    with pytest.raises(ValueError):
        series(drop=gap)  # the file itself fails its gap check
    late = dataclasses.replace(SHORT, gu_start="2020-08-01T00:00:00+00:00")
    report = run_gold_study(series(), protocol=late)
    assert report["dataset"]["GU"]["status"] == "UNAVAILABLE"
    assert {r["verdict"]["status"] for r in report["candidates"]} == {"FAIL"}
    assert all(
        r["verdict"]["reasons"] == ["GU_UNAVAILABLE_NO_HISTORICAL_PASS"]
        for r in report["candidates"]
    )


def test_verdict_rules() -> None:
    met = {"met": True, "reasons": ["MET"]}
    failed = {"met": False, "reasons": ["NON_POSITIVE_EXPECTANCY_AFTER_COSTS"]}
    assert gold_hist_verdict(met, met, 25)["status"] == "GOLD_HIST_PASS"
    assert gold_hist_verdict(met, met, 19)["status"] == "INCONCLUSIVE"
    assert gold_hist_verdict(met, failed, 25)["status"] == "FAIL"
    assert gold_hist_verdict(failed, met, 25)["status"] == "FAIL"
    assert gold_hist_verdict(None, met, None)["status"] == "FAIL"


def test_cli_runs_only_the_pre_registered_protocol(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["gold-study", "--protocol", "gold-study-v2"]) == 2
    assert "not pre-registered" in capsys.readouterr().err
    missing = tmp_path / "none.csv"
    assert (
        main(["gold-study", "--protocol", "gold-study-v1", "--paxg-4h", str(missing)])
        == 2
    )
    path = tmp_path / "PAXGUSDT_4h.csv"
    path.write_text(
        paxg_csv(
            datetime(2020, 8, 28, 12, tzinfo=UTC), datetime(2020, 9, 30, tzinfo=UTC)
        ),
        encoding="utf-8",
    )
    out = tmp_path / "out"
    code = main(
        [
            "gold-study",
            "--protocol",
            "gold-study-v1",
            "--paxg-4h",
            str(path),
            "--futures-root",
            str(tmp_path / "none"),
            "--paxg-1h",
            str(missing),
            "--out",
            str(out),
        ]
    )
    assert code == 0
    report = json.loads(next(out.glob("*.json")).read_text())
    # The short file cannot cover GU: UNAVAILABLE, and nothing passes.
    assert report["dataset"]["GU"]["status"] == "UNAVAILABLE"
    assert {r["verdict"]["status"] for r in report["candidates"]} == {"FAIL"}
    assert report["GI_informational"]["status"] == "UNAVAILABLE"
