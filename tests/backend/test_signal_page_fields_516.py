"""What the full signal pages need (#516, ``signal-details-rules``). ALL DATA SYNTHETIC:
made-up prices, rates and notes; no result about any market."""

from __future__ import annotations

import copy
import json
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
import test_vt_paper_record as vt_made
from test_hand_paper_record_516 import FROZEN, START_MS, at_day
from test_hand_record_desk_516 import DAYS, checked, later, raw, rows
from test_xau_forward import flat
from trading_platform_api import gold_signal_page
from trading_platform_api import hand_paper_marks as notes
from trading_platform_api import vt_paper_record_api as vt_api
from trading_platform_api.practice_signals import rules
from trading_platform_api.research import broad_trades as engine
from trading_platform_api.research import hand_paper_record as rec
from trading_platform_api.research import hand_record_desk as desk
from trading_platform_api.research import signal_page_fields as fields
from trading_platform_api.research import vt_paper_record as vt_record
from trading_platform_api.research import xau_forward as gold_rule
from trading_platform_api.research.broad_data import DAY_MS, QUARTER, Tape
from trading_platform_api.research.candles import Candle
from trading_platform_api.research.event_calendar import calendars_in_use, load_calendar
from trading_platform_api.research.futures_data import HOUR_MS
from trading_platform_api.research.indicators import adx_wilder, atr_wilder, ema

__all__ = ["later", "raw", "rows"]
D = Decimal
CALENDAR = load_calendar()
CALENDARS = calendars_in_use()


@pytest.fixture(scope="module")
def body(rows) -> dict[str, Any]:
    return rec.paper_record(rows, FROZEN, as_of=at_day(DAYS, 40))


@pytest.fixture(scope="module")
def more(rows, body) -> dict[str, Any]:
    return desk.additions(rows, FROZEN, body, CALENDARS)


def candles(rows, coin: str, step: int, until: int) -> list[list[Decimal]]:
    """Open, high, low, close, volume of whole candles up to ``until``, made here."""
    size = step // QUARTER
    quarters = [r for r in rows[coin].quarters if int(r[0]) >= FROZEN.warm_up_from]
    found = []
    for i in range(0, len(quarters), size):
        part = quarters[i : i + size]
        if len(part) < size or int(part[0][0]) + step > until:
            break
        found.append(
            [
                D(part[0][1]),
                max(D(r[2]) for r in part),
                min(D(r[3]) for r in part),
                D(part[-1][4]),
                sum((D(r[5]) for r in part), D(0)),
            ]
        )
    return found


def near(text: str, value: Decimal | None) -> bool:
    assert value is not None
    return abs(D(text) - value) < D("0.0002")


# ---- the paper record's signals ----------------------------------------------------------


