"""futures-sweep-reclaim-v1 step 2: trade rules, costs, funding, the gate and
the development report (owner-answer:sweep-reclaim-prereg,
claude-note:step1-count-checks on #516).

Every candle, mark, funding rate, footprint and file here is SYNTHETIC
(invented prices and times), not Binance data.
"""

from __future__ import annotations

import json
from array import array
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from trading_platform_api.research import sweep_reclaim as sw

D = Decimal
MS = 60_000
HOUR = 3_600_000
S = sw.SCALE


def ms(*parts: int) -> int:
    return int(datetime(*parts, tzinfo=UTC).timestamp() * 1000)


def flat(start: int, count: int, price: int = 100) -> sw.Minutes:
    """SYNTHETIC flat minutes: open/close ``price``, low -0.5, high +0.5."""
    return sw.Minutes(
        start,
        array("q", [price * S - S // 2]) * count,
        array("q", [price * S + S // 2]) * count,
        array("q", [price * S]) * count,
        array("q", [price * S]) * count,
    )


def put(m: sw.Minutes, t: int, o: str, h: str, lo: str, c: str) -> None:
    i = (t - m.start) // MS
    assert m.open is not None
    m.open[i], m.high[i], m.low[i], m.close[i] = (int(D(v) * S) for v in (o, h, lo, c))


def event(
    m: sw.Minutes,
    run_start: int,
    reclaim: int,
    direction: str = "long",
    level: str = "100",
) -> sw.Event:
    return sw.Event(
        "BTCUSDT", direction, int(D(level) * S), run_start, reclaim, reclaim + MS
    )


START = ms(2022, 3, 1)


def market_for(m: sw.Minutes, funding: dict[int, Decimal] | None = None) -> sw.Market:
    """SYNTHETIC 1h marks (open 100, high 101, low 99) for every hour."""
    marks = {
        m.start + h * HOUR: (D(100), D(101), D(99)) for h in range(len(m) // 60 + 1)
    }
    return sw.Market(funding or {}, marks, {})


class NoMaintenance:
    def maintenance(self, symbol: str, at: datetime, notional: Decimal) -> Decimal:
        return D(0)


# ---- trade rules ------------------------------------------------------------------


def test_stop_uses_the_run_extreme_but_at_least_half_an_atr() -> None:
    m = flat(START, 2000)
    t0 = START + 100 * MS
    put(m, t0, "100", "100", "99.9", "99.95")  # shallow run: low 99.9
    e = event(m, t0, t0)
    path = sw.trade_path(m, e, 101, D(100), D(2), limit=False)
    assert path.stop == D(99)  # min(99.9 - 0.2, 100 - 1): the 0.5 ATR minimum binds
    assert path.target == D(102)  # entry + 2R
    put(m, t0, "100", "100", "97", "99.95")  # deep run: low 97
    path = sw.trade_path(m, e, 101, D(100), D(2), limit=False)
    assert path.stop == D("96.8") and path.target == D("106.4")  # 97 - 0.1 x 2


def test_target_time_exit_gap_and_same_bar_stop_wins() -> None:
    m = flat(START, 2000)
    t0 = START + 100 * MS
    e = event(m, t0, t0)
    put(m, START + 150 * MS, "100", "102.5", "99.5", "102")  # target 102 touched
    path = sw.trade_path(m, e, 101, D(100), D(2), limit=False)
    assert (path.reason, path.exit_price, path.exit_time) == (
        "TARGET",
        D(102),
        START + 151 * MS,
    )
    m = flat(START, 2000)
    path = sw.trade_path(m, e, 101, D(100), D(2), limit=False)
    assert path.reason == "TIME" and path.exit_index == 101 + 720  # 12 h, at the open
    assert path.exit_time == START + (101 + 720) * MS
    put(m, START + 200 * MS, "100", "103", "98", "100")  # both stop 99 and target 102
    path = sw.trade_path(m, e, 101, D(100), D(2), limit=False)
    assert path.reason == "STOP" and path.both_touch and path.exit_price == D(99)
    m = flat(START, 2000)
    put(m, START + 300 * MS, "98", "98.5", "97", "98")  # opens beyond the stop
    path = sw.trade_path(m, e, 101, D(100), D(2), limit=False)
    assert (path.reason, path.exit_price) == ("STOP_GAP", D(98))
    short = event(m, t0, t0, "short")
    m = flat(START, 2000)
    put(m, START + 120 * MS, "100", "100.5", "97.5", "98")  # short target 98
    path = sw.trade_path(m, short, 101, D(100), D(2), limit=False)
    assert (path.reason, path.stop, path.target) == ("TARGET", D(101), D(98))


def test_c_stop_in_the_fill_minute_is_a_loss_and_no_target_there() -> None:
    m = flat(START, 2000)
    t0 = START + 100 * MS
    e = event(m, t0, t0)
    put(
        m, START + 105 * MS, "100", "103", "98.5", "100"
    )  # fill minute: stop 99 touched
    path = sw.trade_path(m, e, 105, D(100), D(2), limit=True)
    assert path.reason == "STOP" and path.stop_in_fill and path.exit_price == D(99)
    m = flat(START, 2000)
    put(
        m, START + 105 * MS, "100", "103", "99.5", "100"
    )  # target in the fill minute only
    path = sw.trade_path(m, e, 105, D(100), D(2), limit=True)
    assert path.reason == "TIME" and path.exit_index == 105 + 720


def test_end_of_data_never_reads_past_the_last_minute() -> None:
    m = flat(START, 300)
    e = event(m, START + 100 * MS, START + 100 * MS)
    path = sw.trade_path(m, e, 101, D(100), D(2), limit=False)
    assert path.reason == "END_OF_DATA" and path.exit_index == 299


# ---- costs and funding -------------------------------------------------------------


def _value(
    m: sw.Minutes,
    path: sw.Path_,
    market: sw.Market,
    multiplier: Decimal,
    limit: bool = False,
) -> dict[str, Any]:
    return sw.value_trade(
        path,
        1,
        limit=limit,
        multiplier=multiplier,
        notional=D(500),
        symbol="BTCUSDT",
        m=m,
        market=market,
        margins=NoMaintenance(),
        entry_time=m.time(path.entry_index),
    )


def test_costs_at_1x_and_1_5x_and_the_maker_entry_for_c() -> None:
    m = flat(START, 2000)
    e = event(m, START + 100 * MS, START + 100 * MS)
    path = sw.trade_path(m, e, 120, D(100), D(2), limit=False)  # flat: time exit at 100
    base = _value(m, path, market_for(m), D(1))
    stress = _value(m, path, market_for(m), sw.STRESS)
    assert base["gross"] == 0 and base["funding"] == 0
    fill = D(100) * (1 + D("0.0003"))
    proceeds = D(100) * (1 - D("0.0003")) / fill
    expected = (proceeds - 1) - D("0.0005") - D("0.0005") * proceeds
    assert abs(base["net"] - expected) < D("1E-20")
    assert abs(base["costs"] - D("0.0016")) < D("0.000001")  # 0.16 % round trip
    assert abs(stress["costs"] - D("0.0024")) < D("0.00001")  # 0.24 %
    limit = _value(m, path, market_for(m), D(1), limit=True)
    assert abs(limit["costs"] - D("0.0010")) < D(
        "0.000001"
    )  # 2 bps maker + 8 bps taker exit


def test_funding_is_settled_while_the_position_is_open() -> None:
    m = flat(START, 3000)
    e = event(m, START + 100 * MS, START + 100 * MS)
    path = sw.trade_path(m, e, 120, D(100), D(2), limit=False)  # 02:00 -> 14:00
    funding = {
        START: D("0.01"),
        START + 8 * HOUR: D("0.0001"),
        START + 16 * HOUR: D("0.05"),
    }
    valued = _value(m, path, market_for(m, funding), D(1))
    units = 1 / (D(100) * (1 + D("0.0003")))
    expected = -D("0.0001") * units * 100  # only 08:00 is inside
    assert abs(valued["funding"] - expected) < D("1E-20")
    short = sw.value_trade(
        path,
        -1,
        limit=False,
        multiplier=D(1),
        notional=D(500),
        symbol="BTCUSDT",
        m=m,
        market=market_for(m, funding),
        margins=NoMaintenance(),
        entry_time=m.time(120),
    )
    assert short["funding"] > 0  # a short receives a positive rate
    gapped = market_for(m, funding)
    del gapped.marks[START + 5 * HOUR]
    with pytest.raises(sw.SweepError, match="UNAVAILABLE"):
        _value(m, path, gapped, D(1))


# ---- the gate ----------------------------------------------------------------------


def _trades(
    per_year: dict[str, list[str]],
) -> tuple[list[dict[str, Any]], dict[int, Decimal]]:
    trades = []
    for year, nets in per_year.items():
        for n in nets:
            trades.append({"entry_time": f"{year}-06-01T00:00:00Z", "net": D(n)})
    return trades, {id(t): t["net"] - D("0.0008") for t in trades}


def test_gate_decides_on_the_first_failed_condition() -> None:
    good, stressed = _trades(
        {"2021": ["-0.01"] * 100, "2022": ["0.01"] * 150, "2023": ["0.01"] * 150}
    )
    assert sw.gate(good, stressed, D("0.1"), 0)["result"] == "PASS_DEVELOPMENT_GATE"
    few, s2 = _trades({"2022": ["0.01"] * 10, "2023": ["0.01"] * 10})
    assert sw.gate(few, s2, D(0), 0)["deciding_condition"] == "at least 300 trades"
    bad22, s3 = _trades({"2022": ["-0.001"] * 200, "2023": ["0.01"] * 200})
    assert (
        sw.gate(bad22, s3, D(0), 0)["deciding_condition"]
        == "net per trade at 1x above zero in 2022"
    )
    bad23, s4 = _trades({"2022": ["0.01"] * 200, "2023": ["-0.001"] * 200})
    assert (
        sw.gate(bad23, s4, D(0), 0)["deciding_condition"]
        == "net per trade at 1x above zero in 2023"
    )
    thin, s5 = _trades({"2022": ["0.0005"] * 200, "2023": ["0.0005"] * 200})
    assert (
        sw.gate(thin, s5, D(0), 0)["deciding_condition"]
        == "pooled net per trade at 1.5x above zero"
    )
    assert (
        sw.gate(good, stressed, D("0.2501"), 0)["deciding_condition"]
        == "max drawdown on daily equity <= 25%"
    )
    assert sw.gate(good, stressed, D(0), 1)["deciding_condition"] == "no liquidation"


# ---- the 2024 guard and the run's refusals ------------------------------------------


def test_cut_copies_only_and_the_run_refuses_twice_or_on_other_counts(
    tmp_path: Path,
) -> None:
    late = tmp_path / "BTCUSDT_mark_1h.csv"
    late.write_text(
        f"# header\nopen_time,open\n{ms(2023, 12, 31, 23)},1\n{ms(2024, 1, 1)},1\n"
    )
    with pytest.raises(sw.SweepError, match="rows from 2024-01-01"):
        sw._refuse_late_rows(late)
    early = tmp_path / "ok.csv"
    early.write_text(f"# header\nopen_time,open\n{ms(2023, 12, 31, 23)},1\n")
    sw._refuse_late_rows(early)
    with pytest.raises(sw.SweepError, match="holdout"):
        sw.parse_month(iter([]), "BTCUSDT", "2024-01")
    counts = tmp_path / "counts.json"
    counts.write_text("{}")
    with pytest.raises(sw.SweepError, match="posted sha256"):
        sw.development_run(
            tmp_path,
            None,
            tmp_path,
            tmp_path,
            counts,
            tmp_path / "out",
            code_commit="c" * 40,
        )  # type: ignore[arg-type]
    (tmp_path / "out").mkdir()
    (tmp_path / "out" / "development-run.json").write_text("{}")
    with pytest.raises(sw.SweepError, match="already ran"):
        sw.development_run(
            tmp_path,
            None,
            tmp_path,
            tmp_path,
            counts,
            tmp_path / "out",
            code_commit="c" * 40,
        )  # type: ignore[arg-type]


# ---- a tiny end-to-end report -------------------------------------------------------


def test_books_tables_dropped_by_b_and_report_end_to_end() -> None:
    start = ms(2020, 12, 1)
    m = flat(start, (sw.DEV_END_MS - start) // MS)
    atrs = sw.hourly_atr(m)
    market = market_for(m)
    t1 = ms(2022, 5, 3, 10)
    put(m, t1 + 10 * MS, "100", "103", "99.5", "102")  # A/B long hits its target
    t2 = ms(2023, 2, 7, 10)
    put(m, t2 + 30 * MS, "100", "100.5", "97", "98")  # a later stop
    candidates = [
        sw.Candidate(
            "BTCUSDT", event(m, t1 - MS, t1), "SWEEP", ("FILLED", t1 + 2 * MS)
        ),
        sw.Candidate(
            "BTCUSDT", event(m, t1 + 4 * MS, t1 + 4 * MS), "SWEEP", ("UNFILLED", None)
        ),  # busy
        sw.Candidate(
            "BTCUSDT", event(m, t2 - MS, t2), "NO_SWEEP", ("FILLED", t2 + 5 * MS)
        ),
        sw.Candidate(
            "BTCUSDT", event(m, t2 + 20 * HOUR, t2 + 20 * HOUR), "GAP", ("GAP", None)
        ),
    ]
    minutes, atr_map, markets = {"BTCUSDT": m}, {"BTCUSDT": atrs}, {"BTCUSDT": market}
    reports: dict[str, Any] = {}
    for idea in sw.IDEAS:
        base = sw.run_book(
            idea, D(1), candidates, minutes, atr_map, markets, NoMaintenance()
        )
        stress = sw.run_book(
            idea, sw.STRESS, candidates, minutes, atr_map, markets, NoMaintenance()
        )
        reports[idea], stressed = sw.idea_report(idea, base, stress)
        if idea == "A":
            a_trades, a_stressed = base.trades, stressed
    assert reports["A"]["trades"] == 3 and reports["A"]["skipped"]["position_open"] == 1
    assert (
        reports["B"]["trades"] == 1
        and reports["B"]["skipped"]["excluded_for_gaps"] == 1
    )
    assert reports["C"]["c"]["fills"] == 2 and reports["C"]["c"]["unknown_gap"] == 1
    c_first = reports["C"]["trade_list"][0]
    assert c_first["entry_price"] == "100" and c_first["exit_type"] == "TARGET"
    first = reports["A"]["trade_list"][0]
    assert first["exit_type"] == "TARGET" and first["side"] == "long"
    assert D(first["net"]) > D(first["net_1_5x"])  # 1.5x costs more
    assert set(reports["A"]["tables"]["by_year"]) == {"2021", "2022", "2023"}
    assert reports["A"]["tables"]["by_year"]["2022"]["trades"] == 1
    assert reports["A"]["tables"]["by_year"]["2023"]["trades"] == 2
    dropped = sw.dropped_by_b(a_trades, a_stressed)
    assert dropped["2023"]["trades"] == 1 and dropped["gap_excluded_in_a"] == 1
    assert len(reports["A"]["daily_equity_1x"]) == 1095
    assert reports["A"]["gate"]["deciding_condition"] == "at least 300 trades"
    document = {
        "provenance": {"code_commit": "c" * 40},
        "ideas": {**reports, "B": {**reports["B"], "dropped_by_b": dropped}},
        "not_computed": "holdout tests",
    }
    markdown = sw.development_markdown(document, "d" * 64)
    assert "## Idea A: gate FAIL (at least 300 trades)" in markdown
    assert "Events in A but not in B" in markdown
    json.dumps(document, default=str)
