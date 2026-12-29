"""`broad-signal-study-v1`: the sealed read. ALL DATA SYNTHETIC."""

from __future__ import annotations

import hashlib
import json
import random
from collections.abc import Callable, Iterable
from dataclasses import replace
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from trading_platform_api.research import __main__ as main
from trading_platform_api.research import broad_approved as library
from trading_platform_api.research import broad_data as bd
from trading_platform_api.research import broad_files as bf
from trading_platform_api.research import broad_market as bm
from trading_platform_api.research import broad_sealed as sealed
from trading_platform_api.research import broad_table as bt
from trading_platform_api.research import broad_trades as tr
from trading_platform_api.research import broad_window as window
from trading_platform_api.research import provenance, trial_ledger
from trading_platform_api.research.candles import CSV_HEADER
from trading_platform_api.research.read_only_report import ReadOnlyError

D = Decimal
HOUR, DAY, FOUR = bd.HOUR_MS, bd.DAY_MS, 4 * bd.HOUR_MS
M6, BOOK = sealed.CANDIDATES["m6-4h-buys"], sealed.CANDIDATES["book-l-4h"]
YES = "https://github.com/AnjanaKavinda/crypto-trading-ai-agent-platform/issues/516#issuecomment-"
MINIMUMS = {coin: tr.Minimums(D(5), D("0.001"), D("0.001")) for coin in window.COINS}
Hole = Callable[[str, int], bool]


def rows_of(
    start: int, end: int, seed: int = 0, hole: Hole = lambda coin, at: False
) -> dict[str, tuple[list[list[str]], list[list[str]]]]:
    """Synthetic coins that share most of their moves, so that they break together."""
    common = random.Random(seed)
    shared = [common.gauss(0, 90) for _ in range(start, end, bd.QUARTER)]
    found = {}
    for k, coin in enumerate(window.COINS):
        rng, price, rows = random.Random(f"{seed}{k}"), 50_000, []
        for i, at in enumerate(range(start, end, bd.QUARTER)):
            opened, price = price, max(5_000, price + int(shared[i] + rng.gauss(0, 60)))
            high, low = max(opened, price) + 20, min(opened, price) - 20
            rows.append([str(at), *map(str, (opened, high, low, price)), "9"])
        hours = []
        for i in range(0, len(rows), 4):
            four = rows[i : i + 4]
            high = max(int(row[2]) for row in four)
            low = min(int(row[3]) for row in four)
            hours.append([*four[0][:2], str(high), str(low), four[-1][4], "36"])
        held = [row for row in rows if not hole(coin, int(row[0]))]
        found[coin] = (held, [row for row in hours if not hole(coin, int(row[0]))])
    return found


def market(start: str, end: str, seed: int = 0, **more: Any) -> bd.Market:
    first, last = bf.ms(start), bf.ms(end)
    funding = [(at, D("0.0001")) for at in range(first, last, 8 * HOUR)]
    coins = {
        coin: bd.coin_data(coin, *rows, funding, limits=window.WINDOW)
        for coin, rows in rows_of(first, last, seed, **more).items()
    }
    return bd.Market(coins, True, {}, limits=window.WINDOW)


@pytest.fixture(scope="module")
def early() -> bd.Market:
    return market("2024-12-01", "2025-03-20", 4)


def result(m: bd.Market, candidate: sealed.Candidate) -> dict[str, Any]:
    return sealed.result(m, candidate, MINIMUMS, resamples=200)


# ---- the two candidates --------------------------------------------------------------


def recount(m: bd.Market) -> tuple[list[tuple[int, str]], list[tuple[int, str]]]:
    """M6's buys by the words of the text, from plain lists: with company, and lost
    because a peer's history is missing."""
    highs: dict[str, dict[int, Decimal]] = {}
    closes: dict[str, dict[int, Decimal]] = {}
    for coin in m.coins:
        tape = m.tape(coin, "4h")
        held = [tape.candle(i) for i in range(len(tape)) if tape.held(i)]
        highs[coin] = {c.close_ms: c.high for c in held}
        closes[coin] = {c.close_ms: c.close for c in held}

    def broke(coin: str, at: int) -> bool | None:
        before = [t for t in highs[coin] if t < at][-48:]
        if at not in closes[coin] or len(before) < 48:
            return None
        return closes[coin][at] > max(highs[coin][t] for t in before)

    known = {(c, t): broke(c, t) for c in m.coins for t in closes[c]}
    good, lost = [], []
    for (coin, at), said in known.items():
        if not said or at < bf.ms("2025-01-01"):
            continue
        yes = blind = 0
        for other in m.coins:
            six = [known.get((other, at - k * FOUR)) for k in range(6)]
            if other != coin:
                yes += any(six)
                blind += not any(six) and None in six
        if yes >= 8:
            good.append((at, coin))
        elif yes + blind >= 8:
            lost.append((at, coin))
    return sorted(good), sorted(lost)