def test_each_signal_has_its_rules_own_values_counted_again_here(rows, more) -> None:
    done = set()
    for name, page in more["pages"].items():
        key, coin, side, _ = name.split(":", 3)
        if (key, side) in done:
            continue
        done.add((key, side))
        now = rec._parse(page["known_at"])
        step = HOUR_MS if key == "r2-1h" else 4 * HOUR_MS
        own = candles(rows, coin, step, now)
        closes = [c[3] for c in own]
        values = page["values"]
        assert D(page["signal_close"]) == closes[-1]
        bars = [Candle(at_day(i), *one) for i, one in enumerate(own)]
        atr = atr_wilder(bars, 14)[-1]
        if key == "t1-4h":
            fast, slow = ema(closes, 20), ema(closes, 50)
            assert near(values["ema20"], fast[-1]) and near(values["ema50"], slow[-1])
            assert near(values["atr"], atr)
            assert (D(values["ema20"]) > D(values["ema50"])) == (side == "long")
        elif key == "t3-4h":
            adx = adx_wilder(bars, 14)
            assert near(values["adx_before"], adx[-2]) and near(values["adx"], adx[-1])
            assert D(values["adx_before"]) <= 25 <= D(values["adx"])
            assert (D(values["plus_di"]) > D(values["minus_di"])) == (side == "long")
        else:
            today = own[-((now - 1) % DAY_MS // HOUR_MS + 1) :]
            traded = sum((c[1] + c[2] + c[3]) / 3 * c[4] for c in today)
            average = traded / sum(c[4] for c in today)
            assert atr is not None and near(values["day_average"], average)
            assert near(values["distance_in_atr"], (closes[-1] - average) / atr)
            assert (D(values["distance_in_atr"]) < -2) == (side == "long")
            line = ema(closes, 200)
            assert near(values["ema200_slope"], line[-1] - line[-2])  # type: ignore[operator]
        assert (page["trend_and_volume"] is None) == (key == "r2-1h")
    assert {key for key, _ in done} == {"t1-4h", "r2-1h", "t3-4h"}


def test_entry_and_stop_for_information_stand_only_on_a_signal_not_taken(more) -> None:
    pages = more["pages"]
    trades = [*more["finished_trades"]["trades"], *more["open_trades"]]
    named = more["signals_not_taken"]
    assert set(pages) == {one["signal_id"] for one in (*trades, *named)}
    for one in trades:
        page = pages[one["signal_id"]]
        assert page["for_information"] is None
        way = abs(D(one["entry_price"]) - D(one["stop_price"])) / D(one["entry_price"])
        share = D(page["costs"]["round_trip_percent"]) / way
        assert abs(D(page["costs"]["share_of_risk_percent"]) - share) <= D("0.02")
    for one in named:
        page, side = pages[one["signal_id"]], 1 if one["side"] == "long" else -1
        plan = page["for_information"]
        assert plan["entry_price"] == page["signal_close"]
        assert side * (D(plan["entry_price"]) - D(plan["stop_price"])) > 0
        if one["member_key"] == "t1-4h":
            way = abs(D(plan["entry_price"]) - D(plan["stop_price"]))
            assert near(str(way), 2 * D(page["values"]["atr"]))
        counted = D(page["costs"]["counted_share_of_risk_percent"])
        assert abs(counted - D("1.5") * D(page["costs"]["share_of_risk_percent"])) < D(
            "0.02"
        )
        assert "result" not in json.dumps(page) and "exit" not in json.dumps(page)


def test_the_stop_of_a_taken_trade_is_as_far_as_the_one_for_information(
    rows, later
) -> None:
    """The same rule gives both: for a trade that was taken it is the record's own."""
    keys = {member.name: key for key, member in later.members.items()}
    for trade in later.group.trades:
        one = next(
            o
            for o in later.group.outcomes
            if (o.member, o.now, o.enter.coin, o.enter.side)
            == (trade.member, trade.now, trade.coin, trade.side)
        )
        close = D(1)  # the way to the stop does not depend on it
        way = fields._stop_distance(later, later.members[keys[one.member]], one, close)
        assert way is not None
        taken = trade.legs[0].price_in * trade.risk / trade.size
        assert abs(way - taken) < D("0.0001")


def test_levels_are_the_practice_levels_and_yesterdays_volume_ones_are_not_known(
    rows, more
) -> None:
    name, page = next(iter(more["pages"].items()))
    coin, now = name.split(":")[1], rec._parse(page["known_at"])
    known = page["levels"]["values"]
    assert set(page["levels"]["not_known"]) == set(fields.FROM_1M)
    assert set(known) | set(fields.FROM_1M) == set(rules.LEVEL_NAMES)

    def part(start: int, end: int) -> list[Any]:
        return [r for r in rows[coin].quarters if start <= int(r[0]) < end]

    today = now - now % DAY_MS
    day, two = part(today - DAY_MS, today), part(now - 2 * DAY_MS, now)
    assert D(known["prior_day_high"]) == max(D(r[2]) for r in day)
    assert D(known["prior_day_low"]) == min(D(r[3]) for r in day)
    assert D(known["hours48_high"]) == max(D(r[2]) for r in two)
    assert D(known["prior_week_val"]) < D(known["prior_week_poc"])
    # One candle less: its levels are left out, never worked out from the rest.
    gone = int(day[5][0])
    short = replace(
        rows[coin], quarters=[r for r in rows[coin].quarters if int(r[0]) != gone]
    )
    moment = datetime.fromtimestamp(now / 1000, UTC)
    left = fields.levels_at(fields._Bars(short), moment)
    assert left["not_known"]["prior_day_high"] == "CANDLES_MISSING"
    assert "prior_day_high" not in left["values"]
    assert left["values"]["prior_week_poc"] == known["prior_week_poc"]


def test_nothing_after_a_signal_changes_what_was_known_at_it(rows, more) -> None:
    """Another future (SYNTHETIC: every price 7% away after day 6) leaves the pages of
    the earlier signals as they were, and the check of that day gave the same ones."""
    cut = START_MS + 6 * DAY_MS

    def other(row: Any) -> Any:
        if int(row[0]) < cut:
            return row
        return (row[0], *(str(D(v) * D("1.07")) for v in row[1:5]), row[5])

    changed = {
        coin: replace(
            one,
            quarters=[other(r) for r in one.quarters],
            hours=[other(r) for r in one.hours],
        )
        for coin, one in rows.items()
    }
    body = rec.paper_record(changed, FROZEN, as_of=at_day(DAYS, 40))
    again = desk.additions(changed, FROZEN, body, CALENDARS)["pages"]

    def early(pages: dict[str, Any]) -> dict[str, Any]:
        """Taken or not can hang on a later exit in one candle: only what was known."""
        return {
            name: page | dict.fromkeys(("for_information", "costs", "costs_usdt"))
            for name, page in pages.items()
            if rec._parse(page["known_at"]) <= cut
        }

    assert early(again) == early(more["pages"]) and early(again)
    day = checked(rows, cut - DAY_MS + desk.LAST_CHECK, calendars=CALENDARS)
    assert day["pages"]
    for name, page in day["pages"].items():
        assert early({name: page}) == early({name: more["pages"][name]})


def test_costs_in_usdt_are_the_trades_own_and_none_without_a_trade(more, later) -> None:
    """Counted again: 0.05% fee and the coin's slippage, on the value going in and on the
    value coming out."""
    ended = more["finished_trades"]["trades"]
    assert ended and more["open_trades"] and more["signals_not_taken"]
    for one in (*ended, *more["open_trades"]):
        costs = more["pages"][one["signal_id"]]["costs_usdt"]
        rate = fields.engine.cost_a_side(one["coin"])
        size, is_open = D(one["size_usdt"]), "exit_price" not in one
        out = size if is_open else size * D(one["exit_price"]) / D(one["entry_price"])
        assert abs(D(costs["in"]) - rate * size) < D("0.0002")
        assert abs(D(costs["out"]) - rate * out) < D("0.0002")
        assert costs["out_is_about"] is is_open and not costs["funding_included"]
        trip = D(costs["in"]) + D(costs["out"])
        assert abs(D(costs["round_trip"]) - trip) <= D("0.0001")
        assert abs(D(costs["counted_round_trip"]) - D("1.5") * trip) <= D("0.0002")
    for one in more["signals_not_taken"]:
        assert more["pages"][one["signal_id"]]["costs_usdt"] is None


def test_the_costs_of_an_open_trade_do_not_move_with_the_price(
    rows, more, tmp_path: Path
) -> None:
    """The last hours of the record made 2% higher and 2% lower (SYNTHETIC): the open
    trades' whole pages are equal, on the record's rows and as the screen gets them."""
    last = at_day(DAYS, 0)
    entered = max(rec._parse(one["entry_at"]) for one in more["open_trades"])
    cut = entered + QUARTER
    assert cut < rec._ms(last)
    found = {}
    for factor in ("1.02", "0.98"):

        def moved(row: Any, factor: str = factor) -> Any:
            if int(row[0]) < cut:
                return row
            return (row[0], *(str(D(v) * D(factor)) for v in row[1:5]), row[5])

        changed = {
            coin: replace(one, quarters=[moved(r) for r in one.quarters])
            for coin, one in rows.items()
        }
        body = rec.paper_record(changed, FROZEN, as_of=at_day(DAYS, 40))
        again = desk.additions(changed, FROZEN, body, CALENDARS)
        answer = screen(again, body, tmp_path)
        found[factor] = {
            one["signal_id"]: (one["page"], one["open_result_after_entry_cost_usdt"])
            for one in answer["open_trades"]
            if one["page"]["status"] == "SHOWN"  # not behind an older hidden trade
        }
    up, down = found["1.02"], found["0.98"]
    both = set(up) & set(down)
    assert both
    for name in both:
        assert up[name][0]["status"] == "SHOWN" and up[name][0] == down[name][0]
        assert up[name][0]["costs_usdt"]["out_is_about"]
    assert any(up[name][1] != down[name][1] for name in both)  # the price did move


# ---- hidden until the owner's note --------------------------------------------------------


def screen(more, body, place: Path | None, change: Any = None) -> dict[str, Any]:
    answer = {
        "record": body,
        **copy.deepcopy(more),
        "today": {
            "status": "OFF",
            "signals": None,
            "exits": None,
        },
    }
    if change is not None:
        change(answer)
    return notes.beside(answer, None, place)


def one_open(more) -> tuple[str, str]:
    """An open trade, and a later signal in its coin that was not taken: made by moving
    a real synthetic row's time after the trade's."""
    trade = more["open_trades"][0]
    later_at = rec._iso_ms(rec._parse(trade["signal_at"]) + 4 * HOUR_MS)
    return trade["signal_id"], f"r2-1h:{trade['coin']}:short:{later_at}"


def not_taken_after(more, close: str) -> dict[str, Any]:
    """``more`` with that later signal, whose own candle closed at ``close``."""
    mark, name = one_open(more)
    page = copy.deepcopy(more["pages"][more["signals_not_taken"][0]["signal_id"]])
    page |= {"signal_close": close, "known_at": name.split(":", 3)[3]}
    page["for_information"] |= {"entry_price": close}
    row = {
        "signal_id": name,
        "member_key": "r2-1h",
        "coin": name.split(":")[1],
        "side": "short",
        "signal_at": page["known_at"],
        "reason": "a trade was open",
    }
    made = dict(more)
    made["signals_not_taken"] = [row, *more["signals_not_taken"]]
    made["pages"] = more["pages"] | {name: page}
    return made


@pytest.mark.parametrize("place_there", [True, False])
def test_a_hidden_trade_up_or_down_gives_the_same_later_row(
    more, body, tmp_path: Path, place_there: bool
) -> None:
    place = tmp_path if place_there else None  # no folder: no note can be saved
    mark, name = one_open(more)
    found = {}
    for way, close in (("up", "61234.5"), ("down", "23456.7")):
        answer = screen(not_taken_after(more, close), body, place)
        assert close not in json.dumps(answer)
        found[way] = answer
        (row,) = [s for s in answer["signals_not_taken"] if s["signal_id"] == name]
        assert row["page"] == {
            "status": "AFTER_YOUR_NOTE",
            "signal_id_to_mark": mark,
        }
        assert set(row) == {
            *("signal_id", "member_key", "coin", "side", "signal_at", "reason", "page")
        }
        assert "pages" not in answer
    assert found["up"] == found["down"]
    # What came before the trade's signal says nothing about it, and stays.
    first = min(rec._parse(t["signal_at"]) for t in more["open_trades"])
    for row in found["up"]["signals_not_taken"]:
        if rec._parse(row["signal_at"]) <= first:
            assert row["page"]["status"] == "SHOWN"
    oldest: dict[str, str] = {}
    for row in sorted(more["open_trades"], key=lambda one: one["signal_at"]):
        oldest.setdefault(row["coin"], row["signal_at"])
    for row in found["up"]["open_trades"]:
        later = row["signal_at"] > oldest[row["coin"]]
        assert row["page"]["status"] == ("AFTER_YOUR_NOTE" if later else "SHOWN")
        assert row["mark"] is None and (row["entry_price"] is None) is later


def test_the_values_come_with_the_note_or_the_end_of_the_trade(
    more, body, tmp_path: Path
) -> None:
    mark, name = one_open(more)
    coin = name.split(":")[1]
    in_coin = [
        t["signal_id"]
        for t in more["open_trades"]
        if t["coin"] == coin and t["signal_at"] < name.split(":", 3)[3]
    ]
    made = not_taken_after(more, "61234.5")

    def page(answer: dict[str, Any]) -> dict[str, Any]:
        return next(
            s["page"] for s in answer["signals_not_taken"] if s["signal_id"] == name
        )

    def ended(answer: dict[str, Any]) -> None:
        answer["today"]["exits"] = [
            {"signal_id": n, "exit_at": body["computed_through"]} for n in in_coin
        ]

    assert page(screen(made, body, tmp_path, ended))["signal_close"] == "61234.5"
    for one in in_coin:
        assert page(screen(made, body, tmp_path))["status"] == "AFTER_YOUR_NOTE"
        line = {
            "signal_id": one,
            "seen_in_time": True,
            "would_take": True,
            "marked_at": body["computed_through"],
            "state": "ENTERED",
        }
        notes.save(tmp_path, line)
    assert page(screen(made, body, tmp_path))["signal_close"] == "61234.5"


@pytest.mark.parametrize(
    ("state", "about", "status"),
    [
        ("NOT_TAKEN", None, "AFTER_YOUR_NOTE"),
        ("WAITING_FOR_ENTRY", None, "AFTER_YOUR_NOTE"),  # it will not be taken
        ("WAITING_FOR_ENTRY", {"entry_price": "1"}, "AFTER_YOUR_NOTE"),
        ("ENTERED", None, "AFTER_YOUR_NOTE"),
        ("ENDED", None, "AFTER_YOUR_NOTE"),
    ],
)
def test_a_signal_of_today_follows_the_same_rule(
    more, body, tmp_path: Path, state: str, about: Any, status: str
) -> None:
    _, name = one_open(more)
    made = not_taken_after(more, "61234.5")

    def today(answer: dict[str, Any]) -> None:
        row = made["signals_not_taken"][0] | {"state": state, "about": about}
        answer["signals_not_taken"] = made["signals_not_taken"][1:]
        answer["today"] |= {"signals": [row]}

    (row,) = screen(made, body, tmp_path, today)["today"]["signals"]
    assert row["page"]["status"] == status


# ---- costs, events, averages ---------------------------------------------------------------


def test_event_risk_looks_back_only_with_a_calendar_that_was_there() -> None:
    read_on = datetime.fromisoformat(CALENDAR.retrieved_at).replace(tzinfo=UTC)
    first = next(
        e for e in CALENDAR.upcoming(read_on + timedelta(days=3)) if e.impact == "high"
    )
    ahead = fields.event_risk_at(CALENDARS, first.scheduled_utc - timedelta(hours=11))
    assert ahead["status"] == "KNOWN" and ahead["high_impact_ahead"] is True
    assert ahead["event"]["name"] == first.name
    for at, reason in (
        (read_on + timedelta(hours=23), "CALENDAR_NEWER_THAN_SIGNAL"),
        (CALENDAR.coverage_end - timedelta(hours=1), "NOT_COVERED"),
    ):
        found = fields.event_risk_at(CALENDARS, at)
        assert (found["status"], found["reason"]) == ("NOT_KNOWN", reason)
        assert found["high_impact_ahead"] is None and found["event"] is None
        point = fields.event_point(CALENDARS, at)
        assert (point["points"], point["state"]) == (0, "NOT_KNOWN")
    for at in (first.scheduled_utc, read_on + timedelta(days=3)):
        assert fields.event_risk_at((), at)["status"] == "NOT_KNOWN"
        assert fields.event_point((), at)["state"] == "NOT_KNOWN"


# ---- signal strength (form B) --------------------------------------------------------------


@pytest.mark.parametrize("coin", ["BTCUSDT", "ADAUSDT"])
def test_the_costs_point_is_the_practice_one_at_both_edges(coin: str) -> None:
    trip = rules.round_trip(coin)
    assert trip == 2 * engine.cost_a_side(coin)
    for stop, state, more_words in (
        (trip * 20, "YES", False),  # exactly 5%
        (trip * 20 - D("0.000001"), "NO", False),
        (trip * 10, "NO", False),  # exactly 10%
        (trip * 10 - D("0.000001"), "NO", True),
    ):
        found = fields.cost_point(coin, stop)
        plan = SimpleNamespace(cost_share=trip / stop, stop_share=stop)
        assert found["points"] == rules.cost_part(plan)["points"]  # type: ignore[arg-type]
        assert (found["state"], found["points"]) == (state, int(state == "YES"))
        assert found["reason"].endswith("Practice signals stop at 10%") == more_words
    none = fields.cost_point(coin, None)
    assert (none["points"], none["state"]) == (0, "NOT_KNOWN")


@pytest.mark.parametrize("side", [1, -1])
def test_the_trend_point_is_the_practice_one_and_unknown_gives_none(side: int) -> None:
    words = ("UP", "DOWN", "FLAT", "UNKNOWN", None)
    for four, day in [(a, b) for a in words for b in words]:
        found = fields.trend_point(side, four, day)
        if None in (four, day) or "UNKNOWN" in (four, day):
            assert (found["points"], found["state"]) == (0, "NOT_KNOWN")
            continue
        own = rules.trend_part("LONG" if side > 0 else "SHORT", four, day)  # type: ignore[arg-type]
        assert found["points"] == own["points"] and found["reason"] == own["reason"]
        assert found["state"] == ("YES" if own["points"] else "NO")


def test_each_signal_is_counted_again_here_from_the_stored_candles(rows, more) -> None:
    """Trend from candles made here, costs from the signal's own close, for signals that
    were taken and that were not."""
    parts_seen = set()
    for name, page in more["pages"].items():
        _, coin, side, _ = name.split(":", 3)
        now, own = rec._parse(page["known_at"]), page["strength"]
        parts = own["parts"]
        words = []
        for step in (4 * HOUR_MS, DAY_MS):
            closes = [c[3] for c in candles(rows, coin, step, now)][-500:]
            fast, slow, last = ema(closes, 20)[-1], ema(closes, 50)[-1], closes[-1]
            assert fast is not None and slow is not None
            up, down = last > slow and fast > slow, last < slow and fast < slow
            words.append("up" if up else "down" if down else "flat")
        wish, against = ("up", "down") if side == "long" else ("down", "up")
        assert parts["trend"]["points"] == int(words[0] == wish and words[1] != against)
        assert parts["trend"]["reason"].startswith(
            f"4h trend {words[0]}, 1D trend {words[1]}:"
        )
        if page["for_information"] is not None:  # its costs stand on the same distance
            share = D(page["costs"]["share_of_risk_percent"])
            assert abs(share - 5) < D("0.01") or parts["costs"]["points"] == int(
                share < 5
            )
        assert own["status"] == "SCORED" and own["out_of"] == 3 and own["stars"] is None
        assert own["points"] == sum(
            parts[k]["points"] for k in ("costs", "trend", "event_risk")
        )
        for free in ("level", "order_flow"):
            assert (parts[free]["points"], parts[free]["max"]) == (0, 2)
            assert parts[free]["state"] == "DOES_NOT_COUNT"
        parts_seen |= {(k, parts[k]["state"]) for k in ("costs", "trend")}
    assert {("trend", "YES"), ("trend", "NO")} <= parts_seen


def test_the_points_stay_the_same_before_and_after_the_entry(rows, body, more) -> None:
    """Later candles (all changed or cut off) and the real entry price change nothing."""
    (one, *_) = more["finished_trades"]["trades"]
    name, coin = one["signal_id"], one["coin"]
    now = rec._parse(more["pages"][name]["known_at"])
    moment = datetime.fromtimestamp(now / 1000, UTC)
    seen = more["pages"][name]["strength"]
    changed = dict(rows)

    def after(row: Any) -> Any:
        if int(row[0]) < now:
            return row
        return [row[0], *(str(D(v) * D("1.01")) for v in row[1:5]), *row[5:]]

    changed[coin] = replace(
        rows[coin],
        quarters=[after(r) for r in rows[coin].quarters],
        hours=[after(r) for r in rows[coin].hours],
    )
    end = int((moment.replace(hour=0, minute=0) + timedelta(days=2)).timestamp() * 1000)
    later_on = rec.paper_record(
        changed, FROZEN, as_of=datetime.fromtimestamp(end / 1000, UTC)
    )
    again = desk.additions(changed, FROZEN, later_on, CALENDARS)
    assert again["pages"][name]["strength"] == seen


def test_a_missing_candle_makes_the_trend_not_known() -> None:
    tape = Tape("BTCUSDT", "4h")
    step, start = 4 * HOUR_MS, tape.limits.start // DAY_MS * DAY_MS
    for i in range(60):
        if i != 30:
            tape.add(start + i * step, (100 + i, 101 + i, 99 + i, 100 + i, 1, 0))
    market: Any = SimpleNamespace(tape=lambda coin, timeframe: tape)
    now = start + 60 * step
    assert fields.trend_word(market, "BTCUSDT", "4h", now) is None
    assert fields.trend_word(market, "BTCUSDT", "4h", start + 30 * step) == "UNKNOWN"
    assert fields.trend_word(market, "BTCUSDT", "4h", now + step) is None


def test_a_newer_calendar_changes_no_old_signal(rows, body, more) -> None:
    """SYNTHETIC newer calendar without a single event, in use from the last day on."""
    newest = max(rec._parse(p["known_at"]) for p in more["pages"].values())
    since = datetime.fromtimestamp((newest - newest % DAY_MS) / 1000, UTC)
    newer = replace(CALENDAR, events=(), retrieved_at=since.date().isoformat())
    both = desk.additions(rows, FROZEN, body, (*CALENDARS, (since, newer)))["pages"]
    old = [
        n
        for n, p in more["pages"].items()
        if rec._parse(p["known_at"]) < newest // DAY_MS * DAY_MS
    ]
    assert old and all(both[n] == more["pages"][n] for n in old)
    first = next(e for e in CALENDAR.upcoming(since) if e.impact == "high")
    at, calendars = (
        first.scheduled_utc - timedelta(hours=1),
        (*CALENDARS, (since, newer)),
    )
    assert fields.event_point(CALENDARS, at)["state"] == "NO"
    assert fields.event_point(calendars, at)["state"] == "YES"
    before = ((first.scheduled_utc, newer),)
    assert fields.event_point((*CALENDARS, *before), at)["state"] == "NO"


@pytest.mark.parametrize("rate", ["0.00005", "-0.00005"])
def test_one_more_close_beside_the_turning_price_keeps_or_turns_the_direction(
    rate: str,
) -> None:
    """Replayed with the study's own rule: one more daily close (SYNTHETIC) just on
    each side of the turning price."""
    closes = dict(
        vt_made.coins(vt_made.START + 10 * DAY_MS, [(10**15, rate)])[
            "BTCUSDT"
        ].daily_closes
    )
    last = max(closes)
    now = vt_record.vt.signals(closes)[last + DAY_MS]
    assert now.ema_fast is not None and now.ema_slow is not None
    found = fields.averages(at_day(0), closes[last], now.ema_fast, now.ema_slow)
    price = D(found["turning_price"])
    held = now.direction(vt_record.RULE)
    assert held == (1 if D(rate) > 0 else -1)
    assert found["turns_when_close_is"] == ("below" if held == 1 else "above")
    for side in (1, -1):
        more = closes | {last + DAY_MS: price * (1 + side * D("0.00001"))}
        then = vt_record.vt.signals(more)[last + 2 * DAY_MS]
        assert then.direction(vt_record.RULE) == side


def test_no_price_above_zero_can_turn_averages_that_are_far_apart() -> None:
    found = fields.averages(at_day(0), D(100), D(100), D(50))
    assert found["turning_price"] is None and found["turns_when_close_is"] is None
    assert fields.turning_price(D(49_500), D(49_000), 20, 50) == pytest.approx(
        D(40_925)
    )


# ---- VT-EMA --------------------------------------------------------------------------------


def turning(days: int) -> dict[str, vt_record.CoinData]:
    """SYNTHETIC: up, then down from day 3, then up again from day 25."""
    start = vt_made.START
    return vt_made.coins(
        start + days * DAY_MS,
        [
            (start + 3 * DAY_MS, "0.0002"),
            (start + 25 * DAY_MS, "-0.0004"),
            (10**15, "0.0006"),
        ],
    )


def test_finished_positions_and_the_open_one_add_up_to_the_coins_result() -> None:
    days = 45
    coins, end = turning(days), vt_made.START + days * DAY_MS
    record = vt_made.answer(coins, days)
    found = fields.finished_positions(coins, vt_made.margins(), end, False)
    closed = fields.finished_positions(coins, vt_made.margins(), end, True)
    assert record["status"] == "RECORDING"
    assert sum(len(v) for v in found.values()) == record["book"]["direction_changes"]
    for one in record["coins"]:
        rows, now = found[one["symbol"]], one["at_last_daily_close"]
        assert [r["side"] for r in rows] == ["short", "long"]  # newest first
        assert now["position"] == "long"
        assert rows[0]["closed_at"] == now["entry_date"]
        assert rows[1]["closed_at"] == rows[0]["opened_at"]
        assert rows[1]["opened_at"] == record["start"]
        assert {r["closed_by"] for r in rows} == {"DIRECTION_CHANGE"}
        # Closed at that day's 00:00 open, with the slippage of the side it left by.
        for row in rows:
            at = rec._parse(row["closed_at"])
            bar = next(b for b in coins[one["symbol"]].klines if b.open_ms == at)
            slip = 1 - (1 if row["side"] == "long" else -1) * D("0.0003")
            assert near(row["exit_price"], bar.open * slip)
        # With the open one closed at the last close: the coin's whole result.
        parts = [D(r["result_usdt"]) for r in closed[one["symbol"]]]
        assert len(parts) == 3
        total = D(one["result_since_start_usdt"])
        assert abs(sum(parts) - total) <= D("0.02")


def test_a_stopped_record_closes_the_last_position_too() -> None:
    days = 20
    coins, end = turning(days), vt_made.START + days * DAY_MS
    total = vt_record.replay(coins, vt_made.margins(), end).ledger.pnl
    found = fields.finished_positions(coins, vt_made.margins(), end, True)
    for symbol, made in found.items():
        assert made[0]["closed_by"] == "RECORD_STOPPED"
        assert made[0]["closed_at"] == vt_record.iso(end)
        parts = sum(D(r["result_usdt"]) for r in made)
        assert abs(parts - total[symbol]) <= D("0.005") * len(made)


def test_the_vt_page_is_of_the_newest_close_and_says_when_it_is_not_in() -> None:
    days = 10
    coins = vt_made.coins(vt_made.START + days * DAY_MS, vt_made.UP)
    now = vt_made.at_day(days)
    record = vt_made.answer(coins, days)
    page = vt_api._with_pages(record, coins, vt_made.margins(), now)["coins"][0]["page"]
    assert page["problem"] is None
    assert page["close_at"] == record["computed_through"]
    assert page["next_reset_at"] == "2027-01-11T00:00:00Z"
    assert page["costs"] == {
        "in_percent": "0.08",
        "out_percent": "0.08",
        "round_trip_percent": "0.16",
        "funding_included": False,
    }
    part, yearly = D(page["part_of_account_percent"]), page["yearly_volatility_percent"]
    assert part == min(D(50), D(500) / D(yearly)).quantize(D("0.01")) or part == 50
    assert page["finished_positions"] == []
    late = vt_api._page("BTCUSDT", coins, None, now + timedelta(days=1))
    assert late["problem"] == "The newest daily close is not in yet."
    assert late["ema20"] is None and late["turning_price"] is None


# ---- gold ----------------------------------------------------------------------------------


def test_result_and_funding_of_an_open_gold_signal_are_the_records_own_replay() -> None:
    """SYNTHETIC: falling, then rising daily closes, flat marks, one settlement a day."""
    made, price = [], D(4000)
    for i, candle in enumerate(flat(140)):
        price += D(-10) if i < 80 else D(30)
        made.append(replace(candle, open=price, high=price, low=price, close=price))
    candles = tuple(made)
    buys = gold_rule.STRATEGY.signals(candles).enter_long
    at = next(i for i, buy in enumerate(buys) if buy)
    closed = candles[at].open_time + timedelta(days=1)
    hours = [candles[0].open_time + timedelta(hours=h) for h in range(140 * 24)]
    marks = {h: gold_rule.Mark(D(4000), D(4000)) for h in hours}
    rates = {h: D("0.0001") for h in hours if h.hour == 8}
    held = len(candles) - at - 1
    found = gold_signal_page.so_far(candles, marks, rates, closed)
    assert found is not None
    result, paid = found
    entry = candles[at + 1].open * (1 + gold_rule.SLIPPAGE)
    expected = -held * D("0.01") * D(4000) * (1 - gold_rule.FEE) / entry
    assert abs(paid - expected) < D("0.000001")
    # Counted again: bought at the next open, sold at the last close, both costs, funding.
    fee, slip = 1 - gold_rule.FEE, 1 - gold_rule.SLIPPAGE
    sold = candles[-1].close * slip * fee * fee / entry
    assert abs(result - ((sold - 1) * 100 + expected)) < D("0.000001")
    # No closed day yet, and a signal that is not the rule's: not known.
    first = candles[: at + 1]
    assert gold_signal_page.so_far(first, marks, rates, closed) is None
    before = closed - timedelta(days=1)
    assert gold_signal_page.so_far(candles, marks, rates, before) is None


def test_gold_without_files_still_has_its_costs_and_says_why(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from trading_platform_api.futures_api import ROOT_ENV

    item = {
        "signal_id": "x",
        "candle_close_time": "2026-12-20T00:00:00Z",
        "outcome": None,
        "side": "LONG",
    }
    monkeypatch.setenv(ROOT_ENV, str(tmp_path))
    (row,) = gold_signal_page.with_pages([item], datetime(2026, 12, 30, tzinfo=UTC))
    assert row["page"]["problem"] == "Gold's daily candles cannot be read now."
    assert row["page"]["ema20"] is None
    assert row["page"]["funding_while_open_percent"] is None
    assert row["page"]["result_so_far_percent"] is None
    assert row["page"]["costs"]["round_trip_percent"] == "0.2"
    assert {k: v for k, v in row.items() if k != "page"} == item


@pytest.mark.parametrize("apart", [8, 4])
@pytest.mark.parametrize("late", [False, True])
def test_golds_result_is_not_known_while_the_last_funding_is_not_in(
    monkeypatch: pytest.MonkeyPatch, late: bool, apart: int
) -> None:
    """SYNTHETIC closes and rates in place of the stored files, settled every 8 or 4
    hours as the file says."""
    made, price = [], D(4000)
    for i, candle in enumerate(flat(140)):
        price += D(-10) if i < 80 else D(30)
        made.append(replace(candle, open=price, high=price, low=price, close=price))
    candles = tuple(made)
    buys = gold_rule.STRATEGY.signals(candles).enter_long
    at = next(i for i, buy in enumerate(buys) if buy)
    since = (candles[at].open_time + timedelta(days=1)).isoformat()
    hours = [candles[0].open_time + timedelta(hours=h) for h in range(140 * 24)]
    rates = {h: D("0.0001") for h in hours if h.hour % apart == 0}
    if late:
        rates.pop(max(rates))
    marks = {h: gold_rule.Mark(D(4000), D(4000)) for h in hours}
    for name, value in (
        ("candles_from", candles),
        ("marks_from", marks),
        ("settlements_from", rates),
    ):
        monkeypatch.setattr(gold_rule, name, lambda _, value=value: value)
    monkeypatch.setattr(
        "trading_platform_api.futures_api.load_dataset",
        lambda *_: SimpleNamespace(interval=f"{apart}h"),
    )
    end = candles[-1].open_time + timedelta(days=1, hours=1)
    page, held = gold_signal_page._work_out(Path("."), end, (since,))
    assert page["problem"] is None and page["last_close"] is not None
    assert (set(held) == set()) if late else (set(held) == {since})
    if not late:
        result, funding = held[since]
        assert D(result) > 0 > D(funding)
