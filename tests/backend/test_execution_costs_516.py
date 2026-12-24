"""6b, cost measurement (#516, Part B of issuecomment-8022975529, second issue).

Every book line, manifest and price here is SYNTHETIC; no figure is real.
"""

from __future__ import annotations

import gzip
import hashlib
import json
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from trading_platform_api.recorder import summaries
from trading_platform_api.research import execution_costs as xc
from trading_platform_api.research import read_only_report as ro

COMMIT = "c" * 40
D = Decimal
ROW = D(5)


def book(
    rows: list[list[str]], bid: str = "9999", ask: str = "10001"
) -> dict[str, Any]:
    return {
        "status": "OK",
        "bid": bid,
        "ask": ask,
        "lo": "9950",
        "hi": "10050",
        "rows": rows,
    }


def cost(side: str, quantity: str, line: dict[str, Any]) -> xc.Cost | str:
    sizes = {cells[0]: cells for cells in line["rows"]}
    bid, ask = D(line["bid"]), D(line["ask"])
    return xc.order_cost(side, D(quantity), bid, ask, ROW, line, sizes)


# ---- one line -----------------------------------------------------------------------


def test_an_order_that_fits_in_the_first_row() -> None:
    line = book([["9995", "2", "0"], ["10000", "0", "1"]])
    buy = cost("buy", "1", line)
    assert isinstance(buy, xc.Cost) and buy.in_first_row
    # Mid 10,000: best at the ask 10,001, worst at the row's upper edge 10,005.
    assert (buy.best, buy.worst) == (1, 5)
    sell = cost("sell", "2", line)
    # Best at the bid 9,999, worst at the row's lower edge 9,995.
    assert isinstance(sell, xc.Cost) and (sell.best, sell.worst) == (1, 5)


def test_the_same_quantity_walks_both_cases_across_an_empty_row() -> None:
    # The row at 10,005 holds nothing, so the recorder does not list it.
    line = book(
        [
            ["9985", "1", "0"],
            ["9995", "1", "0"],
            ["10000", "0", "1"],
            ["10010", "0", "9"],
        ]
    )
    buy = cost("buy", "2", line)
    assert isinstance(buy, xc.Cost) and not buy.in_first_row
    assert buy.best == (D(10001) + 10010) / 2 - 10000  # near edge of the later row
    assert buy.worst == (D(10005) + 10015) / 2 - 10000
    sell = cost("sell", "2", line)
    assert isinstance(sell, xc.Cost)
    assert sell.best == 10000 - (D(9999) + 9990) / 2
    assert sell.worst == 10000 - (D(9995) + 9985) / 2


def test_nothing_is_extrapolated() -> None:
    line = book([["9995", "1", "0"], ["10000", "0", "1"]])
    assert cost("buy", "1.01", line) == xc.NO_DEPTH
    assert cost("sell", "1.01", line) == xc.NO_DEPTH
    assert cost("buy", "1", book([["9995", "1", "0"]])) == xc.NO_BEST_ROW
    assert cost("sell", "1", book([["10000", "0", "1"]])) == xc.NO_BEST_ROW


# ---- minutes ------------------------------------------------------------------------


def minute(*mids: str, used: int = 12) -> xc.Minute:
    found = xc.Minute()
    for mid in mids:
        found.add(D(mid))
    found.used = used if mids else 0
    return found


def test_the_classes_and_what_missing_data_may_prove() -> None:
    flat = minute("10000")

    def first(*minutes: xc.Minute) -> str:
        return xc.classify(minutes)[0]

    assert first(minute("10000", "10009.9"), flat) == xc.CALM
    assert first(minute("10000", "10010"), flat) == xc.FAST
    assert first(minute("10000", "10030"), flat) == xc.VERY_FAST
    assert first(flat, minute("10010")) == xc.FAST  # the next minute's first line
    # Not complete: nine lines, no line in the next minute, or no next minute.
    assert first(minute("10000", used=10), flat) == xc.CALM
    assert first(minute("10000", used=9), flat) == xc.UNCLASSIFIED
    assert first(flat, minute()) == first(flat) == xc.UNCLASSIFIED
    assert first(minute("10000", "10010"), minute()) == xc.FAST_INCOMPLETE
    assert first(minute("10000", "10030", used=2)) == xc.VERY_FAST
    assert first(minute(), flat) == xc.UNCLASSIFIED


