"""`confirmation-study-v1`, stages 1 and 2. ALL DATA SYNTHETIC."""

from __future__ import annotations

import csv
import hashlib
import json
import random
from collections import defaultdict
from dataclasses import replace
from decimal import Decimal
from pathlib import Path
from statistics import median
from typing import Any

import pytest
from trading_platform_api.research import __main__ as main
from trading_platform_api.research import broad_approved as library
from trading_platform_api.research import broad_confirm as bc
from trading_platform_api.research import broad_data as bd
from trading_platform_api.research import broad_files as bf
from trading_platform_api.research import broad_market as bm
from trading_platform_api.research import broad_table as bt
from trading_platform_api.research import broad_trades as tr
from trading_platform_api.research import broad_window as window
from trading_platform_api.research import provenance
from trading_platform_api.research.read_only_report import ReadOnlyError

D = Decimal
HOUR, DAY, FOUR = bd.HOUR_MS, bd.DAY_MS, 4 * bd.HOUR_MS
LATE = {"SOLUSDT": "2022-02-01", "DOGEUSDT": "2022-01-20"}


def market(end: str = "2022-06-10", start: str = "2021-12-01") -> bd.Market:
    """Coins that share most of their moves and their volume; two of them begin late."""
    first, last = bf.ms(start), bf.ms(end)
    shared = random.Random(5)
    steps = range(first, last, bd.QUARTER)
    moves = [(shared.gauss(0, 90), shared.lognormvariate(0, 0.9)) for _ in steps]
    coins = {}
    for k, coin in enumerate(bf.DESIGN_COINS):
        rng, price, rows = random.Random(k), 60_000, []
        begins = bf.ms(LATE.get(coin, start))
        for at, (move, busy) in zip(steps, moves, strict=True):
            opened, price = price, max(9_000, price + int(move + rng.gauss(0, 60)))
            high, low = max(opened, price) + 20, min(opened, price) - 20
            volume = 1 + int(100 * busy * rng.lognormvariate(0, 0.3))
            if at >= begins:
                rows.append([str(at), *map(str, (opened, high, low, price, volume))])
        hours = []
        for i in range(0, len(rows), 4):
            four = rows[i : i + 4]
            high = max(int(row[2]) for row in four)
            low = min(int(row[3]) for row in four)
            volume = sum(int(row[5]) for row in four)
            ends = [str(high), str(low), four[-1][4], str(volume)]
            hours.append([*four[0][:2], *ends])
        funding = [(at, D("0.0001")) for at in range(begins, last, 8 * HOUR)]
        coins[coin] = bd.coin_data(coin, rows, hours, funding)
    return bd.Market(coins, True, {})


@pytest.fixture(scope="module")
def m() -> bd.Market:
    return market()


@pytest.fixture(scope="module")
def done(m: bd.Market) -> tuple[bc.Found, dict[str, Any]]:
    return bc.run(m, draws=50)


def entries_of(m: bd.Market) -> list[bc.Entry]:
    signals = [one for one in library.LIBRARY if one.code in bc.ENTRIES]
    heard = tr.listen(m, signals, "4h")
    keys = [(now, e.coin, e.side) for said in heard.values() for now, e in said.enters]
    marked, tools, base = bc.marks(m, keys), tr.Tools(m), bm.Baseline(m)
    return [bc.Entry(one, heard[one.code], marked, tools, base) for one in signals]


# ---- the marks ---------------------------------------------------------------------------


