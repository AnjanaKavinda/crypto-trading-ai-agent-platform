"""6a, execution counts (#516, Part A of issuecomment-8022975529, second issue).

Every candle, signal, record and price here is SYNTHETIC; no figure is real.
"""

from __future__ import annotations

import json
from collections import Counter
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
import test_orderflow23_516 as t23
import test_signal_targets_516 as tt
from trading_platform_api.practice_signals import rules
from trading_platform_api.research import execution_counts as ec
from trading_platform_api.research import read_only_report as ro
from trading_platform_api.research import signal_targets as st

COMMIT = "b" * 40
# The two studies' own SYNTHETIC worlds, finished stage by stage by their code.
published, prepared, small, world = tt.published, tt.prepared, tt.small, t23.world
M = timedelta(minutes=1)
# SYNTHETIC trades: entry 100, stop 98 (R = 2), v1 target 106, rule C target 104.
AIM = Decimal(104)


def signal_of(side: str = "LONG") -> st.Signal:
    long = side == "LONG"
    prices = {
        "entry": 100,
        "stop": 98,
        "target": 106,
        "cancel_price": 97,
        "fill": 100,
    }
    return tt.sig(
        side, **{k: Decimal(v if long else 200 - v) for k, v in prices.items()}
    )


def look(*rows: Any, side: str = "LONG", drop: tuple[int, ...] = ()) -> ec.Entered:
    """One entered signal on these 1m rows (long view), the short as a mirror."""
    long = side == "LONG"
    signal = signal_of(side)
    path = tt.minutes(*(rows if long else tt.flip(rows)))
    events = rules.track(signal.track_plan(), path)
    assert events[0].state == "TRIGGERED"
    done = st.tracked(signal, events)
    kept = [bar for n, bar in enumerate(path) if n not in drop]
    return ec.entered(done, kept, AIM if long else 200 - AIM)


END = (100, 100.5, 97, 98)  # a SYNTHETIC minute that touches the stop


def test_the_posted_counts_are_the_texts() -> None:
    assert sum(created for created, _ in ec.POSTED.values()) == 3685
    assert sum(entered for _, entered in ec.POSTED.values()) == 2070
    flow = list(ec.POSTED_FLOW.values())
    assert (sum(b for b, _ in flow), sum(e for _, e in flow)) == (1238, 2210)
    assert set(ec.POSTED_FLOW) == set(ec.s23.TRADING_CELLS)


@pytest.mark.parametrize("side", ["LONG", "SHORT"])
@pytest.mark.parametrize(
    ("row", "kind"),
    [
        ((97.5, 100.5, 97, 100), "1a"),
        ((98, 100.5, 97, 100), "1a"),  # opens exactly at the stop
        ((99, 100.5, 98, 100), "1b"),
        ((100, 100.5, 97, 98), "1c"),
        ((99, 100.5, 98.5, 100), None),
    ],
)
def test_count_1_splits_by_where_the_minute_opened(side, row, kind) -> None:
    found = look(row, END, side=side)
    assert found.stop_minute == kind
    assert found.within("1a+1b") == (kind in ("1a", "1b"))


@pytest.mark.parametrize("side", ["LONG", "SHORT"])
def test_count_2_and_the_entries_past_rule_c(side: str) -> None:
    below = look((99, 104, 98.5, 103), END, side=side)
    assert below.reached == {"v1": None, "C": "below"} and not below.past_c
    opened = look((101, 107, 100, 103), END, side=side)
    assert opened.reached == {"v1": "open", "C": "open"}
    assert opened.distance == {"v1": 3, "C": 2}
    past = look((104, 107, 103, 105), END, side=side)  # opens at C's target
    assert past.reached == {"v1": "open", "C": None} and past.past_c
    unknown = look((99, 107, 97, 103), side=side)
    assert unknown.reached == {"v1": None, "C": None}
    assert unknown.stop_and_target == {"v1": True, "C": True}


def test_count_3a_counts_minutes_from_entry_to_exit_and_while_waiting() -> None:
    quiet = (100, 100.5, 99, 100)
    waiting = (99, 99.5, 98.5, 99)
    rows = [waiting, waiting, quiet, quiet, quiet, (100, 104.5, 99, 104), END]
    found = look(*rows, drop=(1, 3))
    assert found.missing == {"v1": 1, "C": 1} and found.waiting_missing == 1
    late = look(*rows, (98, 98, 97, 97), drop=(6,))
    # Rule C left at its target before the gap; v1 was still in.
    assert late.missing == {"v1": 1, "C": 0}


