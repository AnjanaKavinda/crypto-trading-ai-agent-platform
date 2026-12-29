"""`t1-check-coins-v1`: the one read of T1 on 4h on the six check coins.
ALL DATA SYNTHETIC."""

from __future__ import annotations

import gzip
import hashlib
import json
from collections import Counter
from dataclasses import replace
from decimal import Decimal
from pathlib import Path
from statistics import median
from typing import Any

import pytest
import test_broad_check_coins_516 as layer_1
import test_broad_hand_516 as second
from trading_platform_api.research import __main__ as main
from trading_platform_api.research import broad_approved as library
from trading_platform_api.research import broad_check_coins as bc
from trading_platform_api.research import broad_data as bd
from trading_platform_api.research import broad_files as bf
from trading_platform_api.research import broad_hand as bh
from trading_platform_api.research import broad_hand_study as hs
from trading_platform_api.research import broad_library as bl
from trading_platform_api.research import broad_t1_check as t1
from trading_platform_api.research import broad_trades as tr
from trading_platform_api.research import provenance, trial_ledger
from trading_platform_api.research.read_only_report import ReadOnlyError

D = Decimal
HOUR = bd.HOUR_MS
TEXTS = Path(__file__).parents[2] / library.TEXTS_FOLDER


@pytest.fixture(scope="module")
def m() -> bc.CheckMarket:
    return bc.synthetic_market()


@pytest.fixture(scope="module")
def ran(m: bc.CheckMarket) -> tuple[bc.CheckStudy, dict[str, Any]]:
    return t1.run(m, bc.SYNTHETIC_MINIMUMS)


# ---- layer 1 stays as it was ------------------------------------------------------------------


def test_layer_1_is_what_it_was_before_this_module(
    m: bc.CheckMarket, tmp_path: Path
) -> None:
    """Made by b377e744 on the same synthetic market, before a second read used it.
    Its refusals stand in its own test file, which did not change."""
    study, beside = bc.run(m, bc.SYNTHETIC_MINIMUMS)

    def sha(data: bytes) -> str:
        return hashlib.sha256(data).hexdigest()

    made = {
        name.split(".")[0].removeprefix("check-coins-"): sha(
            gzip.decompress(data) if name.endswith(".gz") else data
        )
        for name, data in bc.tables(study).items()
    }
    assert (
        made
        == {
            "table": "39d97fdf4d3dd89373a55ed0d9dc7a158ba64aa16d7cd157ecba7373ce3108af",  # pragma: allowlist secret
            "table-by": "52787da9488fc7d1d1bd7c50a1d025c8acc1ba68a9dceeef9f4c109bb206490f",  # pragma: allowlist secret
            "trades": "85ccbe7d6020de472fe26206119732d99a627bccabac9bc03cae1eb33c46664c",  # pragma: allowlist secret
            "signals": "6734cfbce75aa9d11297444af51b4ec039cc509a6ea8f64fe57a58cd15c4384f",  # pragma: allowlist secret
            "days": "8a03d8d1ea65e59ffac96fe2f61a54183f9808ebc9d1de8ba47739009d46aa52",  # pragma: allowlist secret
        }
    )
    assert [(one["found"], one["met"]) for one in beside["conditions"]] == [
        ("-95.395", False),
        ("2", False),
        ("0", False),
        ("-2.1791", False),
    ]
    frozen = {
        "known_before": bc.KNOWN,
        "readings": bc.READINGS,
        "ledger_trials_before": 0,
    } | dict.fromkeys(("file_check_sha256", "order_minimums_sha256", "code_commit"), "")
    _, text = bc.write(tmp_path, study, beside, frozen, "", "")
    assert (
        sha(text.split("**Hashes")[0].encode())
        == "a32773e308bf2765bdbc49eb5c56c57a02ea70cb74259877dd15041725e2d39f"  # pragma: allowlist secret
    )
    check = {"A": {"k": {"name": "n", "sha256_rows_before_2025": "0"}}}
    facts = bc.facts_of("c", check, "f", "r")
    del facts["ledger_sha256"], facts["ledger_trials_before"]  # these go on
    assert (
        sha(bc._bytes(facts))
        == "044eb5c80fc77427d666db923b8bbf07b0c45528d119de77f7fe7c29d547a540"  # pragma: allowlist secret
    )
    assert (bc.LAYER_1.study, bc.LAYER_1.key) == ("all-weather-plan-v2", "layer-1")


