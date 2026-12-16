"""futures-sweep-reclaim-v1 step 1: 1m kline validation and the counts-only
event counter (owner-answer:sweep-reclaim-prereg on #516).

Every candle, footprint, checksum and file here is SYNTHETIC: invented prices
and times, not Binance data.
"""

from __future__ import annotations

import gzip
import hashlib
import io
import json
import zipfile
from array import array
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from trading_platform_api.research import sweep_reclaim as sw

MS = 60_000
HOUR = 3_600_000


def ms(*parts: int) -> int:
    return int(datetime(*parts, tzinfo=UTC).timestamp() * 1000)


def kline_lines(
    month: str, *, header: bool = True, skip: int | None = None
) -> list[str]:
    """A SYNTHETIC month of flat 1m candles (open 100, high 101, low 99)."""
    first, end = sw._month_bounds(month)
    lines = ["open_time,open,high,low,close,volume,close_time"] if header else []
    for number, t in enumerate(range(first, end, MS)):
        if number == skip:
            continue
        lines.append(f"{t},100,101,99,100.5,1,{t + MS - 1}")
    return lines


# ---- validation ------------------------------------------------------------------


def test_a_valid_month_parses_with_or_without_header() -> None:
    minutes = sw.parse_month(iter(kline_lines("2021-02")), "BTCUSDT", "2021-02")
    assert len(minutes) == 28 * 1440 and minutes.start == ms(2021, 2, 1)
    assert minutes.low[0] == 99 * sw.SCALE and minutes.close[0] == 10050000000
    plain = sw.parse_month(iter(kline_lines("2021-02", header=False)), "X", "2021-02")
    assert len(plain) == len(minutes)


def test_every_data_problem_fails_closed() -> None:
    with pytest.raises(sw.SweepError, match="GAP, 1 minute"):
        sw.parse_month(iter(kline_lines("2021-02", skip=500)), "BTCUSDT", "2021-02")
    with pytest.raises(sw.SweepError, match="last 1 minute"):
        sw.parse_month(iter(kline_lines("2021-02")[:-1]), "BTCUSDT", "2021-02")
    lines = kline_lines("2021-02")
    with pytest.raises(sw.SweepError, match="duplicate"):
        sw.parse_month(iter([*lines[:3], lines[2], *lines[3:]]), "X", "2021-02")
    bad_close = [*lines]
    t = sw._month_bounds("2021-02")[0]
    bad_close[1] = f"{t},100,101,99,100.5,1,{t + MS}"
    with pytest.raises(sw.SweepError, match="close time"):
        sw.parse_month(iter(bad_close), "X", "2021-02")
    unbounded = [*lines]
    unbounded[1] = f"{t},100,101,99,102,1,{t + MS - 1}"
    with pytest.raises(sw.SweepError, match="do not bound"):
        sw.parse_month(iter(unbounded), "X", "2021-02")
    with pytest.raises(sw.SweepError, match="outside 2021-03"):
        sw.parse_month(iter(lines), "X", "2021-03")


def test_no_holdout_month_or_row_is_read() -> None:
    with pytest.raises(sw.SweepError, match="holdout"):
        sw.parse_month(iter([]), "BTCUSDT", "2024-01")
    with pytest.raises(sw.SweepError, match="holdout"):
        sw.fetch_month(Path("unused"), "BTCUSDT", "2024-01", fetch=_never)
    late = ms(2024, 1, 1)
    with pytest.raises(sw.SweepError, match="2024\\+ row"):
        sw.parse_month(iter([f"{late},1,1,1,1,1,{late + MS - 1}"]), "X", "2023-12")
    assert sw.months()[0] == "2020-12" and sw.months()[-1] == "2023-12"
    assert len(sw.months()) == 37


def _never(url: str, target: Path) -> None:
    raise AssertionError(f"nothing may be fetched: {url}")


def _zip(month: str, **kwargs: Any) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr(
            f"BTCUSDT-1m-{month}.csv", "\n".join(kline_lines(month, **kwargs))
        )
    return buffer.getvalue()