def test_a_cancelled_signal_counts_only_its_waiting_minutes() -> None:
    signal = signal_of()
    waiting = (99, 99.5, 98.5, 99)
    path = tt.minutes(waiting, waiting, waiting, (99, 99.5, 97, 98), waiting)
    cancelled = st.tracked(signal, rules.track(signal.track_plan(), path))
    assert cancelled.reason == "STOP_TOUCHED_FIRST"
    assert ec.waiting_missing(cancelled, path) == 0
    assert ec.waiting_missing(cancelled, [path[0], *path[2:]]) == 1
    with pytest.raises(ec.ReadOnlyError, match="does not cancel"):
        ec.waiting_missing(cancelled, path[:2])


def test_other_counts_than_the_posted_ones_stop_the_run() -> None:
    with pytest.raises(ec.ReadOnlyError, match="POSTED_COUNTS_DIFFER"):
        ec.check_posted([])


def record(entry: int, out: int, reason: str, market: Any, cell: str = "A1 1h") -> Any:
    late = reason in ec.IN_MINUTE
    trade = {
        "coin": "BTCUSDT",
        "side": "long",
        "entry_time": market.ms(entry),
        "exit_time": market.ms(out + late),
        "reason": reason,
    }
    return ec.flow_record(cell, trade, market)


def test_count_3b_includes_the_exit_minute() -> None:
    minutes: list[Any] = [t23.flat()] * 10
    minutes[3] = minutes[6] = None
    market = t23.market(minutes)
    assert record(0, 2, "STOP", market).missing == 0
    held = record(2, 5, "TARGET", market)
    assert (held.missing, held.exit_missing, held.entry_missing) == (1, False, False)
    timed = record(4, 6, "TIME", market)
    assert (timed.missing, timed.exit_missing) == (1, True)
    assert record(4, 5, "TIME", market).missing == 0
    assert record(7, 9, "END_OF_WINDOW", market).exit_at == st.EPOCH + timedelta(
        milliseconds=market.ms(9)
    )
    with pytest.raises(ec.ReadOnlyError, match="does not know"):
        record(0, 2, "LIQUIDATION", market)


def test_other_orderflow_results_are_refused(tmp_path: Path, monkeypatch: Any) -> None:
    folder = tmp_path / "results" / "S3-coins"
    folder.mkdir(parents=True)
    cells = {cell: {"trades": [{}] * n for n in [0]} for cell in ec.s23.TRADING_CELLS}
    for coin in ec.COINS:
        body = {
            "freeze_sha256": "0" * 64,
            "code_commit": ec.FLOW_COMMIT,
            "cells": cells,
        }
        (folder / f"{coin}.json").write_text(json.dumps(body))
    with pytest.raises(ec.ReadOnlyError, match="not the posted one"):
        ec.read_flow(tmp_path)
    monkeypatch.setattr(ec, "FLOW_FREEZE", "0" * 64)
    with pytest.raises(ec.ReadOnlyError, match="POSTED_COUNTS_DIFFER"):
        ec.read_flow(tmp_path)


def trade(n: int, **change: Any) -> ec.Entered:
    values: dict[str, Any] = {
        "key": (str(n),),
        "coin": ec.COINS[n % 2],
        "window": "development",
        "entry_at": datetime(2023, 1 + n % 2, 1, tzinfo=UTC),
        "stop_minute": None,
        "reached": {"v1": None, "C": None},
        "past_c": False,
        "stop_and_target": {"v1": False, "C": False},
        "distance": {"v1": Decimal(3), "C": Decimal(2)},
        "missing": {"v1": 0, "C": 0},
        "waiting_missing": 0,
    }
    return ec.Entered(**(values | change))


def practice(trades: list[ec.Entered]) -> ec.Practice:
    created = Counter((t.coin, t.window) for t in trades)
    return ec.Practice(created, Counter(), Counter(), Counter(), trades)


def flow(n: int, missing: int = 0) -> ec.Flow:
    at = datetime(2024, 8, 1, tzinfo=UTC) + n * M
    return ec.Flow("A1 1h", "BTCUSDT", "long", at, at + M, missing, False, False)


def test_the_one_percent_line_scales_and_overlaps(tmp_path: Path) -> None:
    trades = [trade(n) for n in range(200)]
    records = [flow(n) for n in range(200)]
    trades[0] = trade(0, stop_minute="1a", missing={"v1": 2, "C": 0})
    report = ec.build(practice(trades), records, {}, COMMIT)
    assert report["conclusion"] == "infrequent; financial effect unresolved"
    assert "immaterial" not in json.dumps(report)
    distinct = report["practice_distinct"]
    assert distinct["trades_in_at_least_one"] == 1
    assert distinct["overlaps"]["1a+1b and 3a"] == 1

    trades[1] = trade(1, stop_minute="1b")  # 2 of 200 is exactly 1%
    trades[2] = trade(2, reached={"v1": None, "C": "below"})
    records[:2] = [flow(0, 1), flow(1, 3)]
    report = ec.build(practice(trades), records, {"x": "y"}, COMMIT)
    assert report["at_or_over_1_percent"] == ["1a+1b", "3b"]
    whole = report["practice"]["BTC+ETH development+sealed"]
    assert whole["scales_r_per_entered_trade"] == {
        "1a+1b": "0.01110",  # 2 x 1.11 / 200
        "2-v1": "0.00000",
        "2-C": "0.01555",  # (1.11 + 2) / 200
    }
    found = report["practice_distinct"]["concentration"]["1a+1b"]
    assert found["by_coin"] == {"BTCUSDT": 1, "ETHUSDT": 1}
    assert found["largest_month"]["month"] == "2023-01"
    assert report["orderflow"]["distinct_trades"] == 2
    digest, text = ro.write_pair(tmp_path, ec.REPORT, report, ec.to_markdown)
    assert digest in text and COMMIT in text and "at or over 1%: 1a+1b, 3b" in text


