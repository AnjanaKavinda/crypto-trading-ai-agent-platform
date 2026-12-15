"""Track A absorption diagnostic (read-only, descriptive; #516 comment 7744164411).

Every event, trade, level and value here is SYNTHETIC.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from decimal import Decimal
from hashlib import sha256
from pathlib import Path
from typing import Any

import pytest
from test_intraday_futures import write_data
from trading_platform_api.research import orderflow_diagnose as od
from trading_platform_api.research import orderflow_screen as ofs
from trading_platform_api.research import short_term as st
from trading_platform_api.research.futures_data import HOUR_MS
from trading_platform_api.research.report import StudyError

D = Decimal
COMMIT = "d" * 40
COIN = "SOLUSDT"
# SYNTHETIC: three progress groups (raw 0.05 -> floored 0.1, 1, 2) x six shares.
PROGRESS_RAW = ("0.05", "1", "2")
SHARES = ("0.1", "0.2", "0.3", "0.4", "0.5", "0.6")


def git(arguments: Any) -> str:
    return COMMIT if arguments[0] == "rev-parse" else ""


def _iso(ms: int) -> str:
    return datetime.fromtimestamp(ms / 1000, UTC).isoformat().replace("+00:00", "Z")


def synthetic(
    year_of_last: int | None = None,
) -> tuple[dict, dict, dict[int, ofs.Level]]:
    """SYNTHETIC events file, base-trades file and signal-bar levels (L 100,
    ATR14 2, longs). S1 shares hold and gain 0.01; S3 shares fail and lose 0.01."""
    events: list[dict[str, Any]] = []
    trades: list[dict[str, Any]] = []
    wide: list[dict[str, Any]] = []
    levels: dict[int, ofs.Level] = {}
    i = 0
    for raw in PROGRESS_RAW:
        for rank, share in enumerate(SHARES):
            year = 2021 + i % 3
            if year_of_last is not None and i == len(PROGRESS_RAW) * len(SHARES) - 1:
                year = year_of_last
            close_ms = int(datetime(year, 6, 1 + i, 10, tzinfo=UTC).timestamp() * 1000)
            progress = max(D(raw), D("0.1"))
            close = D(100) + D(raw) * 2
            levels[close_ms - HOUR_MS] = ofs.Level(D(100), D(90), D(2), close)
            events.append(
                {
                    "coin": COIN,
                    "side": 1,
                    "signal_close": _iso(close_ms),
                    "level": "100",
                    "atr14": "2",
                    "holds_6h": rank < 3,
                    "absorption": str(D(share) / progress),
                    # SYNTHETIC filter values: only event 12 is in trade_size T1.
                    "trade_size": "0.1" if i == 12 else "1",
                    "delta_level": None,
                }
            )
            net = "0.01" if rank < 2 else "-0.01" if rank >= 4 else "0"
            wide.append(
                {
                    "coin": COIN,
                    "cost": "1.5x",
                    "side": 1,
                    "signal_close_ms": close_ms,
                    "entry_ms": close_ms,
                    "exit_ms": close_ms + HOUR_MS,
                    "reason": "X",
                    "net": str(D(net) - D("0.001")),
                }
            )
            trades.append(
                {
                    "coin": COIN,
                    "cost": "1x",
                    "side": 1,
                    "signal_close_ms": close_ms,
                    "entry_ms": close_ms,
                    "exit_ms": close_ms + HOUR_MS,
                    "reason": "X",
                    "net": net,
                }
            )
            i += 1
    events_doc = {
        "label": "SYNTHETIC",
        "study": ofs.STUDY_ID,
        "events": events,
        "excluded": [],
    }
    events_text = st._dump(events_doc)
    base_doc = {
        "label": "SYNTHETIC",
        "study": ofs.STUDY_ID,
        "events_sha256": sha256(events_text.encode()).hexdigest(),
        "trades": {f"{COIN}:1x": trades, f"{COIN}:1.5x": wide},
    }
    return events_doc, base_doc, levels


def record_for(events_doc: dict, events_sha: str, base_sha: str) -> dict:
    """A SYNTHETIC graduation record: absorption@base strong T1 (cuts as the
    screen would cut them), filters trade_size drop T1 and delta_level drop T3."""
    absorption = st.tercile_cuts([D(e["absorption"]) for e in events_doc["events"]])
    return {
        "label": "SYNTHETIC",
        "study": ofs.STUDY_ID,
        "graduates": True,
        "events_sha256": events_sha,
        "base_trades_sha256": base_sha,
        "score": {
            "idea": "absorption-base",
            "feature": "absorption",
            "exit": "base",
            "strong": "T1",
            "weak": "T3",
            "cuts_per_coin": {COIN: [str(c) for c in absorption]},
        },
        "filters": [
            {
                "idea": "trade-size-base",
                "feature": "trade_size",
                "exit": "base",
                "drop": "T1",
                "cuts_per_coin": {COIN: ["0.5", "2"]},
            },
            {
                "idea": "delta-level-base",
                "feature": "delta_level",
                "exit": "base",
                "drop": "T3",
                "cuts_per_coin": {COIN: ["-0.1", "0.1"]},
            },
        ],
    }


def write(out: Path, events_doc: dict, base_doc: dict) -> tuple[str, str, str]:
    out.mkdir(parents=True, exist_ok=True)
    events_text, base_text = st._dump(events_doc), st._dump(base_doc)
    (out / ofs.EVENTS_NAME).write_text(events_text, encoding="utf-8", newline="\n")
    (out / ofs.BASE_TRADES_NAME).write_text(base_text, encoding="utf-8", newline="\n")
    shas = (
        sha256(events_text.encode()).hexdigest(),
        sha256(base_text.encode()).hexdigest(),
    )
    record_text = st._dump(record_for(events_doc, *shas))
    (out / ofs.GRADUATION_NAME).write_text(record_text, encoding="utf-8", newline="\n")
    return (*shas, sha256(record_text.encode()).hexdigest())


def run(out: Path, levels: dict[int, ofs.Level], shas: tuple[str, str, str]) -> Any:
    return od.run_diagnose(
        out,
        repo=out,
        git=git,
        loader=lambda _root, _coin: levels,
        events_sha256=shas[0],
        base_trades_sha256=shas[1],
        graduation_sha256=shas[2],
    )


def test_diagnostic_tables_and_immutable_output(tmp_path: Path) -> None:
    events_doc, base_doc, levels = synthetic()
    shas = write(tmp_path, events_doc, base_doc)
    json_path, md_path, digest = run(tmp_path, levels, shas)
    assert (
        json_path.parent == tmp_path / "diagnostics" and digest[:16] in json_path.name
    )
    assert sha256(json_path.read_bytes()).hexdigest() == digest
    body = json.loads(json_path.read_text())
    assert body["label"].startswith("RESEARCH_SIMULATION_ONLY")
    t = body["tables"]
    assert (t["events"], t["events_used"]) == (18, 18)
    # Progress alone: G1 is the floored group; 6 trades, 3 holds.
    g1 = t["table_1_progress"]["G1"]["all"]
    assert (g1["trades"], g1["holds"]) == (6, 3)
    # Share alone (cut per coin over all 18).
    assert sum(t["table_2_share"][s]["all"]["trades"] for s in od.S) == 18
    # Share within progress: nine balanced cells of 2; S1 - S3 = +1 hold, +0.02 net.
    cells = t["table_3_share_within_progress"]["cells"]["all"]
    assert all(cells[g][s]["trades"] == 2 for g in od.G for s in od.S)
    gap = t["table_3_share_within_progress"]["S1_minus_S3"]["all"]
    for g in od.G:
        assert D(gap[g]["hold_rate_S1_minus_S3"]) == 1
        assert D(gap[g]["net_per_trade_S1_minus_S3"]) == D("0.02")
    assert set(t["table_3_share_within_progress"]["cells"]) == {
        "all",
        "2021",
        "2022",
        "2023",
    }
    # Overlap with the absorption tiers sums to the events; floor = the 6 raw 0.05.
    assert (
        sum(sum(r.values()) for r in t["table_4_overlap_tier_by_progress"].values())
        == 18
    )
    floor = t["table_5_floor"]
    assert floor["events_floored"] == 6
    assert sum(floor["by_coin_and_year"][COIN].values()) == 6
    assert sum(floor["by_absorption_tier"].values()) == 6
    assert (
        body["tables"]["cuts_per_coin"][COIN]["tier_recomputed_matches_record"] is True
    )
    # Power check: strong T1 = absorption < 0.25 (6 events), minus event 12
    # (trade_size T1) -> 5 trades, nets .01 .01 .01 0 0.
    power = body["power_check"]
    total = power["trades"]["all"]
    assert total["trades"] == 5 and D(total["net_per_trade_1x"]) == D("0.006")
    assert D(total["net_per_trade_1_5x"]) == D("0.005")
    assert sum(power["trades"][y]["trades"] for y in od.YEARS) == 5
    book = power["book_1x_approximation"]
    assert book["daily_observations"] == 1095 and D(book["max_drawdown"]) == 0
    expected = D(1000) * (1 + D("0.01") / 6) ** 3  # three +0.01 exits on 1/6 sleeves
    assert abs(D(book["final_equity_usdt"]) - expected) < D("1e-20")
    text = md_path.read_text()
    assert "N stays 44" in text and "Power check" in text
    # An identical rerun is a no-op; no idea log or ledger is touched.
    assert run(tmp_path, levels, shas)[2] == digest
    assert not (tmp_path / st.LOG_NAME).exists()
    assert sorted(p.name for p in (tmp_path / "diagnostics").iterdir()) == sorted(
        [json_path.name, md_path.name]
    )


def test_share_is_recovered_exactly_from_absorption_and_progress() -> None:
    events_doc, base_doc, levels = synthetic()
    rows = od.join(events_doc, base_doc, {COIN: levels})
    assert sorted({r["share"] for r in rows}) == [D(s) for s in SHARES]
    assert {r["progress"] for r in rows} == {D("0.1"), D(1), D(2)}
    assert min(r["progress_raw"] for r in rows) == D("0.05")


def test_sha256_mismatch_refuses_before_reading(tmp_path: Path) -> None:
    events_doc, base_doc, levels = synthetic()
    shas = write(tmp_path, events_doc, base_doc)
    with pytest.raises(StudyError, match="not the one recorded on #516"):
        run(tmp_path, levels, ("0" * 64, shas[1], shas[2]))
    with pytest.raises(StudyError, match="not the one recorded on #516"):
        run(tmp_path, levels, (shas[0], shas[1], "0" * 64))
    assert not (tmp_path / "diagnostics").exists()


def test_2024_row_and_level_mismatch_refuse(tmp_path: Path) -> None:
    events_doc, base_doc, levels = synthetic(year_of_last=2024)
    base_doc["events_sha256"] = write(tmp_path / "a", events_doc, base_doc)[0]
    shas = write(tmp_path / "a", events_doc, base_doc)
    with pytest.raises(StudyError, match="sealed rows are refused"):
        run(tmp_path / "a", levels, shas)
    events_doc, base_doc, levels = synthetic()
    first = min(levels)
    levels[first] = ofs.Level(D("100.5"), D(90), D(2), D(104))
    shas = write(tmp_path / "b", events_doc, base_doc)
    with pytest.raises(StudyError, match="level or ATR14 is not the event's"):
        run(tmp_path / "b", levels, shas)
    assert not (tmp_path / "b" / "diagnostics").exists()


def test_kline_loader_refuses_2024_rows(tmp_path: Path) -> None:
    write_data(tmp_path)  # SYNTHETIC rows dated 2025-2026
    with pytest.raises(StudyError, match="at or after 2024-01-01"):
        od.kline_levels(tmp_path, "BTCUSDT")


def _end_of_data(base_doc: dict, index: int, exit_ms: int, reason: str) -> None:
    """SYNTHETIC: event ``index``'s 1x and 1.5x trades closed at ``exit_ms``."""
    for key in (f"{COIN}:1x", f"{COIN}:1.5x"):
        base_doc["trades"][key][index].update(exit_ms=exit_ms, reason=reason)


