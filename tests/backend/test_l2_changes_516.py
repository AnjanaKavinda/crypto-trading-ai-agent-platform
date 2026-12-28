"""Changes 1 and 2 to ``l2-free-pilot-v1`` stage 1 (#516): the trade check, the size
check, the pause on the exact match, detector B under the shifts, and the flags.

Every price, size, trade and file here is SYNTHETIC. No network, no real data.
"""

from __future__ import annotations

import ast
import gzip
import json
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any

import httpx
import pytest
import test_l2_stage1_516 as t
from trading_platform_api.research import l2_book as lb
from trading_platform_api.research import l2_day as ld
from trading_platform_api.research import l2_pilot0 as stage0
from trading_platform_api.research import l2_pilot1 as l1
from trading_platform_api.research import l2_report as lr
from trading_platform_api.research import l2_size_check as sc
from trading_platform_api.research.l2_checks_synthetic import (
    CASES,
    OPENING,
    main_reader,
    sources,
    write,
)
from trading_platform_api.research.l2_trade_check_synthetic import Made, make
from trading_platform_api.research.read_only_report import ReadOnlyError

BTC, ETH = ((coin, date(2026, 10, 1)) for coin in ("BTCUSDT", "ETHUSDT"))
SOL = ("SOLUSDT", date(2022, 3, 1))
FAST = Made(moves=1, steps=(-3, -2, 2, 3))  # a correct book; the quote moves unseen


def files(made: Made, folder: Path) -> tuple[Path, Path]:
    paths = make(made, folder)
    return paths[stage0.BOOK], paths[stage0.TRADES]


def figures(made: Made, folder: Path) -> tuple[lr.TradeFigures, int | None]:
    counts = ld.process(*sources(files(made, folder)), lambda: None).counts
    gaps = {int(gap): n for gap, n in counts["update_gaps_us"].items()}
    return lr.trade_figures([counts]), lr.nearest_rank(gaps, 50)


# ---- W, M, F and N on known books ---------------------------------------------------------


@pytest.mark.parametrize(
    ("made", "label_met", "low"),
    [
        (Made(), True, ""),
        (Made(sweeps=0.3), True, ""),
        (FAST, False, "M"),
        (Made(late_ms=100), False, "M"),
        (Made(late_ms=500), False, "M"),
        (Made(late_ms=2000), False, "WM"),
        (Made(frozen=True), False, "WM"),
        (Made(swapped=True), False, "M"),
        (Made(ticks_off=1), False, "M"),
        # 10 s missing in every 20 s: F at 1,000 ms sees it.
        (Made(holes=385, updates=4235), False, "f1000"),
        # 2 s in every 4 s: only F at 100 ms does, so the label's part is met. That is
        # why it is printed, flagged for BTC and ETH, and a stop on the timed days.
        (Made(holes=77, updates=4235), True, "f100"),
        (Made(orders=0.05), False, "n"),
    ],
)
def test_known_books(tmp_path: Path, made: Made, label_met: bool, low: str) -> None:
    found, gap = figures(made, tmp_path)
    assert found.met(gap) is label_met
    assert found.window.at_least(Decimal("0.95")) is ("W" not in low)
    assert found.match.at_least(Decimal("0.90")) is ("M" not in low)
    assert found.far_1000ms.at_most(Decimal("0.05")) is ("f1000" not in low)
    assert found.far_100ms.at_most(Decimal("0.05")) is ("f100" not in low)
    assert (found.used.part >= 1000) is ("n" not in low)


def test_sweeps_leave_only_the_old_share_low(tmp_path: Path) -> None:
    found, _ = figures(Made(sweeps=0.3), tmp_path)
    assert not found.all_rows.at_least(Decimal("0.5"))
    assert str(found.window) == str(found.match) == "100.00%"


# ---- every limit ----------------------------------------------------------------------------


GOOD = {"used_orders": 50_000, "orders": 500_000, "rows": 1_000_000}
GOOD |= {"matched": 45_000, "matched_before": 1, "far_100ms": 50_000}
GOOD |= {"far_1000ms": 50_000, "window_rows": 100_000, "window_good": 95_000}