def test_percentiles_are_nearest_rank_and_rounding_goes_up() -> None:
    values = [n * xc.UNIT for n in range(1, 21)]
    assert [xc.nearest_rank(values, p) for p in (50, 95, 99)] == [10, 19, 20]
    assert xc.nearest_rank([], 95) is None
    assert [str(xc.round_up(D(x))) for x in ("1.5", "1.50000001", "2")] == [
        "1.5",
        "2.0",
        "2.0",
    ]


# ---- days on disk -------------------------------------------------------------------


def day_file(day: date, make: Any) -> bytes:
    start = int(datetime(day.year, day.month, day.day, tzinfo=UTC).timestamp()) * 1000
    lines = [{"t": start + n * 5000, **make(n)} for n in range(xc.LINES)]
    return gzip.compress(
        "".join(json.dumps(line) + "\n" for line in lines).encode(), 1, mtime=0
    )


def quiet(row: Decimal) -> Any:
    """A SYNTHETIC book around 10,000 with rows of ``row``; no movement."""
    low = xc.price_text(D(10000) - row)
    line = {
        "status": "OK",
        "bid": "9999.9",
        "ask": "10000.1",
        "lo": "9950",
        "hi": "10050",
        "rows": [[low, "50", "0"], ["10000", "0", "50"]],
    }
    return lambda n: line


def write_day(
    root: Path, day: date, books: dict[str, bytes], change: Any = None
) -> Path:
    folder = root / day.isoformat()
    folder.mkdir(parents=True)
    manifest: dict[str, Any] = {
        "schema": summaries.SCHEMA_V2,
        "day": day.isoformat(),
        "parameters": {"book_row": {"BTCUSDT": "5", "ETHUSDT": "0.5"}},
    }
    # The footprint files are listed but do not exist: opening one would fail.
    manifest["files"] = [
        {"file": name, "sha256": "0" * 64}
        for name in sorted(summaries.expected_files(manifest))
    ]
    for coin, body in books.items():
        name = xc.book_name(coin)
        (folder / name).write_bytes(body)
        for item in manifest["files"]:
            if item["file"] == name:
                item["sha256"] = hashlib.sha256(body).hexdigest()
    (folder / "manifest.json").write_text(json.dumps(manifest | (change or {})))
    return folder


def both(day: date) -> dict[str, bytes]:
    return {coin: day_file(day, quiet(row)) for coin, row in xc.COINS.items()}


def test_a_day_is_used_only_when_its_manifest_verifies(tmp_path: Path) -> None:
    day = xc.FIRST
    small = {coin: b"SYNTHETIC" for coin in xc.COINS}
    good = write_day(tmp_path / "good", day, small)
    assert xc.checked_books(good, day) == (small, None)
    assert xc.checked_books(tmp_path / "none", day)[1] == "NO_SUMMARY"
    cases = {
        "SUMMARY_MANIFEST_MISMATCH": {"day": "2026-12-11"},
        "SUMMARY_INCOMPLETE": {"files": []},
        "OTHER_ROW_SIZE BTCUSDT": {"parameters": {"book_row": {"BTCUSDT": "1"}}},
    }
    for reason, change in cases.items():
        folder = write_day(tmp_path / reason.replace(" ", ""), day, small, change)
        assert xc.checked_books(folder, day) == ({}, reason)
    (good / xc.book_name("ETHUSDT")).write_bytes(b"changed")
    found, reason = xc.checked_books(good, day)
    assert not found and reason is not None and "SHA256_MISMATCH" in reason


