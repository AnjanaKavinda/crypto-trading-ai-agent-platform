"""Focused tests: per-day summary rows for the non-BTC/ETH recorder symbols
(owner-answer:orderflow-a-build-rows item 3, #516).

Every trade, price and file here is SYNTHETIC: invented values, not Binance
data.
"""

from __future__ import annotations

import gzip
import json
import shutil
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

import pytest
from trading_platform_api import recorder_api
from trading_platform_api.recorder import summaries as sm
from trading_platform_api.recorder import symbols as sy
from trading_platform_api.recorder.storage import RecorderStore
from trading_platform_api.research import orderflow_reduce as ofr

D = Decimal
COMMIT = "b" * 40
BEFORE, DAY = "2026-11-30", "2026-12-01"  # SYNTHETIC days
S = int(datetime(2026, 12, 1, tzinfo=UTC).timestamp() * 1000)
CHOSEN = {"spot": ("BTCUSDT",), "usdm": ("BTCUSDT", "SOLUSDT")}


def sol_trade(a: int, price: str, t: int) -> str:
    data = {"e": "aggTrade", "E": t, "s": "SOLUSDT", "a": a, "p": price, "q": "2"}
    data |= {"f": a, "l": a, "T": t, "m": False}
    return json.dumps({"stream": "solusdt@aggTrade", "data": data})


def write_sol(root: Path) -> None:
    """SYNTHETIC SOLUSDT perpetual trades: the previous day closes at 150.37
    (the highest id, not the last line written), two trades on DAY, one after."""
    records = [
        (S - 86_000_000, sol_trade(10, "149.10", S - 86_000_000)),
        (S - 5_000, sol_trade(12, "150.37", S - 5_000)),
        (S - 4_000, sol_trade(11, "149.99", S - 6_000)),  # late, lower id
        (S + 1_000, sol_trade(13, "150.415", S + 1_000)),
        (S + 2_000, sol_trade(14, "150.43", S + 2_000)),
        (S + 86_400_500, sol_trade(15, "151", S + 86_400_500)),  # next day
    ]
    store = RecorderStore(root, clock=lambda: datetime(2026, 12, 3, tzinfo=UTC))
    for recv, raw in records:
        store.write("usdm", "usdm-market", raw, recv)
    store.close_all()


def footprint(root: Path, day: str) -> list[dict]:
    path = root / "summaries" / day / "usdm-SOLUSDT-footprint.jsonl.gz"
    with gzip.open(path, "rt") as handle:
        return [json.loads(line) for line in handle]


def test_decimal_row_is_one_rule_shared_with_the_track_a_reducer() -> None:
    for close, row in (
        ("150.37", "0.02"),  # 0.02 % = 0.030074
        ("0.5", "0.0001"),
        ("2650", "0.5"),
        ("0.0612", "0.00001"),
        ("100", "0.02"),  # exactly 0.02 % is allowed
    ):
        assert sy.decimal_row(D(close)) == D(row) == ofr.decimal_row(D(close))
    assert sy.day_rows("SOLUSDT", D("150.37")) == sy.Rows(D("0.02"), D("0.1"))
    assert sy.day_rows("BTCUSDT", None) == sy.Rows(D("1"), D("5"))  # fixed
    assert sy.day_rows("XAUUSDT", None) is None  # no close: no row
    with pytest.raises(ofr.ReduceError):
        ofr.decimal_row(D(0))


def test_rows_follow_the_previous_close_and_are_recorded(tmp_path: Path) -> None:
    write_sol(tmp_path)
    first = sm.build_day(tmp_path, BEFORE, COMMIT, CHOSEN)
    entry = first["rows"]["usdm"]["SOLUSDT"]
    assert entry["footprint"] is None and entry["reason"] == "NO_PREVIOUS_CLOSE"
    assert {line["reason"] for line in footprint(tmp_path, BEFORE)} == {
        "NO_PREVIOUS_CLOSE"
    }
    assert first["closes"]["usdm"]["SOLUSDT"]["close"] == "150.37"
    assert first["rows"]["usdm"]["BTCUSDT"] == {
        "footprint": "1",
        "book": "5",
        "rule": "FIXED",
    }

    manifest = sm.build_day(tmp_path, DAY, COMMIT, CHOSEN)
    entry = manifest["rows"]["usdm"]["SOLUSDT"]
    assert (entry["footprint"], entry["book"]) == ("0.02", "0.1")
    assert entry["previous_close"] == {
        "date": BEFORE,
        "close": "150.37",
        "t": S - 5_000,
        "source": "summary manifest",
    }
    assert "close_source_note" not in entry  # 23:59:55 is not stale
    minute = footprint(tmp_path, DAY)[0]
    assert minute["status"] == "OK" and minute["rows"] == [
        ["150.4", "2", "0", 1, 0],
        ["150.42", "2", "0", 1, 0],
    ]
    assert sm.verify_day(tmp_path, DAY) is None

    # Without the previous summary the close comes from the verified raw files.
    shutil.rmtree(tmp_path / "summaries")
    again = sm.build_day(tmp_path, DAY, COMMIT, CHOSEN)
    assert again["rows"]["usdm"]["SOLUSDT"]["previous_close"] == {
        "date": BEFORE,
        "close": "150.37",
        "t": S - 5_000,
        "source": "recorder raw",
    }
    assert footprint(tmp_path, DAY)[0]["rows"] == minute["rows"]