def day_of(**change: int) -> dict[str, Any]:
    """A timed day just inside every limit of check 3, then changed."""
    given = GOOD | {"seconds": 86_400, "seconds_good": 82_080} | change
    return t.quality(**given)


@pytest.fixture
def run(tmp_path: Path) -> l1.Run:
    return l1.Run(tmp_path, t.COMMIT, stage0.Vendor(), print)


@pytest.mark.parametrize(
    ("change", "words"),
    [
        ({"seconds_good": 82_079}, "good seconds 95.00%, under 95%"),
        ({"window_good": 94_999}, "W 95.00%, under 95%"),
        ({"far_100ms": 50_001}, "F at 100 ms 5.00%, above 5%"),
        ({"used_orders": 49_999, "orders": 1}, "used orders 49,999"),
        ({"orders": 500_001}, "used orders 50,000 (10.00% of all orders)"),
        ({"rows": 0}, "F at 100 ms not available"),
        # With the exact match low as well it is a full stop, not a pause.
        ({"window_good": 94_999, "matched": 0}, "M 0.00%, under 90%"),
    ],
)
def test_check_3_stops_a_hair_outside_each_limit(
    run: l1.Run, change: dict[str, int], words: str
) -> None:
    assert l1.check_quality(run, ETH, day_of()) is False
    with pytest.raises(lb.StageStop, match="STOP 3 the best days") as stop:
        l1.check_quality(run, ETH, day_of(**change))
    assert words in str(stop.value) and "ETHUSDT-2026-10-01" in str(stop.value)
    l1.check_quality(run, SOL, day_of(**change))  # on another day none of this stops


def test_only_the_exact_match_low_is_no_stop_and_no_pass(run: l1.Run) -> None:
    assert l1.check_quality(run, ETH, day_of(matched=44_999)) is True
    assert l1.check_quality(run, SOL, day_of(matched=0)) is False
    # --accept-day is for checks 4 and 5 and does not help here.
    run.accepted = frozenset({"ETHUSDT-2026-10-01"})
    assert l1.check_quality(run, ETH, day_of(matched=44_999)) is True
    with pytest.raises(lb.StageStop, match="STOP 3"):
        l1.check_quality(run, ETH, day_of(window_good=0))


def test_the_known_day_must_give_the_diagnostics_figures(run: l1.Run) -> None:
    known = day_of(
        trades=3_246_752,
        trades_good=1_813_311,
        orders=661_923,
        used_orders=424_118,
        matched=419_071,
        window_rows=1_000_000,
        window_good=991_500,
    )
    assert l1.check_quality(run, BTC, known) is False
    for name, value in (
        ("trades_good", 1_813_800),
        ("used_orders", 424_117),
        ("matched", 419_200),
        ("window_good", 991_400),
    ):
        part = "integrity" if name == "trades_good" else "trade_check"
        other = known | {part: known[part] | {name: value}}
        with pytest.raises(lb.StageStop, match="STOP 3 the diagnostic's figures"):
            l1.check_quality(run, BTC, other)


@pytest.mark.parametrize(
    ("change", "gap", "met", "words"),
    [
        ({}, 50_000, True, []),
        ({"window_good": 94_999}, 50_000, False, []),
        ({"far_1000ms": 50_001}, 50_000, False, []),
        ({"matched": 44_999}, 50_000, False, []),
        ({"matched": 44_999}, 50_001, True, [lr.SLOW]),
        ({"window_good": 94_999}, 50_001, False, [lr.SLOW, lr.SLOW_WINDOW]),
        ({"used_orders": 1000, "matched": 900}, 50_000, True, []),
        ({"used_orders": 999, "matched": 999}, 50_000, False, [lr.FEW_ORDERS]),
        ({"far_100ms": 1_000_000}, 50_000, True, []),
        ({"window_rows": 0, "window_good": 0}, 50_000, False, []),
        ({"rows": 0}, 50_000, False, []),
    ],
)
def test_each_limit_of_the_labels_trade_part(
    change: dict[str, int], gap: int, met: bool, words: list[str]
) -> None:
    found = lr.trade_figures([day_of(**change)])
    assert (found.met(gap), found.words(gap)) == (met, words)


