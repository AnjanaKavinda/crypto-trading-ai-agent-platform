"""The match by shift and the figures W, M, F and N of ``l2-free-pilot-v1`` (#516),
counted by hand from the files' text.

Every price, size, trade and file here is SYNTHETIC. No network, no real data.
"""

from __future__ import annotations

import gzip
import random
from collections import Counter
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from trading_platform_api.research import __main__ as research
from trading_platform_api.research import l2_day as ld
from trading_platform_api.research import l2_pilot0 as stage0
from trading_platform_api.research import l2_trade_check as tc
from trading_platform_api.research.l2_book import Source
from trading_platform_api.research.l2_trade_check_synthetic import START

COIN, DAY = "BTCUSDT", date(2026, 10, 1)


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
    book = Source(paths[stage0.BOOK], stage0.BOOK, COIN, DAY)
    trades = tc.TradeFile(paths[stage0.TRADES], stage0.TRADES, COIN, DAY)
    found, hand = tc.Measure(book, trades).run(lambda: None), by_hand(paths)
    assert [tally.match for tally in found.used] == hand["used"]
    assert [tally.match for tally in found.every] == hand["every"]
    assert [tally.ticks for tally in found.used] == hand["ticks"]
    assert found.outside == hand["outside"] > 0
    assert found.nearest == hand["nearest"]
    # The rule itself: the same raw rows and the same result as the run's own loop.
    day = ld.process(
        Source(paths[stage0.BOOK], stage0.BOOK, COIN, DAY),
        Source(paths[stage0.TRADES], stage0.TRADES, COIN, DAY),
        lambda: None,
    )
    seen = day.counts["integrity"]
    assert found.rule["all"] == (seen["trades_good"], seen["trades"])
    assert found.rule["first"][1] + found.rule["later"][1] == found.rows
    assert found.rule["used"][1] <= found.rule["first"][1]
    # The day loop's own W, M, F and N (changes 1 and 2), worked out apart from this.
    none, waits = found.used[tc.NONE], hand["nearest"]
    assert day.counts["trade_check"] == {
        "rows": found.rows,
        "orders": found.orders,
        "used_orders": none.orders,
        "matched": none.matched,
        "matched_before": none.ticks[0],
        "window_rows": found.rule["used"][1],
        "window_good": found.rule["used"][0],
        "far_100ms": sum(n for away, n in waits.items() if away > 100_000),
        "far_1000ms": sum(n for away, n in waits.items() if away > 1_000_000),
    }
    assert sum(found.per_update.values()) == len(known_intervals(paths))


def known_intervals(paths: dict[str, Path]) -> list[str]:
    updates: dict[str, str] = {}
    for row in rows_of(paths[stage0.BOOK]):
        updates.setdefault(row[2], row[4])
    return [flag for flag in list(updates.values())[1:] if flag == "false"]


def test_the_finished_diagnostic_does_not_run_again(capsys: Any) -> None:
    assert research.main(["l2-pilot-trade-check"]) == 2
    assert "RETIRED" in capsys.readouterr().err
