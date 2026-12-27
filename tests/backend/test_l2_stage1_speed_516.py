"""The fast second check of ``l2-free-pilot-v1`` stage 1 (#516) against the slow one
of commit 149283dd, and the files of whole days against that commit's.

Every price, size and trade here is SYNTHETIC. No network, no real data.
"""

from __future__ import annotations

import hashlib
import json
import random
from bisect import bisect_left
from collections import Counter
from pathlib import Path
from typing import Any

import l2_check7_149283dd as slow
import pytest
import test_l2_stage1_516 as t
from trading_platform_api.research import l2_book as lb
from trading_platform_api.research import l2_day as ld
from trading_platform_api.research import l2_detect as de
from trading_platform_api.research import l2_plain as fast


def rough_day(seed: int, updates: int) -> tuple[list[t.Step], t.Trades, set[int]]:
    """A SYNTHETIC day made to be awkward: very uneven sizes, a price that walks and
    sometimes jumps, far levels, silences, lost connections and busy best prices."""
    chance = random.Random(seed)
    middle = 10_000
    have: dict[str, set[int]] = {"ask": set(), "bid": set()}
    sign = {"ask": 1, "bid": -1}

    def size() -> float:
        return chance.choice([0.5, 1, 1, 2, 2, 3, 5, 9, 12, 25, 60, 400])

    def fresh() -> list[tuple[str, float, float]]:
        rows = []
        for side, levels in have.items():
            levels.clear()
            levels |= {middle + sign[side] * n for n in range(1, 31)}
            levels |= {middle + sign[side] * chance.randint(31, 900) for _ in range(20)}
            rows += [(side, price, size()) for price in sorted(levels)]
        return rows

    steps, trades, snapshots = [(0.0, fresh())], [], {0}
    now = 0.0
    for _ in range(1, updates):
        gap = chance.choice([1, 20, 26, 26, 26, 50, 90, 100, 150, 400])
        now += gap if chance.random() < 0.99 else chance.choice([1500, 9000, 61_000])
        for _ in range(chance.choice([0, 1, 1, 2, 3])):
            side = chance.choice(["ask", "bid"])
            behind = 0 if chance.random() < 0.9 else chance.randint(1, 6)
            price = middle + sign[side] * (1 + behind)
            taker = "buy" if side == "ask" else "sell"
            at = round(now - chance.choice([0, 0, 3, 7]) * min(gap, 10) / 10, 3)
            trades.append((max(at, 0), taker, price, chance.choice([0.1, 1, 3, 8])))
        if chance.random() < 0.004:
            snapshots.add(len(steps))
            steps.append((now, fresh()))
            continue
        rows: list[tuple[str, float, float]] = []
        move = chance.random()
        if move < 0.04:  # what the price passes is emptied
            far = chance.choice([40, 300])
            middle += chance.choice([-1, 1]) * (1 if move < 0.037 else far)
            for side, levels in have.items():
                passed = {p for p in levels if (p - middle) * sign[side] <= 0}
                levels -= passed
                rows += [(side, price, 0) for price in sorted(passed)]
                levels.add(middle + sign[side])
                rows.append((side, middle + sign[side], size()))
        if chance.random() < 0.03:  # the best levels are taken away for a moment
            side, count = chance.choice(["ask", "bid"]), chance.randint(2, 6)
            taken = sorted(have[side], key=lambda price: (price - middle) * sign[side])
            have[side] -= set(taken[:count])
            rows += [(side, price, 0) for price in taken[:count]]
            steps.append((now, rows))
            now += 5
            rows = [(side, price, size()) for price in taken[:count]]
            have[side] |= set(taken[:count])
        for _ in range(chance.randint(1, 6)):
            side = chance.choice(["ask", "bid"])
            away = chance.choice([1, 1, 2, 3, 4, 5, 6, chance.randint(7, 40)])
            if chance.random() < 0.03:
                away = chance.randint(41, 900)
            price = middle + sign[side] * away
            new = 0 if away > 1 and chance.random() < 0.2 else size()
            (have[side].add if new else have[side].discard)(price)
            rows.append((side, price, new))
        steps.append((now, rows))
    trades.sort(key=lambda trade: trade[0])
    return steps, trades, snapshots