def test_a_coin_years_share_adds_counts_and_not_shares() -> None:
    small = day_of(used_orders=100, matched=0)
    found = lr.trade_figures([day_of(matched=50_000), small])
    assert (found.match.part, found.match.whole) == (50_000, 50_100)


# ---- the report -------------------------------------------------------------------------


def a_day(folder: Path, gap: str = "26000", **change: int) -> dict[str, Any]:
    """A whole counts file, with its trade figures and gap set by hand."""
    paths = t.write_files(folder, *t.refilled())
    counts = t.process(paths).counts
    counts["integrity"] |= {"seconds_good": 86_400}
    counts["trade_check"] |= GOOD | change
    counts["update_gaps_us"] = {gap: 1}
    return counts


def test_the_figures_and_words_stand_beside_the_label(tmp_path: Path) -> None:
    fine = lr.coin_year([a_day(tmp_path)])
    b = fine["detectors"]["B"]
    assert b["label"] == "RELIABLE" and b["words"] == ["few events"]
    assert fine["detectors"]["A"]["words"][:2] == ["no events", "timing untested"]
    assert lr.beside(fine) == (
        "95.00% / 90.00% / 5.00% / 5.00% / 50,000 (10.00%) / 26.000"
    )
    slow = lr.coin_year([a_day(tmp_path, "50001", matched=0, window_good=94_999)])
    assert slow["detectors"]["B"]["label"] == "NOT_DETECTABLE"
    assert slow["detectors"]["B"]["words"][-2:] == [lr.SLOW, lr.SLOW_WINDOW]
    few = lr.coin_year([a_day(tmp_path, used_orders=999, matched=999)])
    assert few["detectors"]["B"]["label"] == "NOT_DETECTABLE"
    assert lr.FEW_ORDERS in few["detectors"]["B"]["words"]


def test_flags_are_for_two_coins_and_two_years_only(tmp_path: Path) -> None:
    far = a_day(tmp_path, "50001", far_100ms=50_001)
    fine = a_day(tmp_path, "50000", far_100ms=50_000)
    given = [
        ("BTCUSDT", date(2025, 3, 1), far),
        ("BTCUSDT", date(2026, 3, 1), fine),
        ("BTCUSDT", date(2024, 3, 1), far),
        ("ETHUSDT", date(2026, 3, 1), a_day(tmp_path, rows=0)),
        ("SOLUSDT", date(2025, 3, 1), far),
    ]
    years = {c: {str(d.year): lr.coin_year([n])} for c, d, n in given[:1]}
    years["BTCUSDT"]["2026"] = lr.coin_year([fine])
    years["BTCUSDT"]["2024"] = years["SOLUSDT"] = lr.coin_year([far])
    found = lr.flags([(c, d, {}, n) for c, d, n in given], years)
    assert [(f["coin"], f["day"]) for f in found["days"]] == [
        ("BTCUSDT", "2025-03-01"),
        ("ETHUSDT", "2026-03-01"),  # nothing to count: not verified either
    ]
    assert [(f["coin"], f["year"]) for f in found["coin_years"]] == [("BTCUSDT", 2025)]
    assert "exact alignment unverified" in "\n".join(lr.flag_lines(found))


# ---- detector B under the shifts, event by event -----------------------------------------