def said_by(m: bd.Market) -> list[tuple[int, str]]:
    said = tr.listen(m, [sealed.M6_BUYS], "4h")["M6"]
    assert all(enter.side == 1 for _, enter in said.enters)
    return sorted((now, enter.coin) for now, enter in said.enters)


def test_m6_is_a_break_with_eight_of_the_other_twelve(early: bd.Market) -> None:
    good, lost = recount(early)
    assert len(good) > 50 and lost == []
    assert said_by(early) == good and sealed.lost_to_history(early) == []
    assert M6.members == {"M6": 240} and M6.side == 1


def test_missing_peers_never_lower_the_number_and_are_counted() -> None:
    out = set(window.COINS[-5:])
    m = market(
        "2024-12-01",
        "2025-03-20",
        4,
        hole=lambda coin, at: (
            coin in out and bf.ms("2025-01-20") <= at < bf.ms("2025-02-20")
        ),
    )
    good, lost = recount(m)
    assert said_by(m) == good
    assert sorted(sealed.lost_to_history(m)) == lost and len(lost) > 5
    # With five silent only seven others are left: nobody has company in the gap.
    inside = [at for at, _ in good if bf.ms("2025-01-22") <= at < bf.ms("2025-02-20")]
    assert not inside
    assert result(m, M6)["signals_lost_to_missing_history"]["count"] == len(lost)


def test_m6_trades(early: bd.Market) -> None:
    found = result(early, M6)
    every = found["all_13_coins"]
    assert every["part_of_the_book_per_trade"] == "1/13"
    said = tr.listen(early, [sealed.M6_BUYS], "4h")["M6"]
    tools = tr.Tools(early, MINIMUMS)
    bench = bt.Bench(tools, sealed.M6_BUYS, "4h", said, bm.Baseline(early))
    trades, _, signals = tr.cell(said, bench.maker(tr.hold(240), True))
    assert every["trades"] == len(trades) and every["signals"] == len(signals)
    less = sum(t.net_stress - t.market for t in trades) / 13
    assert D(every["after_costs_1_5x_less_market"]) == pytest.approx(
        less, abs=D("1e-6")
    )
    six = [t for t in trades if t.coin in bf.CHECK_COINS]
    assert found["six_check_coins"]["trades"] == len(six) > 0
    total = sum(t.net_1x for t in six) / 7
    assert D(found["six_check_coins"]["after_costs_1x"]) == pytest.approx(
        total, abs=D("1e-6")
    )
    for part in ("by_coin", "by_year"):
        assert sum(one["trades"] for one in found[part].values()) == len(trades)
    assert found["owners_hours"]["signals"] < every["signals"]
    days = found["daily_1_5x"].values()
    assert sum(map(D, days)) == pytest.approx(
        D(every["after_costs_1_5x"]), abs=D("1e-6")
    )


def test_the_book_shows_only_itself(early: bd.Market) -> None:
    assert BOOK.members == {"L3": 48, "L4": 48}
    found = result(early, BOOK)
    trades: list[tr.Trade] = []
    for code in ("L3", "L4"):
        signal = next(one for one in library.LIBRARY if one.code == code)
        said = tr.listen(early, [signal], "4h")[code]
        bench = bt.Bench(tr.Tools(early), signal, "4h", said)
        trades += tr.cell(said, bench.maker(tr.hold(48), True))[0]
    every = found["all_13_coins"]
    assert every["trades"] == len(trades) and {t.side for t in trades} == {1, -1}
    assert D(every["after_costs_1_5x"]) == pytest.approx(
        sum(t.net_stress for t in trades) / 26, abs=D("1e-6")
    )
    assert every["part_of_the_book_per_trade"] == "1/26"
    assert "L3" not in json.dumps(found) and "L4" not in json.dumps(found)
    assert (
        "six_check_coins" not in found and "PASS_TO_FORWARD" not in found["conditions"]
    )


def test_one_month_of_warm_up_is_enough() -> None:
    """The same rows with history from July 2024, or from December on alone."""
    rows = rows_of(bf.ms("2024-07-01"), bf.ms("2025-02-25"), 7)
    made = []
    for first in (bf.ms("2024-07-01"), window.WARM_UP):
        coins = {
            coin: bd.coin_data(
                coin,
                [row for row in quarters if int(row[0]) >= first],
                [row for row in hours if int(row[0]) >= first],
                [],
                limits=window.WINDOW,
            )
            for coin, (quarters, hours) in rows.items()
        }
        made.append(bd.Market(coins, True, {}, limits=window.WINDOW))
    for candidate in (M6, BOOK):
        one, two = (result(m, candidate) for m in made)
        assert one == two and one["all_13_coins"]["trades"] > 5


