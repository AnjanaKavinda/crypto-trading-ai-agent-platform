"""The trade-check diagnostic of ``l2-free-pilot-v1`` (#516).

Every price, size, trade and file here is SYNTHETIC. No network, no real data.
"""

from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import os
import random
import re
import sys
from collections import Counter
from decimal import Decimal
from fractions import Fraction
from pathlib import Path
from typing import Any

import httpx
import pytest
from trading_platform_api.research import l2_day as ld
from trading_platform_api.research import l2_pilot0 as stage0
from trading_platform_api.research import l2_pilot1 as l1
from trading_platform_api.research import l2_trade_check as tc
from trading_platform_api.research.l2_book import Source
from trading_platform_api.research.l2_trade_check_synthetic import START, Made, make
from trading_platform_api.research.read_only_report import ReadOnlyError

REPO = Path(__file__).resolve().parents[2]
COMMIT = "a" * 40
LEAST = 1000  # used orders; the made books are small


def measured(made: Made, folder: Path) -> tuple[tc.Figures, dict[str, Any]]:
    found = tc.measure_made(made, folder)
    return found, tc.verdict(found, LEAST)


def met(result: dict[str, Any]) -> list[str]:
    return [name for name, yes in result["build_wrong_needs_any"].items() if yes]


# ---- known books --------------------------------------------------------------------


def test_a_correct_book_shows_that_the_rule_is_too_strict(tmp_path: Path) -> None:
    found, result = measured(Made(), tmp_path)
    assert result["verdict"] == tc.STRICT and result["highest_at_ms"] == 0
    assert found.used[tc.NONE].matched == found.used[tc.NONE].orders > LEAST
    assert found.rule["all"][0] == found.rule["all"][1] == found.rows


def test_sweeps_fail_the_rule_and_leave_the_match_alone(tmp_path: Path) -> None:
    found, result = measured(Made(sweeps=0.3), tmp_path)
    good, rows = found.rule["all"]
    assert good * 2 < rows  # the stopped run's kind of figure, from a correct book
    assert found.rule["first"][0] == found.rule["first"][1] < rows
    assert result["verdict"] == tc.STRICT


@pytest.mark.parametrize("moves", [1, 4, 8])
def test_a_quote_that_moves_between_updates_is_never_a_wrong_build(
    tmp_path: Path, moves: int
) -> None:
    for seed in range(3):
        found, result = measured(Made(moves=moves, seed=seed), tmp_path)
        assert result["verdict"] == tc.UNCLEAR
        # T7: soon after its update the quote has had less time to move.
        soon, used = found.soon, found.used[tc.NONE]
        assert Fraction(*soon.match) > Fraction(*used.match)
    if moves > 1:  # the owner's change: this one alone is not enough
        assert met(result) == ["the highest match is under 70%"]


@pytest.mark.parametrize(
    ("made", "peak"),
    [
        (Made(late_ms=200), 200),
        (Made(late_ms=2000), 2000),
        (Made(late_ms=200, moves=4), 200),
        (Made(late_ms=2000, sweeps=0.3), 2000),
    ],
)
def test_a_late_book_is_out_of_step(tmp_path: Path, made: Made, peak: int) -> None:
    _, result = measured(made, tmp_path)
    assert result["verdict"] == tc.WRONG and result["highest_at_ms"] == peak


@pytest.mark.parametrize(
    "made", [Made(swapped=True), Made(ticks_off=1), Made(ticks_off=-1)]
)
def test_swapped_sides_or_a_tick_too_far_is_a_wrong_build(
    tmp_path: Path, made: Made
) -> None:
    _, result = measured(made, tmp_path)
    assert result["verdict"] == tc.WRONG
    assert "the other side's match is at or above the match at no shift" in met(result)


def test_a_book_stuck_half_of_the_time_is_unclear(tmp_path: Path) -> None:
    found, result = measured(Made(frozen=True), tmp_path)
    assert result["verdict"] == tc.UNCLEAR
    assert met(result) == ["the highest match is under 70%"]
    assert abs(Fraction(*found.used[tc.NONE].match) - Fraction(1, 2)) < Fraction(1, 10)