def test_shifted_events_are_matched_one_by_one(tmp_path: Path) -> None:
    held = ld.Day.__new__(ld.Day)

    def kept(times: list[int], side: int = 0, key: int = 5) -> ld.Kept:
        found, marks = ld.Kept(), ((0, 0), (0, 0))
        for time in times:
            found.add(side, ld.Event("B", key, 0, time, *marks))
        return found

    def pairs(main: list[int], shifted: ld.Kept) -> int:
        held.kept = {("B", "main"): kept(main), ("B", "plus_100ms"): shifted}
        found: int = held.matches("B", "plus_100ms", ld.PARTNER)["pairs"]
        return found

    second = ld.SECOND
    assert pairs([0], kept([second])) == 1
    assert pairs([0], kept([second + 1])) == 0
    assert pairs([0], kept([0], side=1)) == pairs([0], kept([0], key=6)) == 0
    assert pairs([0, 10], kept([5])) == 1  # one to one
    # The same number of events, and not one of them the same: the 20% rule on counts
    # would call this fine.
    assert pairs([0, 10 * second], kept([5 * second, 15 * second])) == 0
    # A tie goes to the earlier one, which leaves the later one for the next event.
    assert pairs([second, 2 * second + 5], kept([5, 2 * second - 5])) == 2

    found = t.process(t.write_files(tmp_path, *t.refilled())).counts
    assert found["shifted_pairs"] == {"plus_100ms": 1, "minus_100ms": 1}
    year = lr.coin_year([found])["detector_b_shifted"]["plus_100ms"]
    assert set(year.values()) == {"100.00%"}
    quiet = t.process(t.write_files(tmp_path, t.wall(), [])).counts
    year = lr.coin_year([quiet])["detector_b_shifted"]["plus_100ms"]
    assert set(year.values()) == {"not available"}


# ---- stop check 10 ------------------------------------------------------------------------


def test_the_simple_reader_shares_no_code_with_the_main_one() -> None:
    tree = ast.parse(Path(sc.__file__).read_text("utf-8"))
    names = [
        node.module if isinstance(node, ast.ImportFrom) else node.names[0].name
        for node in ast.walk(tree)
        if isinstance(node, (ast.Import, ast.ImportFrom))
    ]
    assert not [name for name in names if name and "trading_platform" in name]


def rough(seed: int, folder: Path) -> tuple[Path, Path]:
    import test_l2_stage1_speed_516 as speed

    steps, trades, snapshots = speed.rough_day(seed, 1500)
    paths = t.write_files(folder, steps, trades, tuple(snapshots))
    return paths[stage0.BOOK], paths[stage0.TRADES]


def test_both_readers_agree_on_rough_days(tmp_path: Path) -> None:
    compared = later = 0
    for seed in range(8):
        paths = rough(seed, tmp_path)
        log = main_reader(paths)
        assert sc.compare(*paths, log.stretches) == "pass"
        compared += sum(len(updates) for _, updates, _ in log.stretches)
        later += len(log.stretches) - 1
    assert compared > 3000 and later > 10


def changed(path: Path, row: int, cell: int, text: str) -> None:
    lines = gzip.decompress(path.read_bytes()).decode().split("\n")
    cells = lines[row - 1].split(",")
    cells[cell] = text
    lines[row - 1] = ",".join(cells)
    path.write_bytes(gzip.compress("\n".join(lines).encode(), 1))


def test_both_readers_agree_on_late_rows_and_ties(
    tmp_path: Path, monkeypatch: Any
) -> None:
    # So few rows would break the 1% limit for late ones (stop check 9).
    monkeypatch.setattr(lb.Source, "finish", lambda self: None)
    book = [
        *OPENING,
        (100, 101, False, "ask", "101", "7"),
        (90, 102, False, "ask", "102", "8"),  # late: it counts at 100 ms
        (100, 103, False, "bid", "100", "6"),
        (200, 201, False, "ask", "101", "9"),
        # A snapshot at the exchange time of the update before it: one update.
        (200, 205, True, "ask", "105", "2"),
        (195, 205, True, "bid", "104", "3"),
        (300, 301, False, "ask", "105", "4"),
    ]
    trades = [
        (100, "buy", "101", "1"),
        (200, "sell", "100", "2"),  # tied with the snapshot: before it
        (150, "sell", "100", "3"),  # late, so at 200 ms as well
        (201, "buy", "105", "4"),
    ]
    paths = write(tmp_path, "late", book, trades)
    log = main_reader(paths)
    assert [len(updates) for _, updates, _ in log.stretches] == [2, 2]
    assert [sum(traded.values()) for *_, traded in log.stretches] == [
        6 * lb.UNIT,
        4 * lb.UNIT,
    ]
    assert sc.compare(*paths, log.stretches) == "pass"