def test_the_window_ends_with_whole_holds() -> None:
    m = market("2026-10-01", "2026-12-01", 3)
    for candidate, last in ((M6, "2026-11-20 20:15"), (BOOK, "2026-11-28 20:15")):
        hours = max(candidate.members.values())
        tools = tr.Tools(m)
        at = bf.ms(last[:10]) + 20 * HOUR
        enter = sealed.Enter("BTCUSDT", 1)
        column = tr.hold(hours)
        assert isinstance(
            tr.make_trade(tools, at, enter, column, stopped=False), tr.Trade
        )
        late = tr.make_trade(tools, at + FOUR, enter, column, stopped=False)
        assert late == "too late for this hold"
        found = result(m, candidate)
        assert found["signals_without_a_trade"]["too late for this hold"] > 0
        assert "no candle at the entry" not in found["signals_without_a_trade"]


def test_nothing_is_known_before_its_candle_is_complete(early: bd.Market) -> None:
    cut = bf.ms("2025-02-11")
    rows = rows_of(bf.ms("2024-12-01"), bf.ms("2025-03-20"), 4)
    coins = {
        coin: bd.coin_data(
            coin,
            [row for row in quarters if int(row[0]) < cut],
            [row for row in hours if int(row[0]) < cut],
            [],
            limits=window.WINDOW,
        )
        for coin, (quarters, hours) in rows.items()
    }
    short = said_by(bd.Market(coins, True, {}, limits=window.WINDOW))
    assert short == [one for one in said_by(early) if one[0] <= cut]


# ---- the shelves -----------------------------------------------------------------------


def trade(coin: str, day: str, net: str, market: str = "0") -> tr.Trade:
    entry = bf.ms(day) + HOUR // 4
    made = tr.Trade(
        coin=coin, side=1, now=entry - HOUR // 4, entry=entry, out=entry + HOUR,
        free=entry + HOUR, why="time", gross=D(net), cost_in=D(0), cost_out=D(0),
        funding=D(0), risk=D("0.05"), marks=(), market=D(market),
    )  # fmt: skip
    return made


def shelf(
    trades: Iterable[tr.Trade],
    candidate: sealed.Candidate = M6,
    p: tuple[str, str] = ("0.05", "0.5"),
    days: int = 10,
) -> tuple[str, dict[str, list[sealed.Condition]]]:
    signals = [(bf.ms("2025-01-01") + k * DAY, "BTCUSDT") for k in range(days)]
    return sealed.shelves(candidate, list(trades), signals, 13, D(p[0]), D(p[1]))


def test_each_shelf_needs_each_of_its_conditions() -> None:
    def with_coins(n: int, **more: str) -> list[tr.Trade]:
        return [
            trade(coin, day, "0.02" if k < n else "-0.001", **more)
            for k, coin in enumerate(window.COINS)
            for day in ("2025-05-05", "2025-08-0" + str(k % 9 + 1), "2026-03-03")
        ]

    good = with_coins(7)
    assert shelf(good)[0] == "PROMISING, NOT PROVEN"
    assert shelf(good, p=("0.10", "0.5"))[0] == "PROMISING, NOT PROVEN"
    assert shelf(good, p=("0.1001", "0.5"))[0] == "GOOD CASE"
    assert shelf(good, days=9)[0].startswith("TOO_FEW")
    assert shelf(with_coins(6))[0] == "NOT_SHOWN"
    # Not above the market: no shelf for M6. The book has no such guard.
    beaten = with_coins(7, market="0.03")
    assert shelf(beaten)[0] == "NOT_SHOWN"
    assert shelf(beaten, BOOK)[0] == "PROMISING, NOT PROVEN"
    # One of the two years below zero.
    bad_year = [t for t in with_coins(8) if t.entry < bf.ms("2026-01-01")]
    bad_year += [trade(coin, "2026-04-04", "-0.001") for coin in window.COINS]
    assert shelf(bad_year)[0] == "GOOD CASE"
    # A score under 1.0: one day carries it all.
    lucky = [
        trade(coin, "2025-05-05", "0.02" if k < 7 else "-0.01")
        for k, coin in enumerate(window.COINS)
    ]
    lucky.append(trade(window.COINS[-1], "2025-07-07", "-0.03"))
    found = shelf(lucky)
    assert found[0] == "NOT_SHOWN"
    assert [one.met for one in found[1]["GOOD CASE"]] == [True, True, False, True]


