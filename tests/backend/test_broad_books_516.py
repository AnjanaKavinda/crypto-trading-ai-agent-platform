"""`broad-signal-study-v1`, addendum 3: the family books. ALL DATA SYNTHETIC."""

from __future__ import annotations

import random
from collections.abc import Iterable
from dataclasses import replace
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from trading_platform_api.research import broad_books as bb
from trading_platform_api.research import broad_data as bd
from trading_platform_api.research import broad_files as bf
from trading_platform_api.research import broad_library as bl
from trading_platform_api.research import broad_market as bm
from trading_platform_api.research import broad_study as bs
from trading_platform_api.research import broad_table as bt
from trading_platform_api.research import broad_trades as tr
from trading_platform_api.research.broad_approved import LIBRARY
from trading_platform_api.research.read_only_report import ReadOnlyError

D = Decimal
HOUR, DAY = bd.HOUR_MS, bd.DAY_MS
START = bf.ms("2022-03-01")


def test_the_library_gives_31_books() -> None:
    books = bb.books_of(LIBRARY)
    assert len(books) == 31
    assert {family for family, _ in books} == set("TBPRULDFMC")
    assert books["T", "4h"] == ("T2", "T3", "T5")  # T1 on 4h is comparison
    assert books["B", "4h"] == ("B1", "B2", "B3", "B4")
    # D8 is bound to BTC and D8c is a control.
    assert books["D", "15m"] == ("D2", "D4a", "D4b", "D4c", "D5", "D6", "D7")
    assert "U5c" not in books["U", "1h"] and "U4" not in str(books)
    # One member alone is no book.
    assert not {("M", "15m"), ("P", "1d"), ("T", bl.FIXED)} & set(books)


class Toss(bl.OneCoin):
    seed = 0

    def __init__(self, coin: str, timeframe: str) -> None:
        super().__init__(coin, timeframe)
        self.rng = random.Random(f"{coin}{self.seed}")

    def candle(self, c: bd.Candle) -> Iterable[bl.Say]:
        if self.rng.random() < 0.05:
            yield self.enter(self.rng.choice((1, -1)))


def toss(code: str, **more: Any) -> bl.Signal:
    formula = type(code, (Toss,), {"seed": code})
    return bl.Signal(
        code, "synthetic", more.pop("timeframes", ("1h",)), formula, **more
    )


def market(days: int = 40) -> bd.Market:
    coins = {}
    for k, coin in enumerate(("BTCUSDT", "ETHUSDT", "SOLUSDT")):
        rng, price, rows = random.Random(k), 50_000, []
        for at in range(START, START + days * DAY, bd.QUARTER):
            opened, price = price, price + rng.randrange(-120, 121)
            high, low = max(opened, price) + 20, min(opened, price) - 20
            rows.append([str(at), *map(str, (opened, high, low, price)), "9"])
        hours = []
        for i in range(0, len(rows), 4):
            four = rows[i : i + 4]
            high = max(int(row[2]) for row in four)
            low = min(int(row[3]) for row in four)
            hours.append(
                [four[0][0], four[0][1], str(high), str(low), four[-1][4], "36"]
            )
        coins[coin] = bd.coin_data(coin, rows, hours, [])
    return bd.Market(coins, True, {})


FAMILY = [
    toss("Z1", defaults={"1h": 8}),
    toss("Z2", part=2),
    toss("Z3", part=3, own_exit=bl.OwnExit(own_stop=False)),
    toss("Z4", control=True),  # these three are no members
    toss("Z5", comparison=("1h",)),
    toss("Z6", coin="BTCUSDT"),
    toss("Y1"),
]