def test_exactly_100_ms_and_1_second_are_not_far(tmp_path: Path) -> None:
    book = [*OPENING, (5000, 5001, False, "bid", "98", "6")]
    trades = [(100, "buy", "101", "1"), (1000, "buy", "101", "1")]
    more = [(ms + 1, *rest) for ms, *rest in trades]
    for given, wanted in ((trades, (1, 0)), (trades + more, (3, 1))):
        paths = write(tmp_path, "far", book, sorted(given))
        found = ld.process(*sources(paths), lambda: None).counts["trade_check"]
        assert (found["far_100ms"], found["far_1000ms"]) == wanted


@pytest.mark.parametrize(
    ("kind", "cell", "change", "field"),
    [
        (0, 7, lambda old: str(Decimal(old) * 10), "amount"),
        (0, 7, lambda old: "0", "price"),
        (0, 6, lambda old: "10000.5", "price"),
        (1, 7, lambda old: str(Decimal(old) * 10), "amount"),
        (1, 5, lambda old: "sell" if old == "buy" else "buy", "side"),
        (1, 6, lambda old: str(Decimal(old) + 7000), "price"),
    ],
)
def test_one_wrong_cell_is_found(
    tmp_path: Path, kind: int, cell: int, change: Any, field: str
) -> None:
    if kind == 0:
        paths, row = files(Made(updates=300), tmp_path), 2  # the first best ask
    else:  # one trade only: quantities are compared as sums by price and side
        row = 2
        paths = write(
            tmp_path,
            "one",
            [*OPENING, (90, 91, False, "bid", "98", "6")],
            [(5, "buy", "101", "3")],
        )
    log = main_reader(paths)
    text = gzip.decompress(paths[kind].read_bytes()).decode().split("\n")[row - 1]
    changed(paths[kind], row, cell, change(text.split(",")[cell]))
    answer = sc.compare(*paths, log.stretches)
    assert answer.startswith(("book", "trade")[kind]) and answer.endswith(field)
    assert "10000" not in answer and "." not in answer  # no price, no value


def test_only_the_first_minute_after_a_snapshot_is_compared(tmp_path: Path) -> None:
    paths = files(Made(updates=3000), tmp_path)  # 78 seconds
    log = main_reader(paths)
    lines = gzip.decompress(paths[0].read_bytes()).decode().split("\n")
    end = log.stretches[0][0]
    late = next(n for n, x in enumerate(lines[1:], 2) if int(x.split(",")[2]) > end)
    changed(paths[0], late + 3, 7, "777")
    assert sc.compare(*paths, log.stretches) == "pass"  # its honest limit


# ---- the pause ----------------------------------------------------------------------------


class World(t.World):
    """A SYNTHETIC vendor: one day a coin, BTC and ETH from made-up markets."""

    def __init__(self, folder: Path, eth: Made) -> None:
        super().__init__(folder / "small")
        for coin, made in (("BTCUSDT", Made()), ("ETHUSDT", eth)):
            for kind, path in zip(stage0.KINDS, files(made, folder), strict=True):
                text = gzip.decompress(path.read_bytes())
                text = text.replace(b"BTCUSDT", coin.encode())
                self.bodies[(kind, coin)] = gzip.compress(text, 1, mtime=0)

    def __call__(self, request: httpx.Request) -> httpx.Response:
        if "/2026/11/01/" in str(request.url):
            return httpx.Response(404)
        return super().__call__(request)