def test_unverified_previous_raw_gives_no_row_never_a_guess(tmp_path: Path) -> None:
    write_sol(tmp_path)
    entries = sm.manifest_entries(tmp_path, BEFORE)
    early = tmp_path / sorted(e["file"] for e in entries)[0]
    early.write_bytes(gzip.compress(b"changed\n"))  # no longer matches its sha256
    manifest = sm.build_day(tmp_path, DAY, COMMIT, CHOSEN)
    assert manifest["rows"]["usdm"]["SOLUSDT"]["reason"] == "NO_PREVIOUS_CLOSE"
    lines = footprint(tmp_path, DAY)
    assert {line["status"] for line in lines} == {"GAP"}
    book = tmp_path / "summaries" / DAY / "usdm-SOLUSDT-book.jsonl.gz"
    with gzip.open(book, "rt") as handle:
        reasons = {json.loads(line).get("reason") for line in handle}
    assert reasons == {"NO_PREVIOUS_CLOSE"}


def test_api_uses_each_days_stored_row(tmp_path: Path) -> None:
    write_sol(tmp_path)
    sm.build_day(tmp_path, BEFORE, COMMIT, CHOSEN)
    sm.build_day(tmp_path, DAY, COMMIT, CHOSEN)
    root = tmp_path / "summaries"
    day_start, day_end = S, S + 60_000
    view = recorder_api.footprint_view(
        root, "usdm", "SOLUSDT", "1m", None, day_start, day_end
    )
    assert view["row"] == "0.02" and view["provenance"][0]["stored_row"] == "0.02"
    coarse = recorder_api.footprint_view(
        root, "usdm", "SOLUSDT", "1m", "0.1", day_start, day_end
    )
    assert coarse["bars"][0]["rows"] == [["150.4", "4", "0", 2, 0]]
    with pytest.raises(recorder_api.StrategySignalApiError) as bad:
        recorder_api.footprint_view(
            root, "usdm", "SOLUSDT", "1m", "0.05", day_start, day_end
        )
    assert bad.value.code == "RECORDER_ROW_INVALID"
    # Both days: the day without a row is GAP and does not set the row.
    both = recorder_api.footprint_view(
        root, "usdm", "SOLUSDT", "1d", None, S - 86_400_000, day_end
    )
    assert both["row"] == "0.02" and both["bars"][0]["status"] == "GAP"
    with pytest.raises(recorder_api.StrategySignalApiError) as none:
        recorder_api.footprint_view(
            root, "usdm", "SOLUSDT", "1m", None, S - 86_400_000, S - 86_340_000
        )
    assert none.value.code == "RECORDER_NO_ROW"
    btc = recorder_api.book_view(root, "usdm", "BTCUSDT", None, S, S + 5_000, 5)
    assert btc["row"] == "5"  # fixed rows unchanged
    assert recorder_api._lcm([D("0.02"), D("0.05")]) == D("0.1")


def test_a_close_recorded_before_23_55_is_noted_but_still_used(
    tmp_path: Path,
) -> None:
    store = RecorderStore(tmp_path, clock=lambda: datetime(2026, 12, 3, tzinfo=UTC))
    early = S - 6 * 60_000 - 1  # 23:53:59.999: the recording ended early
    store.write("usdm", "usdm-market", sol_trade(20, "150.37", early), early)
    store.write("usdm", "usdm-market", sol_trade(21, "150.5", S + 1_000), S + 1_000)
    store.close_all()
    entry = sm.build_day(tmp_path, DAY, COMMIT, CHOSEN)["rows"]["usdm"]["SOLUSDT"]
    assert entry["close_source_note"] == "LAST_RECORDED_TRADE_STALE"
    assert entry["last_trade_at"] == "2026-11-30T23:53:59.999Z"
    assert (entry["footprint"], entry["book"]) == ("0.02", "0.1")  # still follows it