LIMITS: dict[str, Any] = {
    "p": D("0.005"),
    "net_1x": D("0.01"),
    "net_1_5x": D("0.01"),
    "trades": 50,
    "days": 20,
    "sharpe": D("0.3"),
    "fall": D("0.25"),
    "guard": D("0.01"),
    "guard_13": D("0.01"),
}


@pytest.mark.parametrize(
    ("name", "place", "below", "at", "above"),
    [
        ("p", 0, True, True, False),
        ("net_1x", 1, False, False, True),
        ("net_1_5x", 2, False, False, True),
        ("trades", 3, False, True, True),
        ("days", 4, False, True, True),
        ("sharpe", 5, False, True, True),
        ("fall", 6, True, True, False),
        ("guard", 7, False, False, True),
    ],
)
def test_each_limit_of_the_claim_at_and_beside_its_number(
    name: str, place: int, below: bool, at: bool, above: bool
) -> None:
    limit = D(0) if name in ("net_1x", "net_1_5x", "guard") else LIMITS[name]
    step = 1 if isinstance(limit, int) else D("1e-12")
    for value, met in ((limit - step, below), (limit, at), (limit + step, above)):
        found = [one.met for one in sealed.claim(**LIMITS | {name: value})]
        assert found == [True] * place + [met] + [True] * (7 - place)


def test_the_claim_looks_at_the_six_check_coins_alone() -> None:
    six, days = (
        bf.CHECK_COINS,
        [f"2025-{m:02}-{d:02}" for m in (3, 5, 9) for d in (4, 9, 14)],
    )
    good = [trade(coin, day, "0.02", "0.001") for coin in six for day in days]
    signals = [(t.now, t.coin) for t in good]

    def claimed(
        trades: list[tr.Trade], heard: list[tuple[int, str]], p: str = "0.005"
    ) -> tuple[str, list[bool]]:
        name, found = sealed.shelves(M6, trades, heard, 13, D("0.5"), D(p))
        return name, [one.met for one in found["PASS_TO_FORWARD"]]

    # 54 trades, 9 days with a signal on the six: signals of others do not count.
    others = [(bf.ms("2025-06-01") + k * DAY, "BTCUSDT") for k in range(30)]
    name, met = claimed(good, signals + others)
    assert name != "PASS_TO_FORWARD" and met == [True] * 4 + [False] + [True] * 3
    more = [(bf.ms("2025-06-01") + k * DAY, "LTCUSDT") for k in range(11)]
    assert claimed(good, signals + more) == ("PASS_TO_FORWARD", [True] * 8)
    assert claimed(good, signals + more[:-1])[1][4] is False
    # Bad design coins: the guard on 13 falls under zero, the claim's own does not.
    bad = [trade(coin, days[0], "-0.9") for coin in bf.DESIGN_COINS]
    name, found = sealed.shelves(
        M6, good + bad, signals + more, 13, D("0.5"), D("0.005")
    )
    assert name == "PASS_TO_FORWARD" and "(13 coins: -" in found[name][-1].found
    assert not found["GOOD CASE"][-1].met and not found["PROMISING, NOT PROVEN"][-1].met
    # And the other way round.
    beaten = [replace(t, market=D("0.03")) for t in good]
    rich = [trade(coin, days[0], "0.9") for coin in bf.DESIGN_COINS]
    name, found = sealed.shelves(
        M6, beaten + rich, signals + more, 13, D("0.5"), D("0.005")
    )
    assert not found["PASS_TO_FORWARD"][-1].met and found["GOOD CASE"][-1].met
    # The largest fall: 7 x 25% of one trade is 25% of the book, one seventh a trade.
    for loss, held in (("-1.7499", True), ("-1.75", True), ("-1.7501", False)):
        fallen = [*good, trade("LTCUSDT", "2025-01-02", loss)]
        assert claimed(fallen, signals)[1][6] is held


def test_sharpe_and_fall_of_the_claim_are_at_1x_costs() -> None:
    trades = [
        replace(trade("LTCUSDT", f"2025-03-{d:02}", net), cost_in=D("0.01"))
        for d, net in ((3, "0.03"), (5, "-0.02"), (9, "0.04"))
    ]
    days = [D(0)] * 699
    for d, net in ((3, "0.02"), (5, "-0.03"), (9, "0.03")):
        days[59 + d - 1] = D(net) / 7
    mean = sum(days) / 699
    spread = (sum((x - mean) ** 2 for x in days) / 698).sqrt()
    found = sealed.sharpe_1x(trades, 7)
    assert found == pytest.approx(mean / spread * D(365).sqrt(), abs=D("1e-15"))
    signals = [(t.now, t.coin) for t in trades]
    part = sealed.shelves(M6, trades, signals * 1, 13, D(1), D(1))[1]["PASS_TO_FORWARD"]
    assert part[6].found == str(bt._show(D("0.03") / 7))
    assert part[5].found == str(bt._show(found, 3))