def test_fetch_checks_sha256_and_records_each_month(tmp_path: Path) -> None:
    body = _zip("2021-02")
    digest = hashlib.sha256(body).hexdigest()
    seen: list[str] = []

    def fetch(url: str, target: Path) -> None:
        seen.append(url)
        target.write_bytes(
            f"{digest}  BTCUSDT-1m-2021-02.zip\n".encode()
            if url.endswith(".CHECKSUM")
            else body
        )

    result = sw.fetch_month(
        tmp_path, "BTCUSDT", "2021-02", fetch=fetch, code_commit="c" * 40
    )
    assert result["status"] == "FETCHED" and result["zip_sha256"] == digest
    assert seen[1] == f"{sw.ARCHIVE}/BTCUSDT/1m/BTCUSDT-1m-2021-02.zip"
    assert (tmp_path / "BTCUSDT" / "BTCUSDT-1m-2021-02.zip").read_bytes() == body
    again = sw.fetch_month(tmp_path, "BTCUSDT", "2021-02", fetch=_never)
    assert again["status"] == "ALREADY_FETCHED"
    assert len(sw.manifest(tmp_path)) == 1

    def wrong(url: str, target: Path) -> None:
        target.write_bytes(b"0" * 64 if url.endswith(".CHECKSUM") else body)

    with pytest.raises(sw.SweepError, match="does not match its .CHECKSUM"):
        sw.fetch_month(tmp_path, "BTCUSDT", "2021-03", fetch=wrong)
    gap = _zip("2021-03", skip=10)

    def gapped(url: str, target: Path) -> None:
        sha = hashlib.sha256(gap).hexdigest()
        target.write_bytes(sha.encode() if url.endswith(".CHECKSUM") else gap)

    with pytest.raises(sw.SweepError, match="GAP"):
        sw.fetch_month(tmp_path, "BTCUSDT", "2021-03", fetch=gapped)
    assert not list((tmp_path / "BTCUSDT").glob("*2021-03*"))  # nothing kept
    assert len(sw.manifest(tmp_path)) == 1
    with pytest.raises(sw.SweepError, match="not a study coin"):
        sw.fetch_month(tmp_path, "SOLUSDT", "2021-02", fetch=_never)


# ---- events ------------------------------------------------------------------------


def flat(start: int, count: int) -> sw.Minutes:
    """SYNTHETIC flat minutes: low 99, high 101, close 100 (scaled)."""
    s = sw.SCALE
    return sw.Minutes(
        start,
        array("q", [99 * s]) * count,
        array("q", [101 * s]) * count,
        array("q", [100 * s]) * count,
    )


def put(m: sw.Minutes, t: int, low: str, high: str, close: str) -> None:
    i = (t - m.start) // MS
    m.low[i], m.high[i], m.close[i] = (
        int(sw.Decimal(v) * sw.SCALE) for v in (low, high, close)
    )


def test_event_rule_reclaim_window_and_one_per_hour() -> None:
    start = ms(2021, 1, 1)
    m = flat(start, 60 * 60)
    dev = start + 48 * HOUR
    h = dev + 3 * HOUR  # L = 99 (lowest low of the 48 hours before)
    put(m, h + 5 * MS, "98.95", "100", "98.96")  # through: 98.95 <= 99 x 0.9995
    put(m, h + 6 * MS, "98.97", "100", "99.01")  # reclaim: close > 99
    put(m, h + 20 * MS, "98.90", "100", "98.95")  # same hour again: no event
    put(m, h + 21 * MS, "98.90", "100", "99.5")
    # the next hour's L includes this hour's low 98.90: 98.86 is not through it
    put(m, h + HOUR + 1 * MS, "98.86", "100", "98.95")
    events, truncated = sw.find_events(m, "BTCUSDT", dev, start + 60 * HOUR)
    assert truncated == 0
    assert [(e.direction, e.run_start, e.reclaim, e.entry) for e in events] == [
        ("long", h + 5 * MS, h + 6 * MS, h + 7 * MS)
    ]
    assert events[0].level == 99 * sw.SCALE


def test_no_reclaim_within_30_minutes_and_short_mirror() -> None:
    start = ms(2021, 1, 1)
    m = flat(start, 60 * 60)
    dev = start + 48 * HOUR
    h = dev + 2 * HOUR
    for k in range(30):  # 30 minutes through, never closing back above 99
        put(m, h + k * MS, "98.9", "100", "98.95")
    put(m, h + 30 * MS, "99", "100", "99.2")  # 31st minute: too late (not a run)
    hs = dev + 5 * HOUR  # a high run: H = 101 x 1.0005 = 101.0505
    put(m, hs, "100", "101.06", "101.02")
    put(m, hs + MS, "100", "101.03", "100.9")  # close < 101: reclaim
    events, _ = sw.find_events(m, "ETHUSDT", dev, start + 60 * HOUR)
    assert [(e.direction, e.entry) for e in events] == [("short", hs + 2 * MS)]