class BothTapes(fast.Tape):
    def __init__(self) -> None:
        super().__init__()
        self.slow, self.book = slow.Tape(), lb.Book()
        self.crowded = 0  # updates with far levels that the second book leaves unsorted

    def add(self, update: lb.Update) -> None:
        super().add(update)
        self.book.apply(update)
        self.slow.add(update, self.book)
        if self.count % 7:
            return
        # The second book itself, now and then, against every level sorted anew.
        for which, (levels, side) in enumerate(
            zip(self.sides, self.book.sides, strict=True)
        ):
            keys = sorted(side.sizes)
            assert levels.sizes == side.sizes
            assert levels.best[-1] == (keys[0] if keys else fast.FAR)
            # A third price beyond the sorted ones is beyond every near level too.
            third, edge = keys[2] if len(keys) > 2 else fast.FAR, levels.edge
            assert min(levels.nth[-1], edge + 1) == min(third, edge + 1)
            assert levels.edge >= levels.high
            assert self.typical(which, self.count - 1) == side.plain_twice_typical()
            self.crowded += len(levels.prices) < len(keys)


class BothTrades(fast.Trades):
    def __init__(self) -> None:
        super().__init__()
        self.slow = slow.Trades()

    def add(self, trade: lb.Trade) -> None:
        super().add(trade)
        self.slow.add(trade)


def wrong_ones(
    chance: random.Random, event: de.Event, tape: BothTapes
) -> list[tuple[de.Event, dict[str, Any]]]:
    """The event with one thing changed at a time, or two."""
    lately = tape.times[-20:]

    def moved(time: int) -> int:
        by = [1, -1, de.GRID, -de.GRID, 26_000, -26_000, 500_000, -500_000]
        return time + chance.choice(by)

    def change(one: de.Event, what: str) -> de.Event:
        since, until = one.since, one.until
        if what == "key":
            return one._replace(key=one.key + chance.choice([-2, -1, 1, 2]) * lb.UNIT)
        if what == "start":
            return one._replace(start=moved(one.start))
        if what == "start and mark":
            time = moved(one.start)
            return one._replace(start=time, since=(time, since[1]))
        if what == "time":
            return one._replace(time=moved(one.time))
        if what == "end":
            time = chance.choice(lately)
            return one._replace(time=time, until=(time, until[1]))
        if what == "first trade":
            return one._replace(since=(since[0], since[1] + chance.choice([-1, 1, 3])))
        if what == "last trade":
            return one._replace(until=(until[0], until[1] - chance.choice([1, 2])))
        assert what == "detector"
        return one._replace(detector=chance.choice("ABC"))

    names = ["key", "start", "start and mark", "time", "end", "first trade"]
    names += ["last trade", "detector"]
    found = [(change(event, what), {}) for what in names]
    twice = change(change(event, chance.choice(names)), chance.choice(names))
    others: list[dict[str, Any]] = [
        {"multiple": 5},
        {"multiple": 20},
        {"multiple": 60},
        {"lag": 0},
        {"lag": de.GRID},
        {"grid": True},
        {"grid": False},
        {"side": True},
    ]
    return [*found, (twice, {}), *((event, other) for other in others)]


def invented(chance: random.Random, tape: BothTapes, side: int) -> list[de.Event]:
    """Walls that no detector reported: any level near the best price, from a moment
    at which it had grown or a connection had come back, to one at which it shrank."""
    levels, times = tape.sides[side], tape.times
    # Within the last minute: both checks hold no more, and no event needs more.
    first = bisect_left(times, times[-1] - de.WINDOW, max(len(times) - 60, 0))
    key = chance.choice(levels.prices[: chance.choice([6, 40])])
    line = levels.history(key, first, len(times) - 1)
    pairs = list(zip(line, line[1:], strict=False))
    grown = [after[0] for before, after in pairs if after[1] > 3 * before[1]]
    back = [n - tape.first + chance.randint(1, 3) for n in tape.resets]
    starts = grown + [at for at in back if first <= at < len(times)]
    shrunk = [after[0] for before, after in pairs if 3 * after[1] < before[1]]
    found = []
    for start in starts:
        for end in [at for at in shrunk if at > start][:3]:
            marks = (times[start], 0), (times[end], 0)
            found.append(de.Event("C", key, times[start], times[end], *marks))
    return found