def test_the_whole_run_on_three_days(tmp_path: Path, monkeypatch: Any) -> None:
    days = tuple(xc.FIRST + timedelta(days=n) for n in range(3))
    monkeypatch.setattr(xc, "DAYS", days)

    def broken(n: int) -> dict[str, Any]:
        line = quiet(ROW)(n)
        if n < 24:
            return {"status": "GAP", "reason": "BOOK_NOT_SYNCED"}
        if n == 24:
            return {**line, "bid": None, "outside_covered_range": "bid"}
        if n == 25:
            return {**line, "rows": line["rows"][1:]}  # the best bid's row is missing
        return line

    data = tmp_path / "data"
    write_day(data, days[0], both(days[0]) | {"BTCUSDT": day_file(days[0], broken)})
    write_day(data, days[1], both(days[1]))
    report = xc.measure(data, COMMIT)  # the third day was never pulled
    btc = report["coins"]["BTCUSDT"]
    first, _, third = btc["coverage"]["days"].values()
    assert first["not_used_by_reason"] == {"GAP BOOK_NOT_SYNCED": 24, xc.PARTIAL: 1}
    assert first["used"]["count"] == xc.LINES - 25
    assert first["skipped_by_size_and_side"]["2000 sell"] == 1
    assert first["skipped_by_size_and_side"]["2000 buy"] == 0
    # Two empty minutes at the start; the minute before the first of them is none.
    assert first["minutes"][xc.UNCLASSIFIED] == 2
    assert third["not_verified"] == "NO_SUMMARY" and third["used"]["count"] == 0
    # The last minute before the missing day cannot be proven calm.
    assert btc["coverage"]["minutes"][xc.CALM] == 2 * 1440 - 3
    # Spread 0.2 at mid 10,000: 0.1 bps a side.
    assert btc["spread_cost_bps"]["all"]["mean"] == "0.1000"
    all_lines = btc["order_cost_bps"]["all"]
    assert all_lines["2000 buy"]["best_case"]["p95"] == "0.1000"
    assert all_lines["2000 buy"]["worst_case"]["p95"] == "5.0000"  # BTC's 5 USDT row
    eth = report["coins"]["ETHUSDT"]
    assert eth["order_cost_bps"]["all"]["10000 sell"]["worst_case"]["mean"] == "0.5000"
    assert eth["round_trip_bps"]["500"]["with_taker_fees"] == "11.0000"
    assert btc["put_forward"]["put_forward_bps"] is None
    digest, text = ro.write_pair(tmp_path / "out", xc.REPORT, report, xc.to_markdown)
    assert digest in text and COMMIT in text and "PROVISIONAL" in text
    assert "Nothing is put forward" in text and str(tmp_path) not in text


def test_a_book_file_out_of_step_is_refused() -> None:
    body = day_file(xc.FIRST, quiet(ROW))
    with pytest.raises(xc.ReadOnlyError, match="out of place"):
        list(xc.day_lines(body, xc.FIRST + timedelta(days=1)))
    short = gzip.compress(gzip.decompress(body).split(b"\n", 1)[0] + b"\n")
    with pytest.raises(xc.ReadOnlyError, match="1 book lines"):
        list(xc.day_lines(short, xc.FIRST))


# ---- the figure put forward ---------------------------------------------------------


def coin_with(fast_a_day: int, worst: Any, skip: int = 0) -> xc.Coin:
    """A SYNTHETIC coin: 14 full days whose first minutes are fast."""
    total = len(xc.DAYS) * xc.MINUTES
    found = xc.Coin([minute("10000") for _ in range(total)])
    found.classes = [
        xc.FAST if at % xc.MINUTES < fast_a_day else xc.CALM for at in range(total)
    ]
    for side in xc.SIDES:
        series = xc.Series()
        for at, name in enumerate(found.classes):
            if name == xc.FAST:
                for _ in range(xc.PER_MINUTE - skip):
                    series.add(at, D(worst(at // xc.MINUTES, side)))
        found.worst[(xc.FORWARD_SIZE, side)] = series
    return found


def test_the_larger_side_is_put_forward_rounded_up() -> None:
    found = xc.put_forward(
        coin_with(8, lambda day, side: "1.2" if side == "buy" else "1.6")
    )
    assert found["put_forward_bps"] == "2.0" and found["failed"] == []
    assert found["fast_minutes"]["sell"]["minutes"] == 112
    assert set(found["figure_without_each_day"].values()) == {"2.0"}


def test_each_condition_can_stop_it() -> None:
    def failed(coin: xc.Coin) -> list[str]:
        found = xc.put_forward(coin)
        assert found["put_forward_bps"] is None
        return [name[0] for name in found["failed"]]

    assert failed(coin_with(7, lambda day, side: "1")) == ["2"]  # 98 minutes
    assert failed(coin_with(8, lambda day, side: "1", skip=2)) == ["3"]  # 2 of 12
    # 6 % of the lines, all from one day, carry the 95th percentile.
    assert failed(coin_with(8, lambda day, side: "9" if day == 3 else "1")) == ["4"]
    thin = coin_with(8, lambda day, side: "1")
    for lost in thin.minutes[: 5 * xc.MINUTES]:
        lost.used = 10  # 83 % of the lines on five days
    assert failed(thin) == ["1"]
    assert failed(coin_with(0, lambda day, side: "1")) == ["2", "3", "4"]


def test_the_command_hides_local_paths(
    tmp_path: Path, monkeypatch: Any, capsys: Any
) -> None:
    monkeypatch.setattr(ro.provenance, "code_commit", lambda git: COMMIT)
    args = SimpleNamespace(
        data=tmp_path, env_file=tmp_path / ".env", out=tmp_path / "out"
    )
    assert xc.run_command(args) == 2
    shown = capsys.readouterr()
    assert "no recorder day verifies" in shown.err
    assert str(tmp_path) not in shown.out + shown.err