def test_a_book_is_the_mean_of_its_members_at_their_default_holds() -> None:
    m = market()
    tools, base = tr.Tools(m), bm.Baseline(m)
    assert bb.books_of(FAMILY) == {("Z", "1h"): ("Z1", "Z2", "Z3")}
    rows, beside = bs.run(m, FAMILY)
    (book,) = [row for row in rows if row["signal"] == "BOOK Z"]
    assert (book["side"], book["hold"], book["stop"], book["hours"]) == (
        "both",
        "default holds",
        "with stop",
        "all",
    )
    assert book["remark"] == "members: Z1 Z2 Z3" and beside["books"] == 1
    holds = {"Z1": "8h", "Z2": "24h", "Z3": "24h"}
    members = [
        next(
            row
            for row in rows
            if (row["signal"], row["hold"]) == (code, hold)
            and (row["side"], row["stop"], row["hours"]) == ("both", "with stop", "all")
        )
        for code, hold in holds.items()
    ]
    for name in (
        "before_costs",
        "above_the_market",
        "after_costs_1x",
        "after_costs_1_5x",
    ):
        mean = sum(D(row[name]) for row in members) / 3
        assert D(book[name]) == pytest.approx(mean, abs=D("2e-6"))
    for name in ("signals", "trades"):
        assert book[name] == sum(row[name] for row in members)
    # Its daily series is the mean of theirs, so the score follows.
    series = []
    for signal in FAMILY[:3]:
        said = tr.listen(m, [signal], "1h")[signal.code]
        b = bt.Bench(tools, signal, "1h", said, base)
        trades = tr.cell(said, b.maker(b.default, True))[0]
        series.append(bt.series(bt.daily(trades), bt.FIRST_DAY, bt.END_DAY))
    mean_days = [sum(day) / 3 for day in zip(*series, strict=True)]
    found = bt.score(mean_days)
    assert found is not None and D(book["score_1_5x"]) == pytest.approx(
        found, abs=D("0.001")
    )
    # Split like every other row.
    coins = [v for k, v in book["by"].items() if k.startswith("coin")]
    assert sum(v["trades"] for v in coins) == book["trades"]


def test_books_need_the_whole_library_and_change_no_other_row() -> None:
    m = market(20)
    part = [replace(signal, part=1) for signal in FAMILY]
    plain, beside = bs.run(m, part)
    assert beside["books"] == 0 and not any("BOOK" in r["signal"] for r in plain)
    rows, beside = bs.run(m, FAMILY)

    def table(found: list[dict[str, Any]]) -> dict[Any, Any]:
        return {tuple(r[k] for k in bs.COLUMNS[:6]): r for r in found}

    others = table([row for row in rows if "BOOK" not in row["signal"]])
    assert others == table(plain)
    assert beside["luck"] == bs.run(m, part)[1]["luck"]
    # The choice needs its own yes.
    assert beside["book_ranking"] is None
    assert len(bs.run(m, FAMILY, with_pick=True)[1]["book_ranking"]) == 1


def test_the_books_alone_are_the_books_of_the_whole_run(tmp_path: Path) -> None:
    m = market(20)
    whole, beside = bs.run(m, FAMILY, with_pick=True)
    alone, only = bs.run(m, FAMILY, with_pick=True, books_only=True)
    assert alone == [row for row in whole if row["signal"].startswith("BOOK")]
    assert only["book_ranking"] == beside["book_ranking"] and only["pick"] is None
    assert only["books_luck"] == beside["books_luck"]
    text = bs.write(tmp_path, m, FAMILY, alone, only, "c" * 40, splits_sha256="s" * 64)
    assert "**Family books only.**" in text
    with pytest.raises(ReadOnlyError, match="NEEDS_ALL_PARTS"):
        bs.run(m, [replace(one, part=1) for one in FAMILY], books_only=True)


def test_a_book_with_a_member_without_data_is_unavailable() -> None:
    needy = replace(FAMILY[1], needs=(bd.TAKER,))
    rows, beside = bs.run(market(20), [FAMILY[0], needy, *FAMILY[2:]])
    assert not any("BOOK" in row["signal"] for row in rows)
    assert beside["unavailable"]["BOOK Z 1h"] == "its members Z2 are"


def test_a_trade_in_a_book_is_smaller() -> None:
    m = market(20)
    rules = {c: tr.Minimums(D(100), D("0.000001"), D("0.000001")) for c in m.coins}
    rows, _ = bs.run(m, FAMILY, minimums=rules)
    small = {row["signal"]: row["small_account"] for row in rows if row["trades"]}
    # 143 USDT alone, 48 USDT as one of three members: under 100.
    assert small["Z1"] == "yes" and small["BOOK Z"] == "no"