def test_a_refusal_names_no_folder(
    tmp_path: Path, monkeypatch: Any, capsys: Any
) -> None:
    monkeypatch.setattr(ro.provenance, "code_commit", lambda git: COMMIT)
    monkeypatch.setattr(ec, "read_flow", lambda root: ([], {}))
    monkeypatch.setattr(ec.st, "read_manifest", lambda data: {})
    monkeypatch.setattr(ec, "TARGETS_MANIFEST", st.manifest_sha256({}))
    args = SimpleNamespace(
        data=tmp_path / "d",
        targets_out=tmp_path / "t",
        orderflow_data=tmp_path,
        env_file=tmp_path / ".env",
        out=tmp_path / "out",
    )
    assert ec.run_command(args) == 2  # no counts report on disk
    shown = capsys.readouterr()
    assert "counts report" in shown.err
    assert str(tmp_path) not in shown.out + shown.err
    args.orderflow_data = tmp_path / "absent"
    assert ec.run_command(args) == 2
    assert not (tmp_path / "absent").exists() and not (tmp_path / "out").exists()


def test_the_finished_targets_study_is_read_as_stored(
    small: Any, prepared: Path, tmp_path: Path, monkeypatch: Any
) -> None:
    data, out = tt.copied(prepared, tmp_path)
    tt.with_bands(data, out)
    ec.run.run_development(data, out, tt.COMMIT)
    _, freeze = ec.run.run_freeze(data, out, tt.COMMIT)
    before = {p: p.read_bytes() for p in (tmp_path / "copy").rglob("*") if p.is_file()}
    monkeypatch.setattr(ec, "COINS", ("BTCUSDT",))
    with pytest.raises(ec.ReadOnlyError, match="data folder is not the posted one"):
        ec.read_practice(data, out)
    manifest = st.manifest_sha256(st.read_manifest(data))
    monkeypatch.setattr(ec, "TARGETS_MANIFEST", manifest)
    with pytest.raises(ec.ReadOnlyError, match="freeze record is not the posted one"):
        ec.read_practice(data, out)
    monkeypatch.setattr(ec, "TARGETS_FREEZE", freeze)
    with pytest.raises(ec.ReadOnlyError, match="POSTED_COUNTS_DIFFER"):
        ec.read_practice(data, out)
    table = json.loads((out / "signal-targets-counts.json").read_text())["windows"]
    posted = {
        ("BTCUSDT", w): (table[w]["created"], table[w]["triggered"])
        for w in ("development", "sealed")
    }
    monkeypatch.setattr(ec, "POSTED", posted)
    found, _ = ec.read_practice(data, out)
    assert len(found.trades) == sum(entered for _, entered in posted.values()) > 0
    assert sum(found.created.values()) == sum(created for created, _ in posted.values())
    # Read-only: not one file of the study changed or was added.
    after = {p: p.read_bytes() for p in (tmp_path / "copy").rglob("*") if p.is_file()}
    assert after == before


def test_the_finished_orderflow_development_run_is_read_as_stored(
    world: Any, monkeypatch: Any
) -> None:
    monkeypatch.setattr(ec.s23, "check", lambda: None)
    monkeypatch.setattr(ec, "FLOW_FREEZE", world.digest)
    monkeypatch.setattr(ec, "FLOW_COMMIT", t23.COMMIT)
    stored = {
        coin: json.loads(ec.s23.coin_path(world.root, coin).read_text())["cells"]
        for coin in ec.COINS
    }
    posted = {
        cell: tuple(len(stored[coin][cell]["trades"]) for coin in ec.COINS)
        for cell in ec.s23.TRADING_CELLS
    }
    monkeypatch.setattr(ec, "POSTED_FLOW", posted)
    records, _ = ec.read_flow(world.root)
    assert len(records) == sum(sum(pair) for pair in posted.values()) > 0
    assert not any(r.entry_missing for r in records)  # no trade without an entry price
    # Each record's exit minute is the one the study's own exit rule used.
    for record_ in records:
        assert record_.entry_at <= record_.exit_at