def test_the_marks_are_those_of_a_count_from_plain_lists(
    m: bd.Market, done: tuple[bc.Found, dict[str, Any]]
) -> None:
    held = {}
    for coin in m.coins:
        tape = m.tape(coin, "4h")
        held[coin] = [tape.candle(i) for i in range(len(tape)) if tape.held(i)]
    place = {c: {x.close_ms: i for i, x in enumerate(held[c])} for c in held}

    def broke(coin: str, at: int, side: int) -> bool | None:
        i = place[coin].get(at)
        if i is None or i < 48:
            return None
        before = held[coin][i - 48 : i]
        if side == 1:
            return held[coin][i].close > max(x.high for x in before)
        return held[coin][i].close < min(x.low for x in before)

    ema: dict[str, list[Decimal | None]] = {}
    for coin, candles in held.items():
        value: Decimal | None = None
        ema[coin] = []
        for i, x in enumerate(candles):
            if i == 199:
                value = sum((y.close for y in candles[:200]), D(0)) / 200
            elif value is not None:
                value += (x.close - value) * 2 / 201
            ema[coin].append(value)

    seen: dict[str, int] = defaultdict(int)
    for line in done[0].signals:
        coin, side = line["coin"], line["side"]
        at = bf.ms(line["signal_time"].replace(" ", "T"))
        yes = blind = 0
        for other in held:
            if other != coin:
                six = [broke(other, at - k * FOUR, side) for k in range(6)]
                yes += any(six)
                blind += not any(six) and None in six
        i = place[coin][at]
        # T5 can speak before 48 candles are there: then the volume is not known.
        before = [x.volume for x in held[coin][i - 48 : i]] if i >= 48 else []
        busy = not before or held[coin][i].volume >= D("1.5") * median(before)
        slow = ema[coin][i]
        trend = slow is not None and side * (held[coin][i].close - slow) > 0
        assert (line["company"], line["A"]) == (yes, int(yes >= 4))
        assert line["A_history_missing"] == int(yes < 4 <= yes + blind)
        assert line["B"] == int(busy and trend)
        assert line["B_history_missing"] == int(busy and slow is None)
        assert line["AB"] == line["A"] * line["B"]
        for name in ("A", "B", "AB", "A_history_missing", "B_history_missing"):
            seen[name] += line[name]
    assert min(seen.values()) > 3, seen


def test_company_and_c1_are_the_broad_studys_own(
    m: bd.Market, done: tuple[bc.Found, dict[str, Any]]
) -> None:
    """B1 with A is M6, B1 with B is C1, and the entries are the study's rows."""
    chosen = [one for one in library.LIBRARY if one.code in (*bc.ENTRIES, "M6", "C1")]
    said, tools, base = tr.listen(m, chosen, "4h"), tr.Tools(m), bm.Baseline(m)
    types, compared = bt.market_types(m), 0
    for one in chosen:
        kind = {"M6": ("own book", "A", "B1"), "C1": ("own book", "B", "B1")}
        wanted = kind.get(one.code, ("entry", "", one.code))
        for row, _ in bt.Bench(tools, one, "4h", said[one.code], base).rows(types):
            if row["stop"] != "with stop":
                continue
            (mine,) = [
                r
                for r in done[0].rows
                if (r["kind"], r["confirmation"], r["signal"]) == wanted
                and all(r[key] == row[key] for key in ("side", "hold", "hours"))
            ]
            for key in set(row) - {"signal", "remark", "comparison"}:
                assert row[key] == mine[key], (one.code, key)
            compared += 1
    assert compared == 6 * (6 + 6 + 5 + 5 + 5)


# ---- stage 1 -----------------------------------------------------------------------------


def test_one_run_is_divided_and_the_own_book_filters_first(m: bd.Market) -> None:
    entry = entries_of(m)[0]
    column = tr.hold(240)
    trades, _, _ = entry.run(column)
    for confirmation in bc.CONFIRMATIONS:
        yes, no = entry.split(trades, confirmation)
        assert sorted([*yes, *no], key=id) == sorted(trades, key=id)
        # By hand: one open trade a coin, over the confirmed signals alone.
        free: dict[str, int] = {}
        wanted = []
        for now, enter in entry.said.enters:
            if not entry.mark(now, enter).by(confirmation):
                continue
            if now + tr.ENTRY_DELAY < free.get(enter.coin, 0):
                continue
            made = tr.make_trade(entry.tools, now, enter, column, stopped=True)
            if isinstance(made, tr.Trade):
                wanted.append((made.coin, made.now, made.net_stress))
                free[enter.coin] = made.free
        own = entry.run(column, confirmation)[0]
        assert [(t.coin, t.now, t.net_stress) for t in own] == wanted
        assert {t.now for t in own} != {t.now for t in yes} or confirmation == "AB"