def test_p_is_that_of_statistics_rules_v3() -> None:
    rng = random.Random(1)
    noise = [D(str(round(rng.gauss(0, 1), 6))) for _ in range(699)]
    mean = sum(noise) / 699
    flat = [value - mean for value in noise]
    up = [value + D("0.1") for value in flat]
    p = sealed.p_values([flat, up, [D(0)] * 699], 2_000)
    assert abs(p[0] - D("0.5")) < D("0.05")
    assert p[1] < D("0.02") and p[2] == 1
    assert p == sealed.p_values([flat, up, [D(0)] * 699], 2_000)
    # By hand: all resampled days are drawn again from the same rules.
    n, B = 699, 2_000
    whole = [int(value * 10**12) for value in up]
    total, over = sum(whole), 0
    for begin, finish in bt.block_draws(n, B, random.Random(sealed.SEED)):
        places = [
            i % n
            for a, b in zip(
                begin(range(2 * n + 1))[1:], finish(range(2 * n + 1))[1:], strict=True
            )
            for i in range(a, b)
        ]
        assert len(places) == n
        over += sum(whole[i] for i in places) - total >= total
    assert p[1] == D(1 + over) / (B + 1)


def test_the_level_is_right_without_an_edge() -> None:
    """Statistics rules v3: at 5%, 3 to 7% of 2,000 series without an edge pass."""
    rng, rows = random.Random(9), []
    for _ in range(2_000):
        value, row = 0.0, []
        for _ in range(699):
            value = 0.2 * value + rng.gauss(0, 1)  # one day leans on the day before
            row.append(D(int(value * 1e6)).scaleb(-6))
        rows.append(row)
    passed = sum(p <= D("0.05") for p in sealed.p_values(rows, 399))
    assert 60 <= passed <= 140


# ---- the guards ------------------------------------------------------------------------


def test_the_screen_still_refuses_what_it_refused() -> None:
    row = [0, 5, 6, 4, 5, 1, -1]
    tape = bd.Tape("BTCUSDT", "1h")
    with pytest.raises(ReadOnlyError, match="FROM_2025"):
        tape.add(bf.SCREEN_END, tuple(row[1:]))  # type: ignore[arg-type]
    for coin in bf.CHECK_COINS:
        with pytest.raises(ReadOnlyError, match="CHECK_COIN"):
            bd.Tape(coin, "1h")
    with pytest.raises(ReadOnlyError, match="FROM_2025"):
        bd.coin_data(
            "BTCUSDT",
            [["1704067200000", "5", "6", "4", "5", "1"]],
            [["1704067200000", "5", "6", "4", "5", "1"]],
            [(bf.SCREEN_END, D(0))],
        )
    late = bd.Tape("LTCUSDT", "1h", window.WINDOW)
    with pytest.raises(ReadOnlyError, match="AFTER_THE_WINDOW"):
        late.add(bf.UNSEEN_END, tuple(row[1:]))  # type: ignore[arg-type]
    with pytest.raises(ReadOnlyError, match="NOT_THE_WINDOW"):
        sealed.result(bd.Market({}, True, {}), M6)


def test_the_texts_are_the_approved_ones(tmp_path: Path) -> None:
    folder = Path(__file__).parents[2] / library.TEXTS_FOLDER
    library.require(folder, library.SEALED_TEXTS)
    text = (folder / "broad-signal-confirmation-study-v1.md").read_bytes()
    approval = (folder / "broad-signal-sealed-m6-approval.md").read_text("utf-8")
    assert hashlib.sha256(text).hexdigest() in approval
    with pytest.raises(ReadOnlyError, match="is not here"):
        library.require(tmp_path, library.SEALED_TEXTS)


# ---- files and command -------------------------------------------------------------------

END = "2025-01-21"  # a short window for the command tests


def write_csv(
    path: Path, meta: str, columns: Iterable[str], rows: list[list[str]]
) -> None:
    top = f"# venue=BINANCE-USDM {meta} content_sha256=synthetic\n"
    body = "".join(",".join(row) + "\n" for row in [list(columns), *rows])
    path.write_bytes((top + body).encode())