# ---- the unit and its three ends ----------------------------------------------------------------


def test_the_unit_and_the_approved_text(ran: Any) -> None:
    t1.texts(TEXTS)
    (text, sha), (approval, _) = library.T1_TEXTS.values()
    assert (text, approval) == (t1.TEXT, t1.APPROVAL)
    said = (TEXTS / "broad-signal-t1-check-coins-approval.md").read_text("utf-8")
    assert sha in said and text in said and '**"approve"**' in said
    study, _ = ran
    assert [(r.name, r.form, r.view) for r in study.rows] == [
        ("T1 4h own exit", "as it is", hs.HAND),
        ("T1 4h own exit", "as it is", hs.ALL_HOURS),
    ]
    # Both sides, and also while BTC is falling.
    found = study.found
    assert {t.side for t in found.trades} == {1, -1}
    assert "down" in {study.type_at(t.now)[0] for t in found.trades}
    assert bh.LEFT_OUT not in {one.what for one in found.outcomes}


def test_the_three_ends_of_t1(m: bc.CheckMarket, ran: Any) -> None:
    """The averages, the range and the ends once more, by hand."""
    ends: Counter[str] = Counter()
    for coin in bf.CHECK_COINS:
        tape = m.tape(coin, "4h")
        candles = [tape.candle(i) for i in range(len(tape))]
        closes = [c.close for c in candles]

        def ema(n: int, closes: list[Decimal] = closes) -> list[Decimal | None]:
            value = sum(closes[:n]) / n
            line: list[Decimal | None] = [*[None] * (n - 1), value]
            for close in closes[n:]:
                value += (close - value) * 2 / (n + 1)
                line.append(value)
            return line

        ranges = [
            max(c.high, b.close) - min(c.low, b.close)
            for b, c in zip(candles, candles[1:], strict=False)
        ]
        wide = sum(ranges[:14]) / 14
        atr = {candles[14].close_ms: wide}
        for c, one in zip(candles[15:], ranges[14:], strict=True):
            wide = (wide * 13 + one) / 14
            atr[c.close_ms] = wide
        above = [
            None if slow is None or fast is None else fast > slow
            for fast, slow in zip(ema(20), ema(50), strict=True)
        ]
        crosses = [
            (c.close_ms, 1 if now else -1)
            for c, before, now in zip(candles[1:], above, above[1:], strict=False)
            if before is not None and now is not before
        ]
        quarters = m.tape(coin, "15m")
        for t in (t for t in ran[0].found.trades if t.coin == coin):
            assert (t.now, t.side) in crosses
            paid = quarters.candle(quarters.index(t.entry)).open
            stop = paid - t.side * 2 * atr[t.now]
            back = next((at for at, side in crosses if at > t.now), None)
            limit = second.Plain.wait(second.Plain, t.entry + 240 * HOUR)  # type: ignore[arg-type]
            due, why = limit, "time"
            if back is not None:
                asked = second.Plain.wait(second.Plain, back + bd.QUARTER)  # type: ignore[arg-type]
                if asked < due:
                    due, why = asked, "own exit"
            out, price = due, quarters.candle(quarters.index(due)).open
            for at in range(t.entry, due, bd.QUARTER):
                c = quarters.candle(quarters.index(at))
                if (c.low <= stop) if t.side > 0 else (c.high >= stop):
                    out, why = at, "stop"
                    price = (min if t.side > 0 else max)(stop, c.open)
                    break
            assert (t.out, t.why) == (out, why)
            got = t.legs[0].price_out.scaleb(bd.PRICE_DIGITS)
            assert got == pytest.approx(price.scaleb(bd.PRICE_DIGITS), abs=D("1e-6"))
            ends[why] += 1
    assert set(ends) == {"stop", "time", "own exit"} and min(ends.values()) > 5