def trade(day: str, side: int, net: str, coin: str = "BTCUSDT") -> tr.Trade:
    now = bf.ms(day)
    entry = now + tr.ENTRY_DELAY
    return tr.Trade(
        coin=coin, side=side, now=now, entry=entry, out=entry + HOUR, free=entry + HOUR,
        why="time", gross=D(net), cost_in=D(0), cost_out=D(0), funding=D(0),
        risk=D("0.05"), marks=(),
    )  # fmt: skip


def test_the_random_control_takes_whole_days_of_the_same_year_and_side() -> None:
    trades = [
        trade("2022-03-01", 1, "0.04"),
        trade("2022-03-01", 1, "0.02", "ETHUSDT"),  # goes with its day
        trade("2022-03-05", 1, "-0.01"),
        trade("2022-03-09", -1, "0.50"),  # the other side
        trade("2023-03-09", 1, "0.50"),  # another year
    ]
    signals = [(t.now, t.side) for t in trades]
    found = bc.random_control(trades, signals, [trades[2]], "x", 2_000)
    # Two long days in 2022: each is drawn half the time, and both are as good.
    assert found["share_as_good"] == "1.000" and found["draw_days"] == 1
    assert (found["draw_trades_least"], found["draw_trades_most"]) == (1, 2)
    found = bc.random_control(trades, signals, trades[:2], "x", 2_000)
    assert D(found["share_as_good"]) == pytest.approx(D("0.5"), abs=D("0.04"))
    # A day with a signal but no trade is drawn too, and is not as good.
    empty = [*signals, (bf.ms("2022-04-01"), 1)]
    found = bc.random_control(trades, empty, [trades[2]], "x", 2_000)
    assert D(found["share_as_good"]) == pytest.approx(D("0.667"), abs=D("0.04"))
    assert found["draws_without_a_trade"] > 0 == found["draw_trades_least"]
    # All days taken, nothing put back: every draw is the thing itself.
    whole = bc.random_control(trades, signals, trades, "x", 20)
    assert whole["share_as_good"] == "1.000" and whole["draw_trades_least"] == 5
    assert whole == bc.random_control(trades, signals, trades, "x", 20)
    assert bc.random_control(trades, signals, [], "x") == {"draws": 0}


def test_the_tables_can_be_recounted_from_the_trades(
    m: bd.Market, done: tuple[bc.Found, dict[str, Any]], tmp_path: Path
) -> None:
    found, beside = done
    text = bc.write(tmp_path, m, found, beside, "c" * 40)
    report = json.loads((tmp_path / "confirmation-report.json").read_bytes())
    assert "SYNTHETIC" in text and len(report["tables"]) == 6
    for name, sha in report["tables"].items():
        assert hashlib.sha256((tmp_path / name).read_bytes()).hexdigest() == sha
        assert sha in text

    def lines(name: str) -> list[dict[str, str]]:
        with (tmp_path / name).open(encoding="utf-8", newline="") as handle:
            return list(csv.DictReader(handle))

    trades: dict[tuple[str, ...], list[dict[str, str]]] = defaultdict(list)
    for one in lines("confirmation-trades.csv"):
        key = ("kind", "confirmation", "signal", "side_run", "hold")
        trades[tuple(one[k] for k in key)].append(one)
    whole = 0
    for one in lines("confirmation-comparison.csv"):
        if one["hours"] != "all":
            continue
        own = trades["entry", "", one["signal"], one["side"], one["hold"]]
        kind, _, name = one["by"].partition(" ")
        if kind == "year":
            own = [t for t in own if t["entry_time"].startswith(name)]
        if kind == "coin":
            own = [t for t in own if t["coin"] == name]
        split: dict[bool, list[Decimal]] = {True: [], False: []}
        for t in own:
            is_in = all(t[letter] == "1" for letter in one["confirmation"])
            split[is_in].append(D(t["after_costs_1_5x"]))
        assert int(one["confirmed_trades"]) == len(split[True])
        assert int(one["other_trades"]) == len(split[False])
        assert int(one["winners_left_out"]) == sum(x > 0 for x in split[False])
        for name, values in (("confirmed", split[True]), ("other", split[False])):
            if values:
                mean = sum(values) / len(values)
                got = D(one[f"{name}_per_trade"])
                assert got == pytest.approx(mean, abs=D("2e-9"))
        whole += kind == "whole"
    assert whole == 17 * 3 * 3
    rows = lines("confirmation-table.csv")
    assert len(rows) == len(found.rows) >= 17 * 6 * 10
    for one in rows:
        if one["kind"] == "own book" and one["hours"] == "all":
            key = (one["kind"], one["confirmation"], one["signal"], one["side"])
            own = trades[(*key, one["hold"])]
            assert int(one["trades"]) == len(own)
            total = sum((D(t["after_costs_1_5x"]) for t in own), D(0)) / 7
            if own:
                got = D(one["after_costs_1_5x"])
                assert got == pytest.approx(total, abs=D("2e-6"))