def test_missing_stretches_show_in_two_tables_and_not_in_the_verdict(
    tmp_path: Path,
) -> None:
    # A limit of the approved text, kept in view: only the first order after an
    # update is used, so a book file with holes still gives "Rule too strict".
    # 4,400 updates end with the book present: only the stretches inside are missing.
    found, result = measured(Made(holes=True, updates=4400), tmp_path)
    assert result["verdict"] == tc.STRICT
    good, rows = found.rule["first"]  # T2: with sweeps alone this stays high
    assert good * 10 < rows * 7
    away = tc.tables(found)["T5"]["to_the_nearest_update_ms"]["95th"]
    assert Decimal(away) > 1000  # T5: 26 ms apart, no trade is 1 s from an update


def test_too_few_used_orders_give_no_verdict(tmp_path: Path) -> None:
    found, result = measured(Made(orders=0.05), tmp_path)
    assert not result["enough_orders"] and result["verdict"] == tc.UNCLEAR
    assert tc.verdict(found, 100)["verdict"] == tc.STRICT  # the limit alone did it
    late = tc.measure_made(Made(orders=0.05, late_ms=2000), tmp_path)
    assert tc.verdict(late, LEAST)["verdict"] == tc.UNCLEAR
    assert tc.LEAST_ORDERS == 50_000


# ---- the verdict's limits -------------------------------------------------------------


def figures(match: dict[int, tuple[int, int]], **changes: Any) -> tc.Figures:
    """Figures a hair inside every limit of "Rule too strict", then changed."""
    found = tc.Figures(rows=1_000_000, orders=500_000, outside=9_999)
    found.rule = {"used": (95, 100)}
    for shift, tally in zip(tc.SHIFTS, found.used, strict=True):
        tally.matched, tally.orders = match.get(shift, (30_000, 50_000))
    for name, value in changes.items():
        setattr(found, name, value)
    return found


TOP = {0: (45_000, 50_000)}  # 90%, and 60% at 2 s


@pytest.mark.parametrize(
    ("found", "wanted"),
    [
        (figures(TOP), tc.STRICT),
        (figures({0: (44_999, 50_000)}), tc.UNCLEAR),
        (figures({**TOP, 100: (45_001, 50_000)}), tc.STRICT),
        (figures({**TOP, 200: (45_001, 50_000)}), tc.WRONG),
        (figures({**TOP, 200: (45_000, 50_000)}), tc.STRICT),  # a tie: nearest zero
        (figures({**TOP, 2000: (30_001, 50_000)}), tc.UNCLEAR),
        (figures({**TOP, -2000: (30_001, 50_000)}), tc.UNCLEAR),
        (figures(TOP, rule={"used": (9_499, 10_000)}), tc.UNCLEAR),
        (figures(TOP, other_used=44_999), tc.STRICT),
        (figures(TOP, other_used=45_000), tc.WRONG),
        (figures(TOP, outside=10_000), tc.WRONG),
        (figures(TOP, orders=500_001), tc.UNCLEAR),  # under 10% of all orders
        (figures({0: (44_999, 49_999)}), tc.UNCLEAR),  # under 50,000
        # Enough at no shift, but not at the shift with the highest match.
        (figures({**TOP, 200: (49_000, 49_999)}), tc.UNCLEAR),
        # Under 70%: alone it is unclear, with another condition it is wrong.
        (figures(dict.fromkeys(tc.SHIFTS, (30_000, 50_000))), tc.UNCLEAR),
        (figures(dict.fromkeys(tc.SHIFTS, (30_000, 50_000)), outside=10_000), tc.WRONG),
    ],
)
def test_each_limit_of_the_verdict(found: tc.Figures, wanted: str) -> None:
    assert tc.verdict(found)["verdict"] == wanted


# ---- the same measurement as the run --------------------------------------------------