def compare(monkeypatch: Any, folder: Path, seed: int, updates: int) -> Counter[str]:
    """One day, with both checks asked about each event and its wrong versions."""
    chance, seen = random.Random(seed), Counter[str]()

    def holds(
        event: de.Event,
        side: int,
        tape: BothTapes,
        trades: BothTrades,
        multiple: int = de.LARGE,
        lag: int = 0,
        grid: bool = False,
    ) -> bool:
        def ask(one: de.Event, other: dict[str, Any]) -> bool:
            which = 1 - side if other.get("side") else side
            given = (
                other.get("multiple", multiple),
                other.get("lag", lag),
                other.get("grid", grid),
            )
            tape.walls.clear()  # no answer of an earlier question
            tape.slow.walls.clear()
            new = fast.holds(one, which, tape, trades, *given)
            old = slow.holds(one, which, tape.slow, trades.slow, *given)
            assert new == old, (one, which, given)
            return new

        for one, other in wrong_ones(chance, event, tape):
            seen[f"{one.detector} changed, {ask(one, other)}"] += 1
        for one in invented(chance, tape, side):
            seen[f"C invented, {ask(one, {'multiple': 5})}"] += 1
        seen[f"{event.detector} true"] += 1
        return ask(event, {})

    monkeypatch.setattr(ld, "Tape", BothTapes)
    monkeypatch.setattr(ld, "Trades", BothTrades)
    monkeypatch.setattr(ld, "holds", holds)
    steps, trades, snapshots = rough_day(seed, updates)
    t.process(t.write_files(folder, steps, trades, tuple(snapshots)))
    return seen


def test_the_fast_check_answers_as_the_slow_one(
    tmp_path: Path, monkeypatch: Any
) -> None:
    seen = Counter[str]()
    for seed in range(12):
        seen += compare(monkeypatch, tmp_path / str(seed), seed, 1500)
    for detector in "ABC":  # none of the comparisons is empty
        assert seen[f"{detector} true"] > 50, seen
        assert seen[f"{detector} changed, False"] > 300, seen
        assert seen[f"{detector} changed, True"] > 50, seen
    assert min(seen["C invented, True"], seen["C invented, False"]) > 500, seen


# The sha256 of both result files together, made by the code of commit 149283dd.
FILES_149283DD = {
    0: "33bf876c26045757ac9f4b947d78c07272554214822852f7719e330a27ad1aa0",  # pragma: allowlist secret
    1: "d23a1b7d15abe036d8b0933cde62369d116e34cc7fd8de8290daa12c7d08661a",  # pragma: allowlist secret
    2: "5246ac683f87e06664f3d012701cecd6e3d4573f44a65fbe93a1c4dd7d689d5c",  # pragma: allowlist secret
    3: "65e4329fdc2dd9e79556d98ad99a6e2ad29ec3c09e452e29a91da0efafe5cbd1",  # pragma: allowlist secret
    4: "bbfede4b79170d0b1ad01052a5e7f042ad42dc8ffdc0ef256795c5a0a37b56df",  # pragma: allowlist secret
    5: "47a85e44f9cb286dfa4a14b703d4c00f5c5d92cee4942cce3ba20b6e6748b446",  # pragma: allowlist secret
}


@pytest.mark.parametrize("seed", FILES_149283DD)
def test_the_files_are_those_of_149283dd(tmp_path: Path, seed: int) -> None:
    assert files_sha256(tmp_path, seed) == FILES_149283DD[seed]


def files_sha256(folder: Path, seed: int) -> str:
    steps, trades, snapshots = rough_day(seed, 4000)
    found = t.process(t.write_files(folder, steps, trades, tuple(snapshots)))
    # Changes 1 and 2 added these two; everything else is as it was.
    counts = {
        name: value
        for name, value in found.counts.items()
        if name not in ("trade_check", "shifted_pairs")
    }
    text = json.dumps(counts, sort_keys=True) + "\n".join(found.mids)
    return hashlib.sha256(text.encode()).hexdigest()