@pytest.fixture
def limits(monkeypatch: Any) -> None:
    """The real limits, for days of 104 seconds with about 3,000 used orders."""
    monkeypatch.setattr(l1, "check_space", lambda root, floor: None)
    monkeypatch.setattr(l1, "check_code", lambda checkout, commit: commit)
    monkeypatch.setattr(l1, "check_texts", lambda repo: None)
    monkeypatch.setattr(l1, "low_priority", lambda: "unchanged")
    monkeypatch.setattr(l1, "CLOSED_PLANS", ())  # its report is what is tested here
    monkeypatch.setattr(l1, "KNOWN", {})
    monkeypatch.setattr(l1, "BEST_USED", 1000)
    monkeypatch.setattr(l1, "ANY_DAY", Decimal(0))
    monkeypatch.setattr(l1, "MAX_DAYS", Decimal(10**9))
    monkeypatch.setattr(ld, "SECONDS", 104)


def start(world: World, tmp_path: Path, **change: Any) -> int:
    vendor = t.a_run(world, tmp_path / "data")[0].vendor
    return l1.run_command(t.command(tmp_path, **change), vendor)


GO_ON = {
    "continue_alignment": ["ETHUSDT-2026-10-01"],
    "alignment_choice": t.CHOICE.run_approval,
}


def nothing_left(root: Path) -> None:
    assert not (root / "tmp" / "stage1").exists() and not list(root.rglob("*.gz"))


def no_count(text: str) -> None:
    for word in ("event", "detector", "reliable", "fragile", "refill", "wall", "mids"):
        assert word not in text.lower()


def test_a_fast_market_pauses_and_goes_on_only_by_choice(
    limits: None, tmp_path: Path, capsys: Any
) -> None:
    world, data = World(tmp_path, FAST), tmp_path / "data"
    assert start(world, tmp_path) == 4
    out, err = capsys.readouterr()
    assert "PAUSED on ETHUSDT-2026-10-01: price alignment unresolved" in out
    assert out.count(" ms  ") == len(l1.SHIFTS) and "highest at 0 ms" in out
    assert "the other side's best price: 0.00%" in out and "size check: pass" in out
    assert "the owner may let it go on" in out and str(tmp_path) not in out + err
    no_count(out)
    nothing_left(data)
    folder = data / "stage1" / t.COMMIT
    assert not (folder / "counts" / "ETHUSDT-2026-10-01.json").exists()
    no_count((folder / "alignment" / "ETHUSDT-2026-10-01.json").read_text())

    # The same command again downloads nothing and says the same.
    gets = len(world.gets)
    assert start(world, tmp_path) == 4 and len(world.gets) == gets
    assert "price alignment unresolved" in capsys.readouterr().out
    # --accept-day does not cover it, and the choice needs its address.
    assert start(world, tmp_path, accept_day=["ETHUSDT-2026-10-01"]) == 4
    assert start(world, tmp_path, **GO_ON | {"alignment_choice": None}) == 2
    assert start(world, tmp_path, continue_alignment=["BTCUSDT-2026-10-01"]) == 2
    assert len(world.gets) == gets
    capsys.readouterr()

    assert start(world, tmp_path, **GO_ON) == 0
    out = capsys.readouterr().out
    assert "Price alignment unresolved on ETHUSDT-2026-10-01 (M under 90%)" in out
    eth = json.loads((tmp_path / "out" / f"{l1.REPORT}.json").read_text())["coins"]
    assert Decimal(eth["ETHUSDT"]["2026"]["trade_check"]["M"][:-1]) < 90  # it stays
    assert eth["ETHUSDT"]["2026"]["detectors"]["B"]["label"] == "NOT_DETECTABLE"
    nothing_left(data)
    assert start(world, tmp_path) == 0  # done: the choice is kept with the day


@pytest.mark.parametrize(
    ("eth", "why"),
    [
        (Made(late_ms=100), "the match is highest at 100 ms, beyond 20 ms"),
        (Made(late_ms=500), "the match is highest at 500 ms, beyond 20 ms"),
        (Made(moves=2), "the other side's share is"),
    ],
)
def test_the_choice_is_refused_when_a_condition_fails(
    limits: None, tmp_path: Path, capsys: Any, eth: Made, why: str
) -> None:
    world = World(tmp_path, eth)
    assert start(world, tmp_path) == 4
    out = capsys.readouterr().out
    assert "going on is refused: " in out and why in out
    gets = len(world.gets)
    assert start(world, tmp_path, **GO_ON) == 2 and len(world.gets) == gets
    err = capsys.readouterr().err
    assert "FULL_STOP" in err and why in err