def book(change: Any = lambda k, gross: gross, **more: Any) -> bb.Book:
    rng, trades = random.Random(3), []
    first = bf.ms("2022-01-01") // DAY
    for k in range(3 * 365):
        at = (first + k) * DAY + 5 * HOUR
        gross = D(str(round(rng.gauss(0.002, 0.02), 6)))
        trades.append(
            tr.Trade(
                coin=bf.DESIGN_COINS[k % 7],
                side=1,
                now=at - bd.QUARTER,
                entry=at,
                out=at + HOUR,
                free=at + HOUR,
                why="time",
                gross=change(k, gross),
                cost_in=D(0),
                cost_out=D(0),
                funding=D(0),
                risk=D("0.02"),
                marks=(),
            )
        )
    trades = [replace(t, **more) for t in trades]
    return bb.Book("Z", "1h", ("Z1", "Z2"), trades, 14)


def test_every_condition_of_a_book() -> None:
    good = book()
    assert good.not_qualified() == []

    def lose(*years: int) -> bb.Book:
        first = {2022: 0, 2023: 365, 2024: 730}
        return book(
            lambda k, gross: (
                D("-0.0005")
                if any(first[y] <= k < first[y] + 365 for y in years)
                else gross
            )
        )

    assert not any("years" in why for why in lose(2022).not_qualified())
    assert any("years" in why for why in lose(2022, 2023).not_qualified())

    def coins(n: int) -> bb.Book:
        return book(lambda k, _: D("0.001") if k % 7 < n else D("-0.0001"))

    assert "not above zero in 4 coins" in coins(3).not_qualified()
    assert "not above zero in 4 coins" not in coins(4).not_qualified()
    assert "not above the market" in book(market=D("0.01")).not_qualified()
    assert any("cost" in why for why in book(cost_in=D("0.0021")).not_qualified())
    at_the_cap = book(cost_in=D("0.002"))
    assert not any("cost" in why for why in at_the_cap.not_qualified())
    weak = book(lambda k, gross: gross - D("0.0018"))
    assert weak.score is not None and weak.score < 1
    assert "score below 1.0" in weak.not_qualified()
    # What came before 2022 plays no part.
    early = replace(good.trades[0], entry=bf.ms("2021-05-01"), gross=D(-9))
    other = bb.Book("Z", "1h", ("Z1",), [early, *good.trades], 14)
    assert other.not_qualified() == [] and other.summary()["trades_2022_2024"] == 1095


def test_the_ranking_takes_three_and_one_a_family() -> None:
    def one(
        family: str, timeframe: str, score: str | None, *why: str
    ) -> dict[str, Any]:
        return {
            "book": f"BOOK {family}",
            "family": family,
            "timeframe": timeframe,
            "why_not": list(why),
            "_score": None if score is None else D(score),
        }

    ranking = bb.choose(
        [
            one("T", "1h", "1.4"),
            one("T", "4h", "2.5"),
            one("B", "4h", "2.6", "not above the market"),
            one("R", "1h", "1.1"),
            one("U", "1h", "1.3"),
            one("L", "1h", "1.2"),
            one("C", "1h", None, "score below 1.0"),
        ]
    )
    assert [r["family"] + r["timeframe"] for r in ranking if r["chosen"]] == [
        "T4h",
        "U1h",
        "L1h",
    ]
    why = {r["family"] + r["timeframe"]: r["why_not"] for r in ranking}
    assert why["T1h"] == ["a book of this family is chosen"]
    assert why["R1h"] == ["three are chosen already"]
    assert why["B4h"] == ["not above the market"]
    assert "_score" not in ranking[0] and len(ranking) == 7


def test_the_report_says_each_mark_once_and_shows_the_ranking(tmp_path: Path) -> None:
    m = market(20)
    rows, beside = bs.run(m, FAMILY, with_pick=True)
    marks = {
        "market_mark": "no better than being in the market",
        "fall_mark": "large fall",
        "by_hand": "not tradable by hand",
        "remark": "2024 holds entries to 2024-10-02 only",
    }
    one = (
        beside["pick"][0] | {"picked": True, "why_not": [], "final_hold": None} | marks
    )
    ranked = beside["book_ranking"][0] | {"chosen": True, "why_not": []}
    beside |= {"pick": [one], "book_ranking": [ranked]}
    text = bs.write(tmp_path, m, FAMILY, rows, beside, "c" * 40, splits_sha256="s" * 64)
    row = next(
        x for x in text.splitlines() if x.startswith(f"| {one['signal']} | 1h |")
    )
    assert [row.count(mark) for mark in marks.values()] == [1, 1, 1, 1]
    assert "| BOOK Z | 1h | Z1 Z2 Z3 |" in text and "| **yes** | - |" in text
    assert "**Family books:** 1, each with its row in the table" in text