def test_attempts_reaching_the_end_are_truncated_not_events() -> None:
    start = ms(2021, 1, 1)
    m = flat(start, 60 * 50)
    dev = start + 48 * HOUR
    for k in range(10, 0, -1):  # through, and still below L when the data ends
        put(m, start + 50 * HOUR - k * MS, "98.9", "100", "98.95")
    events, truncated = sw.find_events(m, "BTCUSDT", dev, start + 50 * HOUR)
    assert events == [] and truncated == 1


def test_lower_bound_holds_every_position_for_12_hours() -> None:
    t = ms(2022, 3, 1)
    taken = sw._lower_bound(
        [(t, t), (t + 11 * HOUR, t + 11 * HOUR), (t + 12 * HOUR, t + 12 * HOUR)]
    )
    assert taken == [t, t + 12 * HOUR]
    # C: the block starts at the fill; an event decided before it is still free
    assert sw._lower_bound([(t, t + 20 * MS), (t + 12 * HOUR, t + 12 * HOUR)]) == [
        t + 20 * MS
    ]


# ---- B and C from footprints ----------------------------------------------------


class Prints:
    """SYNTHETIC footprint minutes keyed by time."""

    def __init__(self, lines: dict[int, dict[str, Any]], row: str = "1") -> None:
        self.lines = lines
        self.row = sw.Decimal(row)

    def minute(self, symbol: str, moment: int) -> tuple[Any, dict[str, Any]]:
        return self.row, self.lines.get(moment, ok())


def ok(
    sell_sweeps: int = 0, buy_sweeps: int = 0, rows: list | None = None
) -> dict[str, Any]:
    return {
        "status": "OK",
        "rows": rows or [],
        "buy": {"sweeps": buy_sweeps},
        "sell": {"sweeps": sell_sweeps},
    }


def event(direction: str = "long", level: str = "99") -> sw.Event:
    t = ms(2022, 6, 1, 10)
    return sw.Event(
        "BTCUSDT",
        direction,
        int(sw.Decimal(level) * sw.SCALE),
        t,
        t + 2 * MS,
        t + 3 * MS,
    )


def test_b_needs_a_sweep_on_the_runs_side_and_gap_is_unknown() -> None:
    e = event()
    assert sw.b_status(e, Prints({})) == "NO_SWEEP"  # type: ignore[arg-type]
    assert sw.b_status(e, Prints({e.run_start + MS: ok(sell_sweeps=1)})) == "SWEEP"  # type: ignore[arg-type]
    assert sw.b_status(e, Prints({e.reclaim: ok(buy_sweeps=2)})) == "NO_SWEEP"  # type: ignore[arg-type]
    assert sw.b_status(e, Prints({e.entry: ok(sell_sweeps=1)})) == "NO_SWEEP"  # type: ignore[arg-type]
    gap = {e.reclaim: {"status": "GAP", "reason": "TRADE_ID_GAP"}}
    assert sw.b_status(e, Prints({**gap, e.run_start: ok(sell_sweeps=1)})) == "GAP"  # type: ignore[arg-type]
    short = event("short")
    assert sw.b_status(short, Prints({short.run_start: ok(buy_sweeps=1)})) == "SWEEP"  # type: ignore[arg-type]


def test_c_fills_only_on_a_trade_strictly_through_the_level() -> None:
    e = event(level="99")
    end = ms(2024, 1, 1)
    at_level = {
        e.entry: ok(
            rows=[["98", "0", "0", "0", "0", 0, 0], ["99", "1", "0", "1", "0", 1, 0]]
        )
    }
    assert sw.c_fill(e, Prints(at_level), end) == ("UNFILLED", None)  # type: ignore[arg-type]
    through = {e.entry + 4 * MS: ok(rows=[["98", "0", "0.5", "0", "49", 0, 1]])}
    assert sw.c_fill(e, Prints(through), end) == ("FILLED", e.entry + 4 * MS)  # type: ignore[arg-type]
    late = {e.entry + 30 * MS: ok(rows=[["98", "1", "0", "98", "0", 1, 0]])}
    assert sw.c_fill(e, Prints(late), end)[0] == "UNFILLED"  # type: ignore[arg-type]
    gap = {e.entry + MS: {"status": "GAP"}, **through}
    assert sw.c_fill(e, Prints(gap), end) == ("GAP", None)  # type: ignore[arg-type]
    short = event("short", level="99")
    above = {
        short.entry: ok(rows=[["99", "1", "0", "99", "0", 1, 0]])
    }  # row 99 > L? no
    assert sw.c_fill(short, Prints(above), end)[0] == "UNFILLED"  # type: ignore[arg-type]
    above = {short.entry: ok(rows=[["100", "1", "0", "100", "0", 1, 0]])}
    assert sw.c_fill(short, Prints(above), end)[0] == "FILLED"  # type: ignore[arg-type]
    assert sw.c_fill(e, Prints({}), e.entry + 2 * MS)[0] == "TRUNCATED"  # type: ignore[arg-type]