def test_nothing_is_known_before_its_candle_is_complete(
    done: tuple[bc.Found, dict[str, Any]],
) -> None:
    cut = "2022-04-13"
    short = market(cut)
    found, _ = bc.run(short, draws=1)
    until = [one for one in done[0].signals if one["signal_time"] <= f"{cut} 00:00"]
    assert found.signals == until and len(until) > 100


# ---- stage 2 -----------------------------------------------------------------------------


class Fake:
    """An entry whose trades are given: (day, side, net, confirmed)."""

    def __init__(self, code: str, given: list[tuple[str, str, bool]]) -> None:
        self.signal = type("S", (), {"code": code})
        self.given = [(trade(day, 1, net), yes) for day, net, yes in given]

    def run(self, column: Any) -> tuple[list[tr.Trade], dict[str, int], list[Any]]:
        return [t for t, _ in self.given], {}, []

    def split(self, trades: Any, confirmation: str) -> tuple[list[Any], list[Any]]:
        return [t for t, yes in self.given if yes], [
            t for t, yes in self.given if not yes
        ]


def test_the_confirmation_must_add_in_two_of_three_years() -> None:
    def years(*each: tuple[str, str]) -> list[tuple[str, str, bool]]:
        given = []
        for y, (yes, no) in zip((2022, 2023, 2024), each, strict=True):
            given += [(f"{y}-02-01", yes, True)] if yes else []
            given += [(f"{y}-02-02", no, False)] if no else []
        return given

    def won(*members: list[tuple[str, str, bool]]) -> tuple[dict[str, Any], int]:
        made = [(Fake(f"E{k}", one), tr.hold(48)) for k, one in enumerate(members)]
        return bc.added(made, "A")  # type: ignore[arg-type]

    good = years(("0.02", "0.01"), ("0.02", "0.01"), ("0.00", "0.01"))
    assert won(good, good)[1] == 2
    # Equal weight, however many trades: +0.01 and -0.03 make a year lost.
    bad = years(("0.00", "0.03"), ("0.02", "0.01"), ("0.02", "0.01"))
    shown, count = won([*good, *[("2022-02-01", "0.02", True)] * 50], bad)
    assert shown["2022"]["mean"] == "-0.010000000" and count == 1
    assert shown["2024"]["mean"] == "0.000000000" and not shown["2024"]["won"]
    # A year without one of the two sides is not won, whatever the other member did.
    for gap in (("", "0.01"), ("0.02", ""), ("", "")):
        shown, count = won(good, years(gap, ("0.02", "0.01"), ("0.02", "0.01")))
        assert shown["2022"]["mean"] is None and not shown["2022"]["won"]
        assert count == 1