class Plain(second.Plain):
    """The plain program of the hand view's own test, with the text's 10-day rule."""

    def one(self, member: bh.Member, now: int, e: bl.Enter) -> dict[str, Any] | str:
        made = super().one(member, now, e)
        limit = self.wait(now + bd.QUARTER + 240 * HOUR)
        return bh.TOO_LATE if isinstance(made, dict) and limit >= self.end else made


def test_a_second_program_gives_the_same_trades_and_lines(
    m: bc.CheckMarket, ran: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(second, "MINIMUMS", bc.SYNTHETIC_MINIMUMS)
    trades, why = Plain(m).group([t1.the_unit(m)])
    study, beside = ran
    found = study.found
    assert [(t.coin, t.side, t.now, t.out, t.why) for t in found.trades] == [
        (*t["key"][1:], t["out"], t["why"]) for t in trades
    ]
    nets = [sum(t["days"].values()) for t in trades]
    for t, net in zip(found.trades, nets, strict=True):
        assert t.net() == pytest.approx(net, abs=D("1e-9"))
    assert study.rows[0].figures["skipped"] == Counter(why.values())
    total, met = sum(nets), beside["conditions"]
    late = sum(
        value
        for t in trades
        for day, value in t["days"].items()
        if bf.stamp(day * bd.DAY_MS)[:4] in ("2023", "2024")
    )
    assert D(met[0]["found"]) == pytest.approx(total, abs=D("0.001"))
    assert D(met[4]["found"]) == pytest.approx(late, abs=D("0.001"))
    rest = total - sum(sorted(nets)[-5:])
    assert D(met[5]["found"]) == pytest.approx(rest, abs=D("0.001"))


def test_no_trade_whose_ten_days_end_after_the_data(
    m: bc.CheckMarket, ran: Any
) -> None:
    unit = t1.the_unit(m)
    tools = tr.Tools(m, bc.SYNTHETIC_MINIMUMS)
    limit = tools.end - 240 * HOUR
    mine = {(t.coin, t.now): t for t in ran[0].found.trades}
    assert max(t.entry for t in mine.values()) < limit
    # The hand view alone, which did not change, still takes some of them.
    alone = {(t.coin, t.now): t for t in bh.HandView(tools).run([unit]).trades}
    more = alone.keys() - mine.keys()
    assert more and all(alone[key].entry >= limit for key in more)
    skipped = {(one.enter.coin, one.now): one.what for one in ran[0].found.skipped}
    assert {skipped[key] for key in more} == {bh.TOO_LATE}


NOON = bf.ms("2022-10-10") + 12 * HOUR
LIMIT = NOON + bd.QUARTER + 240 * HOUR


def market_until(end: int) -> bc.CheckMarket:
    """SYNTHETIC, and cut at ``end``: no candle opens at or after it."""
    made = {}
    for coin, (quarters, hours, funding) in bc.synthetic_rows(60).items():
        made[coin] = bd.coin_data(
            coin,
            [row for row in quarters if int(row[0]) < end],
            [row for row in hours if int(row[0]) + HOUR <= end],
            [one for one in funding if one[0] < end],
            limits=bd.SCREEN if coin == "BTCUSDT" else bc.CHECK,
        )
    btc = made.pop("BTCUSDT")
    return bc.check_market(made, btc, True, {})


@pytest.mark.parametrize(
    ("end", "cross", "tight", "ends"),
    [
        (LIMIT + bd.DAY_MS, False, False, "time"),  # inside
        (LIMIT + bd.QUARTER, False, False, "time"),  # the last candle opens at it
        (LIMIT, False, False, None),  # exactly at the boundary: no open is left
        (LIMIT - 2 * bd.DAY_MS, False, False, None),  # beyond
        (LIMIT + bd.DAY_MS, True, False, "own exit"),
        (LIMIT - 2 * bd.DAY_MS, True, False, None),  # beyond, a cross comes earlier
        (LIMIT + bd.DAY_MS, False, True, "stop"),
        (LIMIT - 2 * bd.DAY_MS, False, True, None),  # beyond, a stop comes earlier
    ],
)
def test_the_limit_at_the_end_of_the_data(
    end: int,
    cross: bool,
    tight: bool,
    ends: str | None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    market = market_until(end)
    buy = bl.Enter("LTCUSDT", 1, stop_distance=D(300 if tight else 15_000))
    leaves = {("LTCUSDT", 1): [NOON + 24 * HOUR]} if cross else {}
    unit = replace(t1.the_unit(market), said=tr.Said([(NOON, buy)], leaves))
    monkeypatch.setattr(t1, "the_unit", lambda market: unit)
    if ends is None:  # settled before the trade is worked out at all
        monkeypatch.setattr(bh.HandView, "_make", lambda *given: pytest.fail("made"))
    study, _ = t1.run(market, bc.SYNTHETIC_MINIMUMS)
    found = study.found
    assert [t.why for t in found.trades] == ([ends] if ends else [])
    assert study.rows[0].figures["skipped"] == ({} if ends else {bh.TOO_LATE: 1})
    assert study.rows[1].figures["trades"] == (1 if ends else 0)
    if ends == "time":
        assert found.trades[0].out == LIMIT
    if ends is None:
        monkeypatch.undo()
        alone = bh.HandView(tr.Tools(market, bc.SYNTHETIC_MINIMUMS)).run([unit])
        # The hand view did not change: a cross in time still saves such a trade there.
        assert [t.why for t in alone.trades] == (["own exit"] if cross else [])


def test_t1_uses_its_own_exit_and_not_the_default_hold(m: bc.CheckMarket) -> None:
    unit = t1.the_unit(m)
    column, default = unit.column, bh.column_of(unit.signal, "4h")
    assert (column.hours, column.own, column.own_stop) == (240, True, True)
    assert default == tr.hold(48) and column != default
    # The stop is that of the signal: twice the ATR of the 4h candles.
    tools = tr.Tools(m, bc.SYNTHETIC_MINIMUMS)
    found = bh.HandView(tools).run([unit])
    stops = {(e.coin, now): e.stop_distance for now, e in unit.said.enters}
    for t in found.trades:
        away = stops[t.coin, t.now]
        assert away is not None
        paid = t.legs[0].price_in
        assert t.risk == pytest.approx(t.size * away / paid, abs=D("1e-9"))
    assert max(t.out - t.entry for t in found.trades) == 240 * HOUR
    # The chosen book keeps its fixed 48 hours.
    assert {one.column for one in bc.the_members(m)} == {default}


def test_one_moment_goes_by_the_coins_as_listed(
    m: bc.CheckMarket, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Six buys at once: the first four fill the 2%, whatever order they came in."""
    unit = t1.the_unit(m)
    now, some = next(
        (now, e)
        for now, e in unit.said.enters
        if tr.in_owner_hours(now) and tr.in_owner_hours(now + bd.QUARTER)
    )
    wide = 5_000  # a stop far enough that the 100% limit does not bind
    enters = [
        (now, replace(some, coin=coin, side=1, stop_distance=D(wide)))
        for coin in reversed(bf.CHECK_COINS)
    ]
    crowd = replace(unit, said=tr.Said(enters))
    monkeypatch.setattr(t1, "the_unit", lambda market: crowd)
    found = t1.run(m, bc.SYNTHETIC_MINIMUMS)[0].found
    assert [t.coin for t in found.trades] == [
        f"{c}USDT" for c in ("AVAX", "LINK", "LTC", "DOT")
    ]
    assert [one.what for one in found.skipped] == [bh.OVER_RISK] * 2


# ---- the verdict ------------------------------------------------------------------------------------


FINE: dict[str, Any] = {
    "nets": ["3"] * 5 + ["1"],
    "coins": ["8", "4", "3", "1", "0", "0"],
    "years": ["9", "6", "-2", "3"],
    "score": "1.0",
}


@pytest.mark.parametrize(
    ("change", "missed"),
    [
        ({}, []),
        # Each at its edge: zero is not above zero, exactly half is allowed.
        ({"coins": ["8", "8", "1", "0", "-1", "0"]}, [2]),
        ({"coins": ["8", "4", "3", "0.0001", "0", "0"]}, []),
        ({"years": ["-1", "9", "0", "3"]}, [3]),
        ({"years": ["0", "9", "0.0001", "3"]}, []),
        ({"score": "0.99999"}, [4]),
        ({"score": None}, [4]),
        ({"years": ["9", "6", "-3", "3"]}, [5]),
        ({"years": ["9", "6", "-2.9999", "3"]}, []),
        ({"nets": ["3.2"] * 5 + ["1", "-1"]}, [6]),
        ({"nets": ["3.2"] * 5 + ["0.0001"]}, []),
        ({"nets": ["4"] * 4}, [6]),  # nothing is left without the best
        ({"coins": ["8.0001", "4", "3", "0.9999", "0", "0"]}, [7]),
        # 50.00% is shown, and it is still more than half.
        ({"coins": ["1", "1", "1", "8.00001", "0", "0"]}, [7]),
        # Without a total above zero there is no share.
        ({"nets": ["1", "-1"], "coins": ["0", "1", "1", "1", "1", "0"]}, [1, 6, 7]),
        ({"nets": ["1", "-3"], "coins": ["0", "1", "1", "1", "1", "-6"]}, [1, 6, 7]),
        # The five best are taken off the total, and the rest stays as it was.
        ({"nets": ["1", "9", "-3", "4", "3", "4", "2", "5"]}, [6]),
        ({"nets": ["1", "9", "-3", "4", "3", "4", "2.0001", "5"]}, []),
    ],
)
def test_the_seven_lines(change: dict[str, Any], missed: list[int]) -> None:
    given = FINE | change
    years = {2020: D(-99)} | dict(zip(hs.YEARS, map(D, given["years"]), strict=True))
    said, conditions = t1.verdict(
        [D(one) for one in given["nets"]],
        dict(zip(bf.CHECK_COINS, map(D, given["coins"]), strict=True)),
        years,
        None if given["score"] is None else D(given["score"]),
    )
    assert [k for k, one in enumerate(conditions, 1) if not one["met"]] == missed
    assert len(conditions) == 7 and said == ("NOT_SHOWN" if missed else "PASSED")


# ---- what stands beside it, and BTC -------------------------------------------------------------------


def test_what_is_shown_comes_from_the_written_trades(ran: Any) -> None:
    study, made = ran
    beside, row = made["beside"], study.rows[0]
    lines = [
        t
        for t in layer_1.lines_of(bc.tables(study)["check-coins-trades.csv.gz"])
        if t["view"] == hs.HAND
    ]
    results = [(t, D(t["after_costs_1_5x"])) for t in lines]

    def same(part: dict[str, Any], values: list[Decimal]) -> None:
        assert part["trades"] == len(values)
        assert D(part["usdt"]) == pytest.approx(sum(values), abs=D("0.001"))
        if values:
            mean = sum(values) / len(values)
            assert D(part["average"]) == pytest.approx(mean, abs=D("0.001"))
            assert D(part["middle"]) == pytest.approx(median(values), abs=D("0.001"))

    best = sorted(results, key=lambda one: -one[1])[:10]
    for when in ("all years", *map(str, range(2020, 2025))):
        chosen = [
            (t, net) for t, net in results if when in ("all years", t["entry_time"][:4])
        ]
        for name, side in (("all", None), ("buys", "1"), ("sells", "-1")):
            values = [net for t, net in chosen if side in (None, t["side"])]
            same(beside["sides_by_year"][name][when], values)
        rest = [net for t, net in chosen if (t, net) not in best]
        same(beside["without_the_ten_best_by_year"][when], rest)
    for name, why in (
        ("opposite cross", "own exit"),
        ("stop", "stop"),
        ("10-day limit", "time"),
    ):
        values = [net for t, net in results if t["exit"] == why]
        same(beside["how_trades_ended"][name], values)
    shown = [
        (one["coin"], one["entry_time"], D(one["usdt"]))
        for one in beside["ten_best_trades"]
    ]
    for (coin, entry, usdt), (t, net) in zip(shown, best, strict=True):
        assert (coin, entry) == (t["coin"], t["entry_time"])
        assert usdt == pytest.approx(net, abs=D("0.001"))
    signs = "".join("+" if net > 0 else "-" for _, net in results)
    assert beside["longest_losing_run"] == max(map(len, signs.split("+")))
    by = {one["by"] for one in row.by}
    assert by >= {"buys", "sells", "BTC down", "market wild", "market calm"}
    assert not any(one.startswith("member") for one in by)
    assert {"after_costs_1x", "largest_position", "largest_fall_1_5x"} <= set(
        row.figures
    )


def test_btc_is_only_a_label(m: bc.CheckMarket, ran: Any) -> None:
    """With other BTC days every trade, reason and judged figure is the same."""
    days = m.tape("BTCUSDT", "1d")
    other = bd.Tape("BTCUSDT", "1d")
    for i in range(len(days)):
        price = 80_000 - 300 * i  # over 10% lower in any 28 days
        other.add(days.time(i), (price, price + 9, price - 400, price - 300, 1, -1))
    study, beside = t1.run(replace(m, btc_days=other), bc.SYNTHETIC_MINIMUMS)
    old, old_beside = ran
    assert study.found.trades == old.found.trades
    assert study.found.outcomes == old.found.outcomes
    assert beside == old_beside and study.rows[0].years == old.rows[0].years
    assert study.rows[0].types != old.rows[0].types
    assert study.rows[0].types["up"] == study.rows[0].types["sideways"] == 0
    assert "BTCUSDT" not in {t.coin for t in study.found.trades}


def test_no_other_market_and_no_row_from_2025() -> None:
    with pytest.raises(ReadOnlyError, match="NOT_THE_CHECK"):
        t1.run(second.random_market(2), second.MINIMUMS)
    with pytest.raises(ReadOnlyError, match="FROM_2025"):
        bd.Tape("LTCUSDT", "15m", t1.CHECK).add(bf.SCREEN_END, (1, 1, 1, 1, 1, -1))


# ---- the command: once, and apart from layer 1 ----------------------------------------------------------


class Desk(layer_1.Desk):
    """Layer 1's desk, whose files go on after 2024, with either command."""

    def t1(self, stage: str, *more: str, out: str = "t1") -> tuple[int, str]:
        real = main.main

        def other(given: list[str]) -> int:
            return real(["t1-check-coins-read", *given[1:]])

        with pytest.MonkeyPatch.context() as patch:
            patch.setattr(main, "main", other)
            return self.go(stage, *more, out=out)

    def t1_freeze(self) -> str:
        code, said = self.t1("freeze")
        assert code == 0, said
        assert not any(word in said for word in ("Verdict", "PASSED", "NOT_SHOWN"))
        raw = (self.folder / "t1" / t1.FREEZE).read_bytes()
        sha = hashlib.sha256(raw).hexdigest()
        assert sha in said
        return sha


@pytest.fixture
def desk(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> Desk:
    monkeypatch.setattr(provenance, "code_commit", lambda git: "a" * 40)
    monkeypatch.setattr(bc, "low_priority", lambda: "")
    for module in (bc, t1):
        monkeypatch.setattr(module, "self_check", lambda: "left out in this test")
    monkeypatch.setattr(bc, "register", lambda: tmp_path / "home")
    monkeypatch.setattr(bf, "LATEST_START", bf.SCREEN_END)
    layer_1.ledger_before_the_reads(monkeypatch)
    return Desk(tmp_path / "data", capsys)


@pytest.mark.parametrize("t1_first", [True, False])
def test_each_is_read_once_and_neither_blocks_the_other(
    desk: Desk, t1_first: bool
) -> None:
    ours, theirs = desk.t1_freeze(), desk.freeze()
    assert not bc._entry(t1.KEY).exists() and not bc._entry().exists()
    # A freeze record opens its own read alone.
    assert "WRONG_FREEZE" in desk.t1("read", "--freeze-sha256", theirs)[1]
    steps = [
        (desk.t1, ours, t1.KEY, bc.KEY),
        (desk.go, theirs, bc.KEY, t1.KEY),
    ]
    for go, sha, key, _ in steps if t1_first else steps[::-1]:
        code, said = go("read", "--freeze-sha256", sha)
        assert code == 0 and "Verdict: " in said, said
        assert json.loads(bc._entry(key).read_bytes())["candidate"] == key
        code, said = go("read", "--freeze-sha256", sha)
        assert code == 2 and "READ_BEFORE" in said
    assert "READ_BEFORE" in desk.t1("freeze", out="elsewhere")[1]
    assert not (desk.folder / "elsewhere").exists()

    out = desk.folder / "t1"
    raw = (out / f"{t1.REPORT}.json").read_bytes()
    report, text = json.loads(raw), (out / f"{t1.REPORT}.md").read_text("utf-8")
    assert (report["study"], report["candidate"]) == (t1.STUDY, t1.KEY)
    assert len(report["conditions"]) == 7 and "SYNTHETIC" not in text
    assert f"**Verdict: {report['verdict']}**" in text
    for one in (*t1.KNOWN, *t1.READINGS, t1.MEANING[report["verdict"]]):
        assert one in text
    frozen = report["frozen"]
    assert {t1.TEXT, t1.APPROVAL} <= {
        name.split("(")[1][:-1] for name in frozen["texts_sha256"]
    }
    assert "members" not in frozen and len(frozen["passes_if"]) == 8
    entry = json.loads(bc._entry(t1.KEY).read_bytes())
    assert entry["study"] == t1.STUDY and entry["state"] == "read"
    assert entry["result_sha256"] == hashlib.sha256(raw).hexdigest()
    # Every signal of the files is from before 2025, though the files go on.
    signals = layer_1.lines_of((out / "check-coins-signals.csv.gz").read_bytes())
    assert signals and max(one["signal_time"] for one in signals) < "2025"


def test_a_crash_uses_up_this_read_alone(
    desk: Desk, monkeypatch: pytest.MonkeyPatch
) -> None:
    ours, theirs = desk.t1_freeze(), desk.freeze()

    def crash(*given: Any) -> Any:
        # The mark is there before the first data file is opened.
        assert json.loads(bc._entry(t1.KEY).read_bytes())["state"] == "opened"
        raise MemoryError("a secret path")

    with monkeypatch.context() as patch:
        patch.setattr(bc, "load", crash)
        with pytest.raises(MemoryError):
            desk.t1("read", "--freeze-sha256", ours)
    kept = bc._entry(t1.KEY).read_text()
    assert json.loads(kept)["state"] == "broke off" and "secret" not in kept
    code, said = desk.t1("read", "--freeze-sha256", ours)
    assert code == 2 and "READ_BEFORE" in said
    assert desk.go("read", "--freeze-sha256", theirs)[0] == 0


def test_a_failed_self_check_or_a_changed_text_opens_nothing(
    desk: Desk, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    sha = desk.t1_freeze()
    opened: list[Any] = []
    monkeypatch.setattr(bc, "load", lambda *given: opened.append(given))

    def failed() -> str:
        raise ReadOnlyError("SELF_CHECK_FAILED: made up")

    with monkeypatch.context() as patch:
        patch.setattr(t1, "self_check", failed)
        assert "SELF_CHECK_FAILED" in desk.t1("read", "--freeze-sha256", sha)[1]
    changed = tmp_path / "texts"
    changed.mkdir()
    for path in TEXTS.glob("broad-signal-*.md"):
        (changed / path.name).write_bytes(path.read_bytes())
    with (changed / "broad-signal-t1-check-coins.md").open("ab") as text:
        text.write(b"\n")
    said = desk.t1("read", "--freeze-sha256", sha, "--texts", str(changed))[1]
    assert "WRONG_LIBRARY" in said
    assert not opened and not bc._entry(t1.KEY).exists()


def test_the_ledger_refuses_the_read_it_names(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(bc, "register", lambda: tmp_path)
    names = [(t1.STUDY, t1.KEY), (bc.STUDY, bc.KEY)]
    for named in names:  # the shipped ledger holds both, without any mark
        with pytest.raises(ReadOnlyError, match="in the trial ledger"):
            bc.refuse_a_second(*named)
    layer_1.ledger_before_the_reads(monkeypatch)
    rows, sha = trial_ledger.load()
    for named, other in (names, names[::-1]):
        row = replace(rows[-1], study_id=named[0], candidate=named[1])
        with monkeypatch.context() as patch:
            patch.setattr(trial_ledger, "load", lambda row=row: ([*rows, row], sha))
            with pytest.raises(ReadOnlyError, match="in the trial ledger"):
                bc.refuse_a_second(*named)
            bc.refuse_a_second(*other)


def test_the_self_check_passes() -> None:
    assert "passed" in t1.self_check()