def rough_files(seed: int, folder: Path) -> dict[str, Path]:
    """SYNTHETIC: ties, silences, lost connections, late rows, sweeps, wide spreads."""
    chance = random.Random(seed)
    middle, at = 10_000, START + 500_000
    book, trades = [], []
    sign = {"ask": 1, "bid": -1}

    def snapshot() -> None:
        for side, step in sign.items():
            for n in range(1, 40):
                book.append((at, at + 7, "true", side, middle + step * n, 3))

    for _ in range(4):  # before the first snapshot
        trades.append((at - chance.randint(1, 400_000), "buy", middle + 1))
    snapshot()
    for _ in range(400):
        before = at
        lost = chance.random() < 0.03  # a silence, then a snapshot
        steps = [1, 20_000, 26_000, 26_000, 100_000, 1_500_000]
        at += 4_000_000 if lost else chance.choice(steps)
        for _ in range(chance.choice([0, 1, 1, 2, 4])):
            side = chance.choice(["buy", "sell"])
            step = 1 if side == "buy" else -1
            time = chance.choice([at, before, chance.randint(before, at)])
            first = middle + step * chance.choice([1, 1, 1, 2, -1, 30])
            for n in range(chance.choice([1, 1, 1, 3, 8])):
                trades.append((time, side, first + step * (n // 2)))
        if lost:
            snapshot()
            continue
        move = chance.choice([0, 0, 0, 1, -1, 3])
        for side, step in sign.items():
            for n in range(-3, 4):
                price = middle + n
                if move and (price - middle - move) * step <= 0:
                    book.append((at, at + 7, "false", side, price, 0))
            book.append((at, at + 7, "false", side, middle + move + step, 4))
        if chance.random() < 0.05:  # the best ask is taken away: a wider spread
            book.append((at, at + 7, "false", "ask", middle + move + 1, 0))
        middle += move
    for n in range(3):  # after the last book row
        trades.append((at + 1 + n, "sell", middle - 1))
    trades.sort(key=lambda trade: trade[0])
    lines = [
        [
            f"binance-futures,BTCUSDT,{t},{seen},{flag},{side},{price}.0,{size}"
            for t, seen, flag, side, price, size in book
        ],
        [
            f"binance-futures,BTCUSDT,{t},{t + 9},{n},{side},{price},1"
            for n, (t, side, price) in enumerate(trades)
        ],
    ]
    paths = {}
    for kind, rows in zip(stage0.KINDS, lines, strict=True):
        paths[kind] = folder / f"{kind}-{seed}.csv.gz"
        text = "\n".join([stage0.COLUMNS[kind], *rows]) + "\n"
        paths[kind].write_bytes(gzip.compress(text.encode(), mtime=0))
    return paths


def rows_of(path: Path) -> list[list[str]]:
    return [line.split(",") for line in gzip.open(path, "rt").read().splitlines()[1:]]


def by_hand(paths: dict[str, Path]) -> dict[str, Any]:
    """The tables' figures the plain way, straight from the files' text."""
    states: list[tuple[int, bool, int | None, int | None]] = []
    levels: dict[str, dict[Decimal, str]] = {"ask": {}, "bid": {}}
    rows = rows_of(paths[stage0.BOOK])
    for number, row in enumerate(rows):
        time, flag, side, price = int(row[2]), row[4] == "true", row[5], Decimal(row[6])
        fresh = number == 0 or rows[number - 1][2:5] != row[2:5]
        if flag and fresh:
            levels = {"ask": {}, "bid": {}}
        levels[side][price] = row[7]
        if Decimal(row[7]) == 0:
            del levels[side][price]
        last_of_update = number + 1 == len(rows) or rows[number + 1][2] != row[2]
        if last_of_update:
            ask, bid = levels["ask"], levels["bid"]
            states.append(
                (
                    time,
                    flag,
                    int(min(ask)) if ask else None,
                    int(max(bid)) if bid else None,
                )
            )
    trades = [(int(r[2]), r[5], int(r[6])) for r in rows_of(paths[stage0.TRADES])]
    grouped: list[tuple[int, str, list[int]]] = []
    for time, side, price in trades:
        if grouped and grouped[-1][:2] == (time, side):
            grouped[-1][2].append(price)
        else:
            grouped.append((time, side, [price]))
    found: dict[str, Any] = {"used": [], "every": [], "ticks": []}
    for shift in tc.SHIFTS:
        used, every, ticks = [0, 0], [0, 0], Counter[int]()
        for (start, _, *one), (end, reset, *two) in zip(states, states[1:]):
            if reset:
                continue
            inside = [o for o in grouped if start < o[0] + shift * 1000 <= end]
            for place, (_, side, prices) in enumerate(inside):
                mine = 0 if side == "buy" else 1
                match = prices[0] in (one[mine], two[mine])
                every = [every[0] + match, every[1] + 1]
                if place == 0:
                    used = [used[0] + match, used[1] + 1]
                    best = one[mine]
                    away = 21 if best is None else min(abs(prices[0] - best), 21)
                    ticks[away] += 1
        found["used"].append(tuple(used))
        found["every"].append(tuple(every))
        found["ticks"].append(ticks)
    known = [
        (start, end)
        for (start, *_), (end, reset, *_) in zip(states, states[1:])
        if not reset
    ]
    found["outside"] = sum(
        not any(start < time <= end for start, end in known) for time, _, _ in trades
    )
    found["nearest"] = Counter(
        min(abs(time - state[0]) for state in states) for time, _, _ in trades
    )
    return found


@pytest.mark.parametrize("seed", range(6))
def test_every_figure_is_the_one_counted_by_hand(tmp_path: Path, seed: int) -> None:
    paths = rough_files(seed, tmp_path)
    book = Source(paths[stage0.BOOK], stage0.BOOK, tc.COIN, tc.DAY)
    trades = tc.TradeFile(paths[stage0.TRADES], stage0.TRADES, tc.COIN, tc.DAY)
    found, hand = tc.Measure(book, trades).run(lambda: None), by_hand(paths)
    assert [tally.match for tally in found.used] == hand["used"]
    assert [tally.match for tally in found.every] == hand["every"]
    assert [tally.ticks for tally in found.used] == hand["ticks"]
    assert found.outside == hand["outside"] > 0
    assert found.nearest == hand["nearest"]
    # The rule itself: the same raw rows and the same result as the run's own loop.
    day = ld.process(
        Source(paths[stage0.BOOK], stage0.BOOK, tc.COIN, tc.DAY),
        Source(paths[stage0.TRADES], stage0.TRADES, tc.COIN, tc.DAY),
        lambda: None,
    )
    seen = day.counts["integrity"]
    assert found.rule["all"] == (seen["trades_good"], seen["trades"])
    assert found.rule["first"][1] + found.rule["later"][1] == found.rows
    assert found.rule["used"][1] <= found.rule["first"][1]
    assert sum(found.per_update.values()) == len(known_intervals(paths))


def known_intervals(paths: dict[str, Path]) -> list[str]:
    updates: dict[str, str] = {}
    for row in rows_of(paths[stage0.BOOK]):
        updates.setdefault(row[2], row[4])
    return [flag for flag in list(updates.values())[1:] if flag == "false"]


# ---- the command ----------------------------------------------------------------------


class World:
    """A SYNTHETIC vendor that has the two files, and only those."""

    def __init__(self, folder: Path, made: Made) -> None:
        paths = make(made, folder)
        self.bodies = {kind: path.read_bytes() for kind, path in paths.items()}
        self.asked: list[tuple[str, str]] = []
        self.md5: str | None = "right"

    def __call__(self, request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        self.asked.append((request.method, url))
        kind = next(k for k in stage0.KINDS if f"/{k}/2026/10/01/BTCUSDT.csv.gz" in url)
        body = self.bodies[kind]
        if request.method == "HEAD":
            return httpx.Response(200, headers={"content-length": str(len(body))})
        headers = {}
        if self.md5 == "right":
            headers = {"x-md5": hashlib.md5(body, usedforsecurity=False).hexdigest()}
        elif self.md5:
            headers = {"x-md5": self.md5}
        return httpx.Response(200, headers=headers, stream=httpx.ByteStream(body))

    @property
    def gets(self) -> int:
        return sum(method == "GET" for method, _ in self.asked)


@pytest.fixture
def world(tmp_path: Path, monkeypatch: Any) -> World:
    world = World(tmp_path, Made(sweeps=0.3))
    monkeypatch.setattr(
        tc, "BYTES", {kind: len(body) for kind, body in world.bodies.items()}
    )
    monkeypatch.setattr(tc, "check_space", lambda root, floor: None)
    monkeypatch.setattr(tc, "check_code", lambda checkout, commit: commit)
    monkeypatch.setattr(tc, "low_priority", lambda: "unchanged")
    monkeypatch.setattr(tc, "LEAST_ORDERS", LEAST)
    monkeypatch.setattr(tc.verdict, "__defaults__", (LEAST,))
    found = tc.measure_made(Made(sweeps=0.3), tmp_path)
    monkeypatch.setattr(tc, "STOPPED_AT", tc.percent(found.rule["all"]))
    monkeypatch.setattr(tc.check_same, "__defaults__", (tc.STOPPED_AT,))
    return world


def run(world: World, root: Path, *more: str) -> int:
    parser = argparse.ArgumentParser()
    tc.add_command(parser.add_subparsers())
    line = ["l2-pilot-trade-check", "--checkout", str(REPO), "--commit", COMMIT]
    args = parser.parse_args([*line, "--data", str(root), *more])
    vendor = stage0.Vendor(httpx.MockTransport(world), sleep=lambda seconds: None)
    return tc.run_command(args, vendor)


def left(root: Path) -> list[str]:
    return sorted(
        p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file()
    )


def test_the_one_run(
    world: World, tmp_path: Path, monkeypatch: Any, capsys: Any
) -> None:
    def never(*args: Any, **kwargs: Any) -> Any:
        raise AssertionError("a detector or the run's own loop was started")

    for name in ("Absorption", "Refill", "GridRefill", "Walls", "Day", "holds"):
        monkeypatch.setattr(ld, name, never)
    root = tmp_path / "data"
    (root / "stage1").mkdir(parents=True)
    (root / "stage1" / "kept.json").write_text("{}")
    os.utime(root / "stage1" / "kept.json", (1, 1))
    os.utime(root / "stage1", (1, 1))
    assert run(world, root) == 0
    shown = capsys.readouterr().out
    assert left(root) == [
        "stage1/kept.json",
        "trade-check.lock",
        f"trade-check/{tc.REPORT}.json",
        f"trade-check/{tc.REPORT}.md",
    ]
    assert (root / "stage1").stat().st_mtime == 1
    data = (root / "trade-check" / f"{tc.REPORT}.json").read_bytes()
    text = (root / "trade-check" / f"{tc.REPORT}.md").read_text()
    assert text in shown and hashlib.sha256(data).hexdigest() in text
    assert f"**Result: {tc.STRICT}**" in text and str(tmp_path) not in shown
    assert all(f"## T{n}. " in text for n in range(1, 8))
    report = json.loads(data)
    assert list(report["tables"]) == [f"T{n}" for n in range(1, 8)]
    # Nothing that must not be shown. A hash can hold any digits, so it is left out.
    plain = re.sub(r"[0-9a-f]{40,64}", "", text + data.decode()).lower()
    for price in ("50000", "49999", "50001", "49998", "500000"):
        assert price not in plain
    for word in ("buy", "sell", "ask", "bid", "hour", "mid ", "detector a"):
        assert word not in plain
    # A second run is refused before anything is asked of the vendor.
    asked = len(world.asked)
    assert run(world, root) == 2 and len(world.asked) == asked
    assert "ALREADY_DONE" in capsys.readouterr().err


def test_another_share_than_the_run_stops_without_a_table(
    world: World, tmp_path: Path, monkeypatch: Any, capsys: Any
) -> None:
    monkeypatch.setattr(tc.check_same, "__defaults__", ("55.85",))
    root = tmp_path / "data"
    assert run(world, root) == 2
    out, err = capsys.readouterr()
    assert "NOT_THE_SAME_MEASUREMENT" in err and "not 55.85%" in err
    assert "|" not in out + err and "T3" not in out + err
    assert left(root) == ["trade-check.lock"]


def test_the_limits_are_the_texts() -> None:
    assert tc.STOPPED_AT == "55.85"
    assert tc.BYTES == {stage0.BOOK: 796_135_847, stage0.TRADES: 24_112_509}
    assert (tc.COIN, tc.DAY.isoformat()) == ("BTCUSDT", "2026-10-01")
    assert len(tc.SHIFTS) == 15 and sum(tc.SHIFTS) == 0


@pytest.mark.parametrize("option", ["--day", "--coin", "--accept-day", "--out"])
def test_there_is_no_other_day_or_coin(
    world: World, tmp_path: Path, option: str
) -> None:
    with pytest.raises(SystemExit):
        run(world, tmp_path / "data", option, "ETHUSDT-2026-10-01")


def test_a_file_that_is_not_the_approved_one_is_not_downloaded(
    world: World, tmp_path: Path, monkeypatch: Any, capsys: Any
) -> None:
    monkeypatch.setitem(tc.BYTES, stage0.TRADES, 5)
    assert run(world, tmp_path / "data") == 2 and world.gets == 0
    assert "NOT_THE_APPROVED_FILE" in capsys.readouterr().err


@pytest.mark.parametrize("md5", [None, "0" * 32])
def test_a_checksum_is_needed_and_must_fit(
    world: World, tmp_path: Path, md5: str | None, capsys: Any
) -> None:
    world.md5 = md5
    root = tmp_path / "data"
    assert run(world, root) == 2 and left(root) == ["trade-check.lock"]
    assert "CHECKSUM_FAILED" in capsys.readouterr().err


@pytest.mark.skipif(sys.platform != "linux", reason="reads /proc")
@pytest.mark.parametrize("problem", [KeyboardInterrupt, ReadOnlyError("SYNTHETIC")])
def test_a_stop_in_the_middle_closes_and_deletes_the_files(
    world: World, tmp_path: Path, monkeypatch: Any, problem: Any
) -> None:
    def stop() -> None:
        raise problem

    still_open: list[str] = []
    delete = tc.shutil.rmtree

    def rmtree(path: Path, **kwargs: Any) -> None:  # what Windows would refuse
        links = [f"/proc/self/fd/{n}" for n in os.listdir("/proc/self/fd")]
        names = [os.readlink(link) for link in links if os.path.lexists(link)]
        still_open.extend(name for name in names if str(path) in name)
        delete(path, **kwargs)

    monkeypatch.setattr(tc.shutil, "rmtree", rmtree)
    monkeypatch.setattr(tc, "watch", lambda source, say: stop)
    root = tmp_path / "data"
    assert run(world, root) == (3 if problem is KeyboardInterrupt else 2)
    assert left(root) == ["trade-check.lock"] and still_open == []


def test_the_self_check(world: World, tmp_path: Path, capsys: Any) -> None:
    root = tmp_path / "data"
    assert run(world, root, "--self-check") == 0
    shown = capsys.readouterr().out
    assert "self-check passed" in shown and world.asked == [] and not root.exists()
    assert shown.count("SYNTHETIC, ") == len(tc.SELF_CHECKS)


def test_the_texts_and_the_code_of_the_run_are_pinned(tmp_path: Path) -> None:
    l1.check_texts(REPO, {**tc.TEXTS, **tc.SAME_CODE})
    for path in (*tc.TEXTS, *tc.SAME_CODE):
        copy = tmp_path / path
        copy.parent.mkdir(parents=True, exist_ok=True)
        copy.write_bytes((REPO / path).read_bytes().replace(b"\n", b"\r\n"))
    l1.check_texts(tmp_path, {**tc.TEXTS, **tc.SAME_CODE})  # as Windows may write them
    copy.write_bytes(copy.read_bytes() + b"#")
    with pytest.raises(ReadOnlyError, match=r"PROTOCOL_CHANGED: l2_day\.py"):
        l1.check_texts(tmp_path, tc.SAME_CODE)