def test_a_member_needs_30_trades_and_a_book_two_members(
    m: bd.Market, monkeypatch: pytest.MonkeyPatch
) -> None:
    entries = entries_of(m)
    counts = {"B1": 30, "T5": 30, "L4": 29}

    def fixed(entry: bc.Entry, confirmation: str) -> bc.Member:
        hours = {"B1": 24, "T5": 48, "L4": 8}[entry.signal.code]
        return bc.Member(entry, tr.hold(hours), False, {}, counts[entry.signal.code])

    monkeypatch.setattr(bc, "member", fixed)
    found = bc.Found()
    one = bc.book(entries, "A", bc.Table(m, found), found)
    assert one["members"] == ["B1", "T5"]
    assert not one["every_member"]["L4"]["in_the_book"]
    rows = {(r["kind"], r["hours"]): r for r in found.rows}
    assert len(rows) == 6
    for kind, wanted in (
        ("book", lambda e, h: e.run(tr.hold(h), "A")[0]),
        ("control: other trades", lambda e, h: e.split(e.run(tr.hold(h))[0], "A")[1]),
        ("control: unfiltered entries", lambda e, h: e.run(tr.hold(h))[0]),
    ):
        # The same holds in the controls, and each member half of the book.
        trades = [*wanted(entries[0], 24), *wanted(entries[1], 48)]
        row = rows[kind, "all"]
        assert row["trades"] == len(trades) > 0
        total = sum(t.net_stress for t in trades) / 14
        assert D(row["after_costs_1_5x"]) == pytest.approx(total, abs=D("1e-6"))
        assert row["control"] is (kind != "book")
    counts["T5"] = 29
    alone = bc.book(entries, "A", bc.Table(m, found), found)
    assert alone["members"] == ["B1"] and "two needed" in alone["why_not"][0]
    assert not bc.choose([alone])[0]["goes_on"]