@pytest.mark.parametrize(
    ("peak", "other", "refused"),
    [
        (20, [499, 10_000], 0),
        (-20, [0, 10_000], 0),
        (50, [0, 10_000], 1),
        (0, [500, 10_000], 1),
        (-50, [500, 10_000], 2),
        (0, [0, 0], 1),
    ],
)
def test_the_two_conditions_to_go_on(peak: int, other: list[int], refused: int) -> None:
    match = {str(shift): [50, 100] for shift in l1.SHIFTS} | {str(peak): [51, 100]}
    record = {"match_at_ms": match, "other_side": other}
    assert l1.peak_of(record) == peak and len(l1.refusals(record)) == refused


def test_the_choice_holds_for_the_same_files_and_commit_only(
    limits: None, tmp_path: Path, capsys: Any, monkeypatch: Any
) -> None:
    world = World(tmp_path, FAST)
    assert start(world, tmp_path, **GO_ON) == 2  # nothing has paused yet
    assert "NOTHING_TO_CONTINUE" in capsys.readouterr().err and world.gets == []
    assert start(world, tmp_path) == 4
    # The vendor now has another file: it is looked at again, from the beginning.
    world.bodies |= {
        key: body
        for key, body in World(tmp_path, Made(moves=1, steps=(-2, 2))).bodies.items()
        if key[1] == "ETHUSDT"
    }
    assert start(world, tmp_path, **GO_ON) == 4
    # Another commit has no pause of its own.
    assert start(world, tmp_path, **GO_ON, commit="c" * 40) == 2


@pytest.mark.parametrize(
    ("eth", "words"),
    [
        (Made(frozen=True), "W 5"),
        (Made(holes=385, updates=4235), "F at 100 ms 4"),
        (Made(holes=77, updates=4235), "F at 100 ms 4"),
        (Made(orders=0.05), "used orders 2"),
    ],
)
def test_every_other_failure_is_a_full_stop(
    limits: None, tmp_path: Path, capsys: Any, eth: Made, words: str
) -> None:
    world, data = World(tmp_path, eth), tmp_path / "data"
    assert start(world, tmp_path) == 2
    out, err = capsys.readouterr()
    assert "STOP 3 the best days must be good on ETHUSDT-2026-10-01" in err
    assert words in err and "PAUSED" not in out
    no_count(out + err)
    nothing_left(data)
    assert not (data / "stage1" / t.COMMIT / "alignment").exists()


def test_a_wrong_size_in_the_main_reader_stops_the_first_day(
    limits: None, tmp_path: Path, capsys: Any, monkeypatch: Any
) -> None:
    original = lb.Scaled.__missing__

    def ten_times(self: lb.Scaled, text: bytes) -> int:
        # The made books show sizes of 5 and 6; prices are far larger.
        value = original(self, text)
        return value * 10 if text.strip() == b"5" else value

    monkeypatch.setattr(lb.Scaled, "__missing__", ten_times)
    world, data = World(tmp_path, Made()), tmp_path / "data"
    assert start(world, tmp_path) == 2
    out, err = capsys.readouterr()
    assert "STOP 10 sizes, read a second time on BTCUSDT-2026-10-01: book file" in err
    assert err.strip().endswith("field amount")
    no_count(out + err)
    nothing_left(data)


def test_the_self_check_cases_cover_the_text() -> None:
    assert [case[0] for case in CASES] == [
        "a size is replaced, not added",
        "a level is removed by zero",
        "a snapshot resets the book",
        "repeated rows",
        "two messages with one exchange time",
        "tied trades",
    ]


def test_a_run_that_is_not_the_known_one_is_refused(run: l1.Run) -> None:
    with pytest.raises(ReadOnlyError, match="wanted all rows 55.85%, W 99.15%"):
        l1.check_quality(run, BTC, day_of())