def test_footprints_are_sha256_checked_and_never_2024(tmp_path: Path) -> None:
    day = "2022-06-01"
    t = ms(2022, 6, 1)
    path = tmp_path / "footprints" / "BTCUSDT" / f"{day}.jsonl.gz"
    path.parent.mkdir(parents=True)
    with gzip.open(path, "wt") as handle:
        handle.write(json.dumps({"t": t, **ok(sell_sweeps=1)}) + "\n")
    entry = {
        "symbol": "BTCUSDT",
        "day": day,
        "row": "1",
        "output": f"footprints/BTCUSDT/{day}.jsonl.gz",
        "output_sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
    }
    (tmp_path / "footprints" / "manifest.jsonl").write_text(json.dumps(entry) + "\n")
    prints = sw.Footprints(tmp_path)
    row, line = prints.minute("BTCUSDT", t)
    assert row == 1 and line["sell"]["sweeps"] == 1
    with pytest.raises(sw.SweepError, match="no Track A footprint"):
        prints.minute("ETHUSDT", t)
    with pytest.raises(sw.SweepError, match="holdout"):
        prints.minute("BTCUSDT", ms(2024, 1, 1))
    path.write_bytes(gzip.compress(b"{}\n"))
    with pytest.raises(sw.SweepError, match="does not match its sha256"):
        sw.Footprints(tmp_path).minute("BTCUSDT", t)


# ---- the whole count ---------------------------------------------------------------


def test_count_reports_per_year_and_coin_with_no_outcome(tmp_path: Path) -> None:
    start = ms(2020, 12, 1)
    m = flat(start, (ms(2024, 1, 1) - start) // MS)
    h = ms(2022, 6, 1, 10)
    put(m, h, "98.9", "100", "98.95")
    put(m, h + MS, "98.9", "100", "99.5")  # event 1: entry h + 2 min
    h2 = h + 3 * HOUR  # inside the 12-hour bound of event 1; L is now 98.9
    put(m, h2, "98.8", "100", "98.85")
    put(m, h2 + MS, "98.9", "100", "99.5")
    fill = {h + 5 * MS: ok(rows=[["98", "0", "1", "0", "98", 0, 1]])}
    counts = sw.count({"BTCUSDT": m}, Prints({h: ok(sell_sweeps=1), **fill}))  # type: ignore[arg-type]
    cell = counts["per_coin"]["BTCUSDT"]["2022"]
    assert cell["a_events"] == 2 and cell["a_events_min"] == 1
    assert cell["b_events"] == 1 and cell["b_events_min"] == 1
    assert cell["c_fills"] == 1 and cell["c_fills_min"] == 1
    assert counts["per_coin"]["BTCUSDT"]["2021"]["a_events"] == 0
    assert counts["both_coins"]["2022"]["a_events"] == 2
    path, digest = sw.write_counts(
        tmp_path,
        counts,
        code_commit="c" * 40,
        klines_manifest_sha256="k" * 64,
        footprint_manifest_sha256="f" * 64,
    )
    document = json.loads(path.read_text())
    assert document["evidence"] is False and "no returns" in document["step"]
    assert hashlib.sha256(path.read_bytes()).hexdigest() == digest
    text = json.dumps(document)
    for word in ("return_", "net_", "pnl", "win"):
        assert word not in text
    assert (
        "| BTCUSDT | 2022 | 2 | 1 | 1 | 1 | 0 | 1 | 1 | 0 | 0 |"
        in path.with_suffix(".md").read_text()
    )