def test_end_of_data_close_is_kept_and_a_later_exit_refuses(tmp_path: Path) -> None:
    # Event 13 (strong tier, net +0.01) is still open when the cut data end:
    # the replay closes it at 2024-01-01 00:00 UTC with END_OF_SET.
    events_doc, base_doc, levels = synthetic()
    _end_of_data(base_doc, 13, od.END_MS, od.END_OF_DATA)
    shas = write(tmp_path / "a", events_doc, base_doc)
    json_path, md_path, _digest = run(tmp_path / "a", levels, shas)
    body = json.loads(json_path.read_text())
    assert body["inputs"]["events_read"] == 18
    assert body["inputs"]["closed_at_end_of_data"]["1x"] == 1
    assert body["inputs"]["closed_at_end_of_data"]["1.5x"] == 1
    power = body["power_check"]
    assert power["trades"]["all"]["trades"] == 5
    book = power["book_1x_approximation"]
    assert book["daily_observations"] == 1095  # realised on 2023-12-31, not lost
    expected = D(1000) * (1 + D("0.01") / 6) ** 3
    assert abs(D(book["final_equity_usdt"]) - expected) < D("1e-20")
    assert "END_OF_SET" in md_path.read_text()
    # An exit after 2024-01-01 00:00, or a 00:00 exit that is not the
    # end-of-data close, still refuses.
    for exit_ms, reason in ((od.END_MS + HOUR_MS, od.END_OF_DATA), (od.END_MS, "X")):
        events_doc, base_doc, levels = synthetic()
        _end_of_data(base_doc, 13, exit_ms, reason)
        out = tmp_path / f"b{exit_ms}{reason}"
        shas = write(out, events_doc, base_doc)
        with pytest.raises(StudyError, match="sealed rows are refused"):
            run(out, levels, shas)
        assert not (out / "diagnostics").exists()