@pytest.fixture
def held(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> SimpleNamespace:
    """13 synthetic coins on disk, with rows before the warm-up and after the window."""
    end = bf.ms(END)
    limits = replace(window.WINDOW, end=end)
    monkeypatch.setattr(window, "WINDOW", limits)
    monkeypatch.setattr(window, "UNSEEN_END", end)
    monkeypatch.setattr(sealed, "RESAMPLES", 200)
    monkeypatch.setattr(sealed.result, "__defaults__", (None, 200))
    monkeypatch.setattr(sealed, "register", lambda: tmp_path / "home")
    # It would lower the priority of the whole test process, for every later test.
    monkeypatch.setattr(sealed, "low_priority", lambda: "")
    monkeypatch.setattr(provenance, "code_commit", lambda git: "a" * 40)
    # The ledger as it stood before the two reads: the shipped one holds their rows
    # (issuecomment-8139854538), and a recorded read refuses another.
    rows, _ = trial_ledger.load()
    before = rows[: [row.study_id for row in rows].index(bf.STUDY)]
    path = tmp_path / "ledger-before-the-reads.jsonl"
    path.write_text(trial_ledger.render(before), encoding="ascii")
    shipped_load = trial_ledger.load
    monkeypatch.setattr(trial_ledger, "load", lambda: shipped_load(path))
    folder = tmp_path / "data" / "um-futures"
    folder.mkdir(parents=True)
    first, last = bf.ms("2024-11-25"), bf.ms("2025-01-25")
    for coin, (quarters, hours) in rows_of(first, last, 2).items():
        for frame, step, rows in (("15m", bd.QUARTER, quarters), ("1h", HOUR, hours)):
            full = [[*row, str(int(row[0]) + step - 1)] for row in rows]
            write_csv(
                folder / f"{coin}_klines_{frame}.csv",
                f"symbol={coin} dataset=klines interval={frame}",
                CSV_HEADER,
                full,
            )
        write_csv(
            folder / f"{coin}_funding_8h.csv",
            f"symbol={coin} dataset=funding interval=8h",
            bf.FUNDING_COLUMNS,
            [[str(at), "0.00010000"] for at in range(first, last, 8 * HOUR)],
        )
    rules = {
        "read_on": "2026-12-27",
        "coins": {
            coin: {
                "minimum_order_usdt": "5",
                "quantity_step": "0.001",
                "minimum_quantity": "0.001",
            }
            for coin in window.COINS
        },
    }
    (tmp_path / "rules.json").write_text(json.dumps(rules))
    out = tmp_path / "out"

    def run(stage: str, **more: Any) -> int:
        values: dict[str, Any] = {
            "candidate": "m6-4h-buys",
            "approval": YES + "8136922521",
            "data": tmp_path / "data",
            "out": out,
            "files": out / "broad-sealed-files.json",
            "texts": Path(__file__).parents[2] / library.TEXTS_FOLDER,
            "rules": tmp_path / "rules.json",
            "rules-sha256": sha(tmp_path / "rules.json"),
        }
        if (out / "broad-sealed-files.json").is_file():
            values["files-sha256"] = sha(out / "broad-sealed-files.json")
        if (out / "m6-4h-buys-freeze.json").is_file():
            values["freeze-sha256"] = sha(out / "m6-4h-buys-freeze.json")
        values |= {name.replace("_", "-"): value for name, value in more.items()}
        arguments = ["broad-sealed", "--stage", stage]
        for name, value in values.items():
            if value is not None:
                arguments += [f"--{name}", str(value)]
        return main.main(arguments)

    return SimpleNamespace(run=run, folder=folder, out=out, home=tmp_path / "home")


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def test_the_file_check_shows_no_price_and_stops_at_the_end(
    held: SimpleNamespace, capsys: pytest.CaptureFixture[str]
) -> None:
    path = held.folder / "LTCUSDT_klines_1h.csv"
    lines = path.read_bytes().splitlines(keepends=True)
    after = next(
        i for i, x in enumerate(lines) if x.startswith(str(bf.ms(END)).encode())
    )
    # What stands after the window is never looked at, not even to see that it is bad.
    path.write_bytes(b"".join(lines[: after + 1]) + b"\xff not a row\n")
    assert held.run("files") == 0
    report = json.loads((held.out / "broad-sealed-files.json").read_bytes())
    file = report["coins"]["LTCUSDT"]["files"]["candles_1h"]
    assert (file["rows_warm_up"], file["rows_window"]) == (31 * 24, 20 * 24)
    part = [x for x in lines[2:after] if int(x.split(b",")[0]) >= window.WARM_UP]
    assert file["sha256"] == hashlib.sha256(b"".join(part)).hexdigest()
    assert file["first"] == "2024-12-01 00:00" and file["gaps"] == 0
    shown = capsys.readouterr().out + json.dumps(report)
    prices = {x.split(b",")[k].decode() for x in part for k in (1, 2, 3, 4)}
    assert not [
        price for price in prices if f" {price}" in shown or f'"{price}"' in shown
    ]

    # A gap is named; a short, late or absent file stops everything.
    path.write_bytes(b"".join(lines[:300] + lines[303:]))
    assert held.run("files") == 0
    report = json.loads((held.out / "broad-sealed-files.json").read_bytes())
    file = report["coins"]["LTCUSDT"]["files"]["candles_1h"]
    assert (file["gaps"], file["missing_candles"]) == (1, 3)
    for wrong, said in (
        (lines[:700], "TOO_SHORT"),
        (lines[:2] + lines[300:], "STARTS_LATE"),
        ([lines[0].replace(b"LTC", b"BTC"), *lines[1:]], "WRONG_HEADER"),
        ([*lines[:300], lines[298], *lines[300:]], "OUT_OF_ORDER"),
        (
            [*lines[:300], lines[300].replace(b",36,", b",-1,"), *lines[301:]],
            "BAD_ROWS",
        ),
    ):
        path.write_bytes(b"".join(wrong))
        assert held.run("files") == 2
        assert said in (held.out / "broad-sealed-files.md").read_text()
        assert held.run("freeze") == 2


def test_the_read_happens_once_after_its_yes_and_its_freeze(
    held: SimpleNamespace,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def refused(stage: str, why: str, **more: Any) -> None:
        assert held.run(stage, **more) == 2
        said = capsys.readouterr()
        assert why in said.err and "Score" not in said.out

    opened: list[str] = []
    load = window.load

    def watched(data: Path, report: Any) -> bd.Market:
        state = json.loads((held.home / "m6-4h-buys.json").read_bytes())
        opened.append(state["state"])
        assert (held.out / "m6-4h-buys-freeze.json").is_file()
        return load(data, report)

    monkeypatch.setattr(window, "load", watched)
    assert held.run("files") == 0
    for stage in ("freeze", "read"):
        refused(stage, "NEEDS_A_YES", approval=None)
        refused(stage, "NEEDS_A_YES", approval="yes")
        refused(stage, "WRONG_APPROVAL", approval=YES + "8136789222")
        # Each candidate has its own yes.
        refused(stage, "WRONG_APPROVAL", approval=YES + "8138656825")
        for address in ("8127493360", "8136922521", "8138505183", "8199999999"):
            refused(
                stage, "WRONG_APPROVAL", candidate="book-l-4h", approval=YES + address
            )
        refused(stage, "NEEDS_A_CANDIDATE", candidate=None)
        refused(stage, "WRONG_FILE_CHECK", files_sha256="0" * 64)
        refused(stage, "WRONG_RULES", rules_sha256="0" * 64)
        refused(stage, "LIBRARY_NOT_APPROVED", texts=held.out)
    refused("read", "NEEDS_THE_FREEZE")
    refused("read", "NO_FREEZE", freeze_sha256="0" * 64)
    assert held.run("freeze") == 0
    record = json.loads((held.out / "m6-4h-buys-freeze.json").read_bytes())
    assert record["holds_in_hours"] == {"M6": 240} and record["code_commit"] == "a" * 40
    assert len(record["files_sha256"]) == 39 and len(record["texts_sha256"]) == 23
    refused("read", "WRONG_FREEZE", freeze_sha256="0" * 64)
    monkeypatch.setattr(provenance, "code_commit", lambda git: "b" * 40)
    refused("read", "NOT_AS_FROZEN: code_commit")
    monkeypatch.setattr(provenance, "code_commit", lambda git: "a" * 40)
    assert opened == [] and not (held.home / "m6-4h-buys.json").exists()

    # A file that changed after its check stops the read before any figure.
    path = held.folder / "TRXUSDT_klines_15m.csv"
    kept = path.read_bytes()
    path.write_bytes(kept.replace(b",9,", b",8,"))
    refused("read", "CHANGED: TRXUSDT_klines_15m.csv")
    path.write_bytes(kept)
    refused("freeze", "OPENED_BEFORE")
    capsys.readouterr()
    # Broken off, not read: the same frozen read may go on.
    assert held.run("read") == 0
    assert opened == ["opened", "opened"]
    text = (held.out / "m6-4h-buys-result.md").read_text("utf-8")
    report = json.loads((held.out / "m6-4h-buys-result.json").read_bytes())
    assert "Shelf: " in text and str(held.out) not in text + json.dumps(report)
    for part in ("PASS_TO_FORWARD", "PROMISING, NOT PROVEN", "GOOD CASE"):
        assert f"| {part} |" in text
    assert report["result"]["all_13_coins"]["small_account"] in ("yes", "no")
    capsys.readouterr()
    # The break and the repeat stand in the report.
    broke, again = report["runs"]
    assert "CHANGED: TRXUSDT_klines_15m.csv" in broke["cause"]
    assert broke["broke_off"].endswith(" UTC") and list(again) == ["began"]
    assert f"Began {broke['began']}: broke off {broke['broke_off']} (CHANGED" in text
    assert f"Began {again['began']}: gave this report" in text
    assert "Rows from 2024-12-01 00:00 on were read to warm up only" in text
    refused("read", "READ_BEFORE")
    refused("freeze", "READ_BEFORE")
    refused("freeze", "READ_BEFORE", out=held.out.parent / "other")
    assert opened == ["opened", "opened"]


def test_no_figure_leaves_before_the_register_says_read(
    held: SimpleNamespace,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    book = {"candidate": "book-l-4h", "approval": YES + "8138656825"}
    register = held.home / "book-l-4h.json"

    def state() -> dict[str, Any]:
        found: dict[str, Any] = json.loads(register.read_bytes())
        return found

    def written() -> list[str]:
        return sorted(path.name for path in held.out.glob("book-l-4h-result*"))

    assert held.run("files") == 0 and held.run("freeze", **book) == 0
    book["freeze_sha256"] = sha(held.out / "book-l-4h-freeze.json")
    capsys.readouterr()

    # 1. The power goes while the figures are worked out: nothing is caught or kept.
    mark = sealed._mark
    with monkeypatch.context() as patch:
        patch.setattr(sealed, "result", lambda *a: 1 / 0)
        patch.setattr(
            sealed,
            "_mark",
            lambda c, e: None if "broke_off" in e["runs"][-1] else mark(c, e),
        )
        with pytest.raises(ZeroDivisionError):
            held.run("read", **book)
    assert state()["state"] == "opened" and list(state()["runs"][0]) == ["began"]

    # 2. Stopped by hand.
    def stopped(*_: Any) -> Any:
        raise KeyboardInterrupt

    with monkeypatch.context() as patch:
        patch.setattr(sealed, "result", stopped)
        with pytest.raises(KeyboardInterrupt):
            held.run("read", **book)
    assert state()["runs"][1]["cause"] == "KeyboardInterrupt"
    # 3. The mark itself cannot be written: no figure either.
    with monkeypatch.context() as patch:

        def full(c: Any, e: Any) -> None:
            if e["state"] == "read":
                raise OSError
            mark(c, e)

        patch.setattr(sealed, "_mark", full)
        assert held.run("read", **book) == 2
    said = capsys.readouterr()
    assert written() == [] and "Score" not in said.out + said.err
    assert state()["state"] == "opened"

    # 4. The gap: a break right after the mark, before the first file.
    kept: list[Any] = []

    def broken(out: Path, name: str, report: Any, markdown: Any) -> tuple[str, str]:
        assert state()["state"] == "read" and written() == []
        assert "Score" not in capsys.readouterr().out
        kept.append(report)
        raise OSError

    with monkeypatch.context() as patch:
        patch.setattr(sealed, "write_pair", broken)
        assert held.run("read", **book) == 2
    raw = (json.dumps(kept[0], indent=1, sort_keys=True) + "\n").encode()
    assert state()["result_sha256"] == hashlib.sha256(raw).hexdigest()
    causes = [run.get("cause", "") for run in kept[0]["runs"]]
    assert len(causes) == 4 and "stopped from outside" in causes[0] and causes[3] == ""
    capsys.readouterr()
    for stage in ("read", "freeze"):
        assert held.run(stage, **book) == 2
        said = capsys.readouterr()
        assert "READ_BEFORE" in said.err and "Score" not in said.out
    assert written() == []
    assert "L3" not in json.dumps(kept[0]["result"])
    assert "L4" not in json.dumps(kept[0]["result"])


def test_both_reads_are_in_the_shipped_ledger() -> None:
    # claude-note:broad-sealed-results on #516 (issuecomment-8139854538).
    rows, _ = trial_ledger.load()
    read = [(r.candidate, r.verdict) for r in rows if r.study_id == bf.STUDY]
    assert read == [("m6-4h-buys", "NOT_SHOWN"), ("book-l-4h", "NOT_SHOWN")]
    for candidate in (M6, BOOK):
        with pytest.raises(ReadOnlyError, match="READ_BEFORE"):
            sealed.read_before(candidate)


def test_a_row_in_the_ledger_is_a_read_too(monkeypatch: pytest.MonkeyPatch) -> None:
    rows, digest = trial_ledger.load()
    rows = [row for row in rows if row.study_id != bf.STUDY]
    row = replace(rows[-1], study_id=bf.STUDY, candidate="m6-4h-buys")
    monkeypatch.setattr(trial_ledger, "load", lambda: ([*rows, row], digest))
    with pytest.raises(ReadOnlyError, match="READ_BEFORE"):
        sealed.read_before(M6)