@pytest.mark.parametrize("rare_below", [60, 15])
def test_the_hold_is_the_final_hold_of_the_confirmed_member_alone(
    m: bd.Market, rare_below: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(bt, "RARE_BELOW", rare_below)  # the market here is short
    chosen = set()
    for entry in entries_of(m):
        for confirmation in bc.CONFIRMATIONS:
            found = bc.member(entry, confirmation)
            days = {
                now // DAY
                for now, enter in entry.said.enters
                if entry.mark(now, enter).by(confirmation)
                and now >= bf.ms("2022-01-01")
            }
            assert found.rare is (len(days) < rare_below)
            wanted: Any = tr.hold(48)
            if not found.rare:
                best = None
                for column in entry.bench.columns:
                    own = entry.run(column, confirmation)[0]
                    if 2 * sum(t.cost_share <= D("0.10") for t in own) < len(own):
                        continue
                    score = bt.score(bt.series(bt.daily(own), bt.FIRST_DAY, bt.END_DAY))
                    if score is not None and (best is None or score > best):
                        best, wanted = score, column
            assert found.column == wanted
            chosen.add(wanted.name)
            own = entry.run(wanted, confirmation)[0]
            assert found.trades == sum(t.entry >= bf.ms("2022-01-01") for t in own)
    assert chosen == {"48h"} if rare_below == 60 else len(chosen) > 2


def test_at_most_two_go_on_and_nothing_replaces_a_book_that_fails() -> None:
    def one(name: str, score: str, *why: str) -> dict[str, Any]:
        return {"book": f"BOOK {name}", "_score": D(score), "why_not": list(why)}

    def going(*books: dict[str, Any]) -> list[str]:
        return [b["book"][5:] for b in bc.choose(books) if b["goes_on"]]

    assert going(one("KA", "1.1"), one("KB", "1.4"), one("KAB", "1.2")) == ["KB", "KAB"]
    assert going(one("KA", "1.1"), one("KB", "1.4", "x"), one("KAB", "1.2")) == [
        "KAB",
        "KA",
    ]
    assert going(one("KA", "1.1", "x"), one("KB", "1.4", "x"), one("KAB", "1")) == [
        "KAB"
    ]
    assert going(one("KA", "9", "x")) == []


def test_every_condition_can_stop_a_book(
    m: bd.Market, monkeypatch: pytest.MonkeyPatch
) -> None:
    entries, found = entries_of(m), bc.Found()
    table = bc.Table(m, found)
    monkeypatch.setattr(
        bc, "member", lambda e, k: bc.Member(e, tr.hold(48), False, {}, 99)
    )
    monkeypatch.setattr(bc.Book, "not_qualified", lambda self: [])
    for won, stops in ((1, True), (2, False), (3, False)):
        monkeypatch.setattr(bc, "added", lambda members, k, won=won: ({}, won))
        assert bool(bc.book(entries, "A", table, found)["why_not"]) is stops
    monkeypatch.setattr(bc.Book, "not_qualified", lambda self: ["score below 1.0"])
    assert bc.book(entries, "A", table, found)["why_not"] == ["score below 1.0"]
    monkeypatch.setattr(
        bc,
        "member",
        lambda e, k: bc.Member(
            e, None if e.signal.code == "L4" else tr.hold(48), False, {}, 99
        ),
    )
    monkeypatch.setattr(bc.Book, "not_qualified", lambda self: [])
    assert "back to the owner" in bc.book(entries, "A", table, found)["why_not"][0]


# ---- the guards --------------------------------------------------------------------------


def test_rows_from_2025_and_check_coins_are_refused(
    m: bd.Market, tmp_path: Path
) -> None:
    with pytest.raises(ReadOnlyError, match="NOT_THE_SCREEN"):
        bc.run(replace(m, limits=window.WINDOW))
    with pytest.raises(ReadOnlyError, match="NOT_THE_SCREEN"):
        bc.run(bd.Market({"LTCUSDT": m.coins["BTCUSDT"]}, True, {}))
    # Real data needs the approved texts and all seven coins.
    with pytest.raises(ReadOnlyError, match="LIBRARY_NOT_APPROVED"):
        bc.run(replace(m, synthetic=False), tmp_path)
    texts = Path(__file__).parents[2] / library.TEXTS_FOLDER
    few = {coin: m.coins[coin] for coin in list(m.coins)[:6]}
    with pytest.raises(ReadOnlyError, match="all seven"):
        bc.run(bd.Market(few, False, {}), texts)
    row = [str(bf.SCREEN_END), "5", "6", "4", "5", "1"]
    with pytest.raises(ReadOnlyError, match="FROM_2025"):
        bd.coin_data("BTCUSDT", [row], [row], [])
    with pytest.raises(ReadOnlyError, match="CHECK_COIN"):
        bd.coin_data("LTCUSDT", [], [], [])


def test_the_command_runs_only_with_its_texts_and_file_check(
    m: bd.Market,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(provenance, "code_commit", lambda git: "a" * 40)
    monkeypatch.setattr(bc, "low_priority", lambda: "")
    texts = Path(__file__).parents[2] / library.TEXTS_FOLDER
    (tmp_path / "files.json").write_text("{}")

    def go(texts: Path, sha: str) -> int:
        given = {
            "data": tmp_path,
            "files": tmp_path / "files.json",
            "files-sha256": sha,
            "texts": texts,
            "out": tmp_path / "out",
        }
        arguments = [part for k, v in given.items() for part in (f"--{k}", str(v))]
        return main.main(["confirmation-study", *arguments])

    assert go(tmp_path, "0" * 64) == 2
    assert "LIBRARY_NOT_APPROVED" in capsys.readouterr().err
    assert go(texts, "0" * 64) == 2
    assert "WRONG_FILE_CHECK" in capsys.readouterr().err
    assert not (tmp_path / "out").exists()
    small = bd.Market(m.coins, True, {"a.csv": "b" * 64})
    monkeypatch.setattr(bc, "load", lambda *given: small)
    monkeypatch.setattr(bc.run, "__kwdefaults__", {"minimums": None, "draws": 5})
    assert go(texts, "1" * 64) == 0
    report = json.loads((tmp_path / "out/confirmation-report.json").read_bytes())
    assert report["file_check_sha256"] == "1" * 64 and report["code_commit"] == "a" * 40
    assert report["files"] == {"a.csv": "b" * 64}
    assert str(tmp_path) not in json.dumps(report) + capsys.readouterr().out
