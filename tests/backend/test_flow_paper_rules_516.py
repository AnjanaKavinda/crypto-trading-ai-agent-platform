"""``order-flow-paper-v1``: patterns, flags, entries, both stops and ends.

SYNTHETIC data only. The figures expected here were worked out by hand from the
approved text (#516, issuecomment-8229277993, third issue).
"""

from __future__ import annotations

import json
from collections.abc import Callable
from decimal import Decimal
from typing import Any

import pytest
from flow_paper_made_up import (
    END,
    HIGH,
    LEAD,
    LOW,
    MID,
    RULES,
    START,
    Market,
    at,
    levels,
    market,
    raw,
)
from trading_platform_api.research import flow_paper_rules as rules
from trading_platform_api.research import flow_paper_trades as trades
from trading_platform_api.research.flow_paper_book import View
from trading_platform_api.research.flow_paper_engine import (
    Engine,
    OrderError,
    Settings,
)
from trading_platform_api.research.flow_paper_events import (
    DAY,
    FOUR_HOURS,
    MINUTE,
    BtcClose,
    Candle4h,
    Change,
    Clock,
    FilledMinute,
    Funding,
    Gap,
    OrderRules,
    Picture,
    Trade,
)
from trading_platform_api.research.flow_paper_feed import Feed, with_candles

D = Decimal

# The calm minutes have a range of 20, so A = 20 and a quarter of it is 5; their
# selling is 1.0 to 1.9, so the 90th percentile of 1,440 of them is 1.8.


def failed_break(m: Market, sell: Any = "5") -> None:
    m.bar(90005, 89880, 89890, sell="3")
    m.bar(89899, 89875, 89895, sell=sell)
    m.bar(89950, 89885, 89940)


def break_that_holds(m: Market, sell: Any = "5") -> None:
    m.bar(90005, 89880, 89890, sell=sell)
    m.bar(89899, 89870, 89880)
    m.bar(89890, 89860, 89870)


def mirrored(m: Market, high: int, low: int, close: int, **more: Any) -> None:
    m.bar(180000 - low, 180000 - high, 180000 - close, **more)


def signals(m: Market) -> list[tuple[str, str, str]]:
    return [(f["strategy"], f["side"], f["flag"]) for f in m.kind("signal")]


# ---- OF1 -----------------------------------------------------------------------


def test_failed_break_of_the_low() -> None:
    m = market()
    m.calm(100)
    failed_break(m)
    (signal,) = m.kind("signal")
    assert signal["id"] == "OF1-BTCUSDT-buy-20270210T0143Z"
    assert signal["event"] == "OF1-BTCUSDT-buy-2027-02-10"
    assert signal["d"] == signal["at"] == START + 103 * MINUTE
    assert signal["flag"] == "yes" and signal["first_stop"] == "89874.9"
    (part,) = signal["parts"]
    assert (part["value"], part["limit"], part["known"]) == ("5", "1.8", 1440)
    assert signal["pattern"]["average_range"] == "20"
    assert signal["trend_4h"] == "with" and signal["btc_28d"] == "up"
    assert not signal["his_hours"] and not signal["provisional"]


def test_failed_break_of_the_high_is_the_mirror() -> None:
    m = market(up=False)
    m.calm(100)
    mirrored(m, 90005, 89880, 89890, buy="3")
    mirrored(m, 89899, 89875, 89895, buy="5")
    mirrored(m, 89950, 89885, 89940)
    (signal,) = m.kind("signal")
    assert (signal["strategy"], signal["side"], signal["flag"]) == (
        "OF1",
        "sell",
        "yes",
    )
    assert signal["first_stop"] == "90125.1" and signal["trend_4h"] == "with"


@pytest.mark.parametrize(
    ("bars", "found"),
    [
        # m only touches the level: one tick below it is needed
        (((90005, 89900, 89905), (89899, 89875, 89895), (89950, 89885, 89940)), []),
        (
            ((90005, 89899.9, 89899.9), (89899, 89895, 89895), (89950, 89885, 89940)),
            "OF1",
        ),
        # m closes on the level: the breach is used up, nothing follows
        (((90005, 89880, 89900), (89899, 89880, 89890), (89950, 89885, 89940)), []),
        # m+1 goes a quarter of A below X, and a tick more
        (((90005, 89880, 89890), (89899, 89875, 89900), (89950, 89885, 89940)), "OF1"),
        (((90005, 89880, 89890), (89899, 89874.9, 89895), (89950, 89885, 89940)), []),
        # m+1 closes above the level
        (((90005, 89880, 89890), (89901, 89880, 89900.1), (89950, 89885, 89940)), []),
        # m+2 may go lower than both, but must close above the level and m+1's high
        (
            ((90005, 89880, 89890), (89899, 89880, 89895), (89950, 89800, 89900.1)),
            "OF1",
        ),
        (((90005, 89880, 89890), (89899, 89880, 89895), (89950, 89800, 89900)), []),
        (((90005, 89880, 89890), (89920, 89880, 89895), (89950, 89885, 89920)), []),
        # neither OF1 nor OF3: m+2 closes under the level but not under m's close
        (((90005, 89880, 89890), (89899, 89880, 89895), (89899, 89885, 89890)), []),
        (((90005, 89880, 89890), (89899, 89880, 89895), (89899, 89885, 89889)), "OF3"),
        # OF3 needs m+1's close below the level, OF1 does not
        (((90005, 89880, 89890), (89900, 89880, 89900), (89899, 89885, 89889)), []),
        # OF3 has no limit on how far m+1 goes
        (((90005, 89880, 89890), (89899, 89700, 89720), (89750, 89700, 89710)), "OF3"),
    ],
)
def test_the_edges_of_a_break(bars: Any, found: Any) -> None:
    m = market()
    m.calm(70)
    for bar in bars:
        m.bar(*bar)
    assert [s[0] for s in signals(m)] == ([found] if found else [])


def test_the_first_breach_is_used_up_once_also_at_night() -> None:
    m = market()
    m.calm(10)
    m.bar(90005, 89880, 89950)  # through the level, closes above it
    m.calm(100)
    failed_break(m)
    assert not m.kind("signal")
    m.calm(int((START + DAY - m.now) / MINUTE))
    # the next day has its own level: today's low, 89,875
    m.calm(30)
    m.bar(90005, 89860, 89870)
    m.bar(89874, 89860, 89874)
    m.bar(89950, 89865, 89940)
    (signal,) = m.kind("signal")
    assert signal["pattern"]["level"] == "89875"


def test_a_break_across_midnight_keeps_its_own_level() -> None:
    m = market()
    m.calm(1438)
    failed_break(m)
    (signal,) = m.kind("signal")
    assert signal["pattern"]["level"] == "89900"
    assert (
        signal["event"].endswith("2027-02-10") and signal["d"] == START + DAY + MINUTE
    )


def test_a_lost_minute_hides_the_first_breach_of_that_day_only() -> None:
    m = market()
    m.calm(10)
    m.trade(5, 90000)
    m.give(Gap("trades", m.now + 5000, m.now + 9000, "LOST"))
    m.trade(10, 90000)
    m.end()
    m.calm(100)
    failed_break(m)
    assert not m.kind("signal")
    # and the next day has no level at all, because this one is not whole
    m.calm(int((START + DAY - m.now) / MINUTE) + 60)
    failed_break(m)
    assert not m.kind("signal")
    # two days later everything is there again
    m.calm(int((START + 2 * DAY - m.now) / MINUTE) + 60)
    m.bar(90005, 89860, 89870)
    m.bar(89874, 89860, 89874)
    m.bar(89950, 89865, 89940)
    assert [s[:2] for s in signals(m)] == [("OF1", "buy")]


def test_missing_minutes_of_the_pattern_and_of_a_are_listed() -> None:
    m = market()
    m.calm(100)
    m.bar(90005, 89880, 89890)
    m.trade(5, 89890)
    m.give(Gap("trades", m.now + 5000, m.now + 9000, "LOST"))
    m.trade(10, 89890)
    m.end()
    assert [(f["strategy"], f["side"]) for f in m.kind("lost")] == [
        ("OF1", "buy"),
        ("OF3", "sell"),
    ]


def test_a_quiet_minute_ends_a_pattern_and_is_no_data_gap() -> None:
    m = market()
    m.calm(100)
    m.bar(90005, 89880, 89890)
    m.fresh(m.now + 59_000)
    m.end()  # no trade at all, and the numbers go on
    m.bar(89950, 89885, 89940)
    assert not m.kind("signal") and not m.kind("lost")
    assert m.engine.rules.minutes[-2].state == rules.QUIET
    assert m.engine.rules.minutes[-2].selling == 0


# ---- heavy and thin -------------------------------------------------------------


def lose(m: Market, minutes: int) -> None:
    """Whole minutes without trades that nobody received."""
    m.trade(0, MID)
    m.give(Gap("trades", m.now, m.now + minutes * MINUTE - 1, "LOST"))
    for _ in range(minutes):
        m.fresh(m.now + 59_900)
        m.end()


@pytest.mark.parametrize(("lost", "flag"), [(144, "yes"), (145, "not known")])
def test_1296_known_minutes_are_needed(lost: int, flag: str) -> None:
    """The lost ones lie on the day before, whose range must be whole for the
    level; so the level is given by hand here."""
    m = market()
    ring = m.engine.rules.minutes
    m.calm(100)
    for minute in [one for one in ring if one.start >= LEAD][200 : 200 + lost]:
        minute.state, minute.selling, minute.buying = rules.LOST, None, None
    failed_break(m)
    assert signals(m) == [("OF1", "buy", flag)]


def test_heavy_is_at_or_above_the_limit_and_measured_before_m() -> None:
    for sell, flag in (("1.8", "yes"), ("1.7999", "no")):
        m = market()
        m.calm(100)
        # m itself sells far more, and must not enter its own reference
        m.bar(90005, 89880, 89890, sell="500")
        m.bar(89899, 89875, 89895, sell=sell)
        m.bar(89950, 89885, 89940)
        assert signals(m) == [("OF1", "buy", flag)]


def test_the_rank_is_the_ceiling_and_a_limit_of_zero_is_never_heavy() -> None:
    values = [D(k) for k in range(1, 1298)]
    assert rules.heavy_limit(values) == 1168  # 0.9 x 1,297 = 1,167.3
    assert rules.heavy_limit(values[:1296]) == 1167  # 1,166.4
    assert rules.heavy_limit(values[:1295]) is None
    assert rules.heavy("x", D(5), D(0), 1296).state == "no"


def test_break_that_holds_needs_both_parts_and_keeps_them_apart() -> None:
    def run(sell: str, change: Callable[[Market], None]) -> dict[str, Any]:
        m = market()
        m.calm(100)
        m.bar(90005, 89880, 89890, sell=sell)
        m.bar(89899, 89870, 89880)
        change(m)
        m.bar(89890, 89860, 89870)
        return m.kind("signal")[0]

    def thinner(m: Market) -> None:
        m.book(m.now + 1000, D(90000), "0.9")

    def same(m: Market) -> None:
        pass

    def states(fact: dict[str, Any]) -> list[str]:
        return [part["state"] for part in fact["parts"]] + [fact["flag"]]

    both = run("5", thinner)
    assert states(both) == ["yes", "yes", "yes"]
    # bids from 89,999.9 down to 89,909.9001, half a USDT apart: 180 levels
    assert (both["parts"][1]["value"], both["parts"][1]["limit"]) == ("162", "180")
    assert both["side"] == "sell" and both["first_stop"] == "90005.1"
    assert states(run("5", same)) == ["yes", "no", "no"]  # equal is not thinner
    assert states(run("1", thinner)) == ["no", "yes", "no"]

    def cut(m: Market) -> None:
        m.give(Gap("book", m.now, m.now + 100, "CUT"))

    unknown = run("5", cut)
    assert states(unknown) == ["yes", "not known", "not known"]
    assert unknown["parts"][1]["reason"] == "NO_BOOK"


def test_the_book_is_too_old_after_5_seconds() -> None:
    for before, state in ((5000, "no"), (5001, "not known")):
        m = market()
        m.calm(100)
        m.bar(90005, 89880, 89890)
        m.bar(89899, 89870, 89880)
        m.trade(5, 89860, 1, sell=True)
        m.trade(6, 89870)
        m.fresh(m.now + 60_000 - before)
        m.end()
        assert m.kind("signal")[0]["parts"][1]["state"] == state


@pytest.mark.parametrize(("before", "state"), [(5000, "no"), (5001, "not known")])
def test_a_break_seen_after_d_leaves_the_last_state_its_5_seconds(
    before: int, state: str
) -> None:
    """The live program does not know at D that the book has just broken; the daily
    check, which has the whole file, must give the same answer."""
    m = market()
    m.calm(100)
    m.bar(90005, 89880, 89890)
    m.bar(89899, 89870, 89880)
    m.engine = Engine.load(m.engine.save())
    messages = [
        Trade(m.number + 1, 1, 1, D(89860), D(1), m.now + 5000, True),
        Trade(m.number + 2, 2, 2, D(89870), D(1), m.now + 6000, False),
        Change(
            m.change_id + 1,
            m.change_id + 1,
            m.change_id,
            m.now + 60_000 - before,
            (),
            (),
        ),
        Trade(m.number + 3, 3, 3, D(89870), D(1), m.now + 60_100, False),
        Change(
            m.change_id + 9, m.change_id + 9, m.change_id + 8, m.now + 60_200, (), ()
        ),
        Trade(m.number + 4, 4, 4, D(89870), D(1), m.now + 70_000, False),
        Change(
            m.change_id + 10, m.change_id + 10, m.change_id + 9, m.now + 70_000, (), ()
        ),
    ]
    found = []
    for patience in (None, 5000):
        engine = Engine.load(m.engine.save())
        feed = Feed("BTCUSDT", patience_ms=patience, resume=engine.resume())
        facts = []
        for message in messages:
            for event in feed.message(*raw(message)):
                facts += engine.take(event)
        assert engine.book.current is None  # and from the break on nothing is known
        found.append([f for f in facts if f["kind"] == "signal"])
    assert found[0] == found[1]
    assert found[0][0]["parts"][1]["state"] == state


def test_a_picture_that_is_not_newer_changes_nothing() -> None:
    m = market()
    m.calm(3)
    m.book(m.now + 1000)
    held, newest = m.engine.book.current, m.change_id
    assert held is not None and held.seq.snapshot_id == newest
    far = levels(D(50000), True), levels(D(50001), False)
    for number in (newest - 1, newest):
        m.give(Picture(number, m.now + 1000, *far))
        assert m.engine.book.current is held and m.engine.book.pending is None
    m.give(Picture(newest + 5, m.now + 1000, *far))  # waits for the changes up to it
    waits = m.engine.book.pending
    assert waits is not None
    m.give(Picture(newest + 4, m.now + 1000, *far))
    assert m.engine.book.pending is waits


def test_the_band_must_be_known_to_its_far_edge() -> None:
    m = market()
    m.calm(100)
    m.bar(90005, 89880, 89890)
    m.bar(89899, 89870, 89880)
    replay = m.engine.book.current
    assert replay is not None
    # the far edge is 89,999.9 x 0.999 = 89,909.9001
    replay.lo = int(D("89909.9002") * 10**8)
    m.bar(89890, 89860, 89870)
    part = m.kind("signal")[0]["parts"][1]
    assert part["state"] == "not known" and "BAND" in part["reason"]


# ---- the clock ------------------------------------------------------------------


def test_a_trade_at_exactly_d_belongs_to_the_next_minute() -> None:
    m = market()
    m.calm(100)
    m.bar(90005, 89880, 89890)
    m.bar(89899, 89875, 89895, sell="5")
    m.trade(3, 89885, 1, sell=True)
    m.trade(59.999, 89940)
    m.fresh(m.now + 59_999)
    m.end()
    m.trade(0, 89000)  # stamped D
    (signal,) = m.kind("signal")
    assert signal["pattern"]["low_m2"] == "89885"
    assert {f["state"] for f in m.kind("entry")} == {"stop touched"}


def test_events_out_of_order_are_refused() -> None:
    m = market()
    m.trade(5, MID)
    with pytest.raises(OrderError):
        m.engine.take(Trade(m.number, 1, 1, MID, D(1), m.now + 6000, True))
    with pytest.raises(OrderError):
        m.engine.take(Trade(m.number + 1, 1, 1, MID, D(1), m.now + 4000, True))
    with pytest.raises(OrderError):
        m.engine.take(Trade(m.number + 1, 1, 1, MID, D(1), m.now + MINUTE, True))
    with pytest.raises(OrderError):
        m.engine.take(Clock(m.now + 2 * MINUTE))


# ---- OF2 -----------------------------------------------------------------------

# The lead-in's swing: B 80,995 and H 90,100 (the lead-in day's top), so the rise is
# 9,105 and the zone 82,032.97 to 83,680.975.


def pullback(m: Market, wait: int = 20, sell_a: Any = "5", sell_b: Any = "5") -> None:
    m.calm(100, D(83700))
    m.bar(83600, 83000, 83100, sell=sell_a)
    m.calm(wait - 1, D(83200))
    m.bar(83180, 83050, 83100, sell=sell_b)


def deep(up: bool = True) -> Market:
    """The way down to the zone; the 4h candles of the day stay the lead-in's."""
    return market(up)


def test_second_test_in_the_zone() -> None:
    m = deep()
    pullback(m)
    m.bar(83300, 83090, 83200)
    (signal,) = [s for s in m.kind("signal") if s["strategy"] == "OF2"]
    assert signal["side"] == "buy" and signal["flag"] == "yes"
    assert [part["name"] for part in signal["parts"]] == ["heavy_a", "heavy_b"]
    assert signal["first_stop"] == "82999.9"
    assert signal["pattern"]["swing_top"] == "90100"
    assert signal["pattern"]["zone_low"] == "82032.97"
    assert signal["pattern"]["zone_high"] == "83680.975"
    assert signal["event"] == "OF2-BTCUSDT-buy-20270210T0140Z"
    assert signal["d"] == START + 122 * MINUTE


@pytest.mark.parametrize(("wait", "found"), [(14, 0), (15, 1), (240, 1), (241, 0)])
def test_the_second_test_comes_15_to_240_minutes_after(wait: int, found: int) -> None:
    m = market()
    m.calm(10, D(83700))
    # a at 01:10, so that b and its turn lie before the next 4h candle matters
    m.calm(60, D(83700))
    m.bar(83600, 83000, 83100)
    m.calm(wait - 1, D(83200))
    m.bar(83180, 83050, 83100)
    m.bar(83300, 83090, 83200)
    # the 4h candle of 04:00 holds the fall, but the trend stays up
    assert len([s for s in signals(m) if s[0] == "OF2"]) == found


@pytest.mark.parametrize(
    ("low_b", "turn", "found"),
    [
        ((83180, 83000, 83100), (83300, 83090, 83200), 0),  # not higher than a
        ((83180, 83000.1, 83100), (83300, 83090, 83200), 1),
        ((83180, 83050, 83100), (83300, 83090, 83180), 0),  # closes on b's high
        ((83180, 83050, 83100), (83300, 83090, 83180.1), 1),
        ((83180, 83050, 83100), (83300, 82999.9, 83200), 0),  # under a while turning
        ((83180, 83050, 83100), (90100.1, 83090, 83200), 0),  # over H while turning
        ((83180, 83050, 83100), (90100, 83090, 83200), 1),  # on H is not over it
    ],
)
def test_the_edges_of_the_second_test(low_b: Any, turn: Any, found: int) -> None:
    m = market()
    m.calm(100, D(83700))
    m.bar(83600, 83000, 83100)
    m.calm(19, D(83200))
    m.bar(*low_b)
    m.bar(*turn)
    assert len([s for s in signals(m) if s[0] == "OF2"]) == found


def test_a_failed_turn_can_itself_be_the_second_test() -> None:
    m = market()
    pullback(m)
    m.bar(83170, 83040, 83060)  # no turn, and lower than b: a new b
    m.bar(83300, 83090, 83200)
    (signal,) = m.kind("signal")
    assert signal["pattern"]["minute_b"] == "20270210T0201Z"


def test_a_lower_low_starts_a_new_first_test_by_its_own_rules() -> None:
    m = market()
    pullback(m)
    m.bar(83170, 82900, 83000)  # ends the old one and is the new one
    test = m.engine.rules.tests[1]
    assert test.a == START + 121 * MINUTE and test.low == 82900
    m.calm(16, D(83100))
    m.bar(83080, 82950, 83000)
    m.bar(83200, 82990, 83100)
    assert m.kind("signal")[0]["pattern"]["minute_a"] == "20270210T0201Z"


def test_equal_low_keeps_the_first_test_and_a_gap_ends_it() -> None:
    m = market()
    pullback(m)
    m.bar(83170, 83000, 83100)
    assert m.engine.rules.tests[1].a == START + 100 * MINUTE
    m.trade(5, 83100)
    m.give(Gap("trades", m.now + 5000, m.now + 6000, "LOST"))
    m.end()
    assert 1 not in m.engine.rules.tests
    assert m.kind("lost")[0]["strategy"] == "OF2"


def test_the_first_signal_starts_240_minutes_of_rest_whatever_the_flag() -> None:
    m = market()
    pullback(m, sell_a="0.5")
    m.bar(83300, 83090, 83200)
    assert signals(m) == [("OF2", "buy", "no")]
    d = m.now
    assert m.engine.rules.rest_until[1] == d + 240 * MINUTE
    # a new lowest low in the zone one minute before the rest ends, and one at its end
    m.calm(239, D(83200))
    m.bar(83000, 82900, 82950)
    assert 1 not in m.engine.rules.tests
    m.bar(82950, 82800, 82900)
    assert m.engine.rules.tests[1].a == d + 240 * MINUTE


def test_the_mirrored_pullback() -> None:
    m = market(up=False)

    def flip(value: float) -> Decimal:
        return 180000 - D(str(value))

    m.calm(100, flip(83700))
    m.bar(flip(83000), flip(83600), flip(83100), buy="5")
    m.calm(19, flip(83200))
    m.bar(flip(83050), flip(83180), flip(83100), buy="1")
    m.bar(flip(83090), flip(83300), flip(83200))
    (signal,) = m.kind("signal")
    assert (signal["strategy"], signal["side"], signal["flag"]) == ("OF2", "sell", "no")
    assert signal["first_stop"] == "97000.1"
    assert signal["pattern"]["swing_top"] == "89900"


def test_no_trend_no_rise_no_first_test() -> None:
    m = market(up=False)
    pullback(m)
    m.bar(83300, 83090, 83200)
    assert not [s for s in signals(m) if s[1] == "buy"]
    candles = rules.Candles()
    for k in range(60):
        candles.offer(rules.Candle(k * FOUR_HOURS, D(101), D(99), D(100), True))
    assert candles.trend(60 * FOUR_HOURS) == 0
    assert candles.rise(rules.Frame(1), 60 * FOUR_HOURS) is None


def test_the_rise_uses_the_earliest_top_and_only_lows_before_it() -> None:
    candles = rules.Candles()
    for k in range(60):
        high, low = D(100), D(99)
        if k in (30, 40):
            high = D(110)
        if k == 25:
            low = D("105.6")  # above: the lowest before the top stays 99
        if k == 45:
            low = D(50)  # after the top: not used
        candles.offer(rules.Candle(k * FOUR_HOURS, high, low, D(100), True))
    frame = rules.Frame(1)
    assert candles.rise(frame, 60 * FOUR_HOURS) == (110, 99)
    assert candles.rise(frame, 60 * FOUR_HOURS + 5) == (110, 99)
    assert candles.rise(frame, 61 * FOUR_HOURS) is None  # one candle is missing


def test_a_4h_candle_with_a_lost_minute_waits_for_the_exchanges_own() -> None:
    m = market()
    m.calm(5)
    lose(m, 1)
    m.calm(300)
    candles = m.engine.rules.candles
    assert candles.trend(m.now) is None
    assert m.engine.wanted(m.now)["candles_4h"] == [START]
    m.give(Candle4h(START, D(90010), D(89990), D(90000)))
    assert candles.trend(m.now) == 1 and candles.last[-1].public


def test_a_turn_at_a_4h_boundary_uses_the_public_candle_if_a_minute_is_lost() -> None:
    def run(lost: bool, *given: str) -> Market:
        m = market()
        m.calm(5, D(83700))
        if lost:
            lose(m, 1)
        else:
            m.calm(1, D(83700))
        m.calm(212, D(83700))
        m.bar(83600, 83000, 83100, sell="5")
        m.calm(19, D(83200))
        m.bar(83180, 83050, 83100, sell="5")
        for close in given:
            m.give(Candle4h(START, D(83710), D(83000), D(close)))
        assert m.engine.rules.candles.trend(START + 239 * MINUTE) == 1  # not used yet
        m.engine = Engine.load(m.engine.save())
        m.bar(83300, 83090, 83200)
        assert m.now == START + FOUR_HOURS
        return m

    own = run(False)
    (signal,) = [s for s in own.kind("signal") if s["strategy"] == "OF2"]
    assert signal["d"] == START + FOUR_HOURS and signal["trend_4h"] == "with"
    (repaired,) = [s for s in run(True, "83200").kind("signal")]
    assert repaired["trend_4h"] == "with" and repaired["id"] == signal["id"]
    assert not run(True).kind("signal")  # nothing is guessed without it
    # our own candle wins if it is whole
    both = run(False, "1")
    assert both.facts == own.facts
    last = both.engine.rules.candles.last[-1]
    assert (last.close, last.public) == (D(83200), False)
    assert not both.engine.rules.spare


def test_a_first_test_uses_candles_done_by_its_start_a_turn_those_done_by_d() -> None:
    m = market()
    m.calm(239, D(83700))
    m.bar(83600, 83000, 83100)  # 03:59; the candle ending with it is not used
    assert m.engine.rules.tests[1].a == START + 239 * MINUTE
    m.calm(19, D(83200))
    m.bar(83180, 83050, 83100)
    m.engine.rules.candles.fast.value = D(1)  # the trend is over
    m.bar(83300, 83090, 83200)
    assert not [s for s in signals(m) if s[0] == "OF2"]
    assert 1 in m.engine.rules.tests  # and the first test lives on


# ---- the calendar ---------------------------------------------------------------


def month_market(first_minutes: int) -> Market:
    """A record that starts on 28 February; the 1st of March is a closed day."""
    start = at("2027-02-28")
    engine = Engine("BTCUSDT", Settings(start, END))
    m = Market(engine, start - DAY - MINUTE)
    m.give(RULES)
    m.give(Gap("trades", m.now, m.now, "NO_EARLIER_TRADE"))
    m.book(m.now)
    m.calm(601)
    m.bar(HIGH, LOW, MID)
    m.calm(839 + first_minutes)
    return m


def test_the_first_of_the_month_holds_no_pattern_minute_and_no_entry() -> None:
    m = month_market(1437)
    failed_break(m)  # D = 00:00 of the first: no signal
    assert m.now == at("2027-03-01") and not m.facts
    m = month_market(1438)
    failed_break(m)  # m+2 lies on the first
    assert not m.facts
    m = month_market(1435)
    failed_break(m)  # D = 23:58
    assert {f["delay"]: f["state"] for f in m.kind("entry")} == {120: "closed day"}
    m.trade(1, MID)
    m.trade(2, MID)
    m.trade(30, MID)
    m.trade(59, MID)
    m.end()
    m.trade(1, MID)
    assert [f["state"] for f in m.kind("entry")] == [
        "closed day",
        "entered",
        "entered",
        "entered",
    ]


def test_a_breach_on_the_first_gives_nothing_but_the_day_is_a_reference() -> None:
    m = month_market(1440 + 100)
    failed_break(m)
    assert not m.facts
    m.calm(int((at("2027-03-02") - m.now) / MINUTE) + 100)
    m.bar(90005, 89860, 89870)
    m.bar(89874, 89860, 89874)
    m.bar(89950, 89865, 89940)
    assert m.kind("signal")[0]["pattern"]["level"] == "89875"


def test_nothing_is_carried_over_the_start_and_nothing_enters_after_the_end() -> None:
    start = START
    engine = Engine("BTCUSDT", Settings(start, start + DAY))
    m = Market(engine, start - DAY - MINUTE)
    m.give(RULES)
    m.give(Gap("trades", m.now, m.now, "NO_EARLIER_TRADE"))
    m.book(m.now)
    m.calm(601)
    m.bar(HIGH, LOW, MID)
    m.calm(2274)
    failed_break(m)  # D = 23:58, the 120 seconds end at the end
    states = {f["delay"]: f["state"] for f in m.kind("entry")}
    assert states == {120: "after the end"}
    m.calm(1)
    m.bar(89950, 89940, 89945)
    m.calm(3)
    assert len(m.kind("entry")) == 4


# ---- entries ----------------------------------------------------------------------


def waiting() -> Market:
    m = market()
    m.calm(100)
    failed_break(m)
    m.book(m.now + 100, D(89940))
    return m


def entry(m: Market, delay: int) -> dict[str, Any]:
    return next(f for f in m.kind("entry") if f["delay"] == delay)


def test_the_entry_is_the_first_trade_at_or_after_each_delay() -> None:
    m = waiting()
    m.trade(1.999, 89941)
    m.trade(2, 89942)
    m.trade(29.9, 89943)
    m.trade(40, 89944)  # exactly 10 seconds after the 30: still counts
    assert entry(m, 2)["price"] == "89942" and entry(m, 30)["price"] == "89944"
    m.end()
    m.trade(10.001, 89945)  # 60 seconds after D is 0 s of this minute
    assert entry(m, 60)["state"] == "no price"
    m.end()
    m.trade(0, 89946)
    assert entry(m, 120)["entered_at"] == m.now


def test_figures_of_the_text_example() -> None:
    """At 90,000: 0.005 and 0.003 BTC; −4.68 and −4.96 at the stop, +6.11 and
    +7.98 at the target, after costs at 1.5 times."""
    m = waiting()
    m.book(m.now + 1000, D(90000))
    m.trade(2, 90000)
    stops = entry(m, 2)["stops"]
    close, wide = stops["close"], stops["wide"]
    assert (close["stop"], close["target"], close["size"]) == (
        "89280",
        "91440",
        "0.005",
    )
    assert (wide["stop"], wide["target"], wide["size"]) == ("88560", "92880", "0.003")
    assert (close["cost_ratio"], wide["cost_ratio"]) == ("0.2", "0.1")
    assert close["planned_loss"] == "4.67568" and wide["state"] == "open"
    before = m.engine.save()
    m.fresh(m.now + 5000)
    m.trade(5, 89280)
    m.book(m.now + 6000, D(88560))
    m.trade(6, 88560)
    ends = [f for f in m.kind("exit") if f["delay"] == 2]
    assert [f["stop_kind"] for f in ends] == ["close", "wide"]
    assert D(ends[0]["result_1_5x"]) == D("-4.67568")
    assert round(D(ends[1]["result_1_5x"]), 2) == D("-4.96")
    m = Market(Engine.load(before), m.now, m.number - 2, m.change_id - 2)
    m.fresh(m.now + 5000)
    m.trade(5, 93000)
    ends = [f for f in m.kind("exit") if f["delay"] == 2]
    assert [f["price"] for f in ends] == ["91440", "92880"]  # at the target, not better
    assert [round(D(f["result_1_5x"]), 2) for f in ends] == [D("6.11"), D("7.98")]
    assert D(ends[0]["planned_multiple"]) == D(ends[0]["result_1_5x"]) / D("4.67568")


@pytest.mark.parametrize(
    ("price", "state"),
    [
        (D("89874.9"), "stop touched"),
        (D("89875"), "back beyond the level"),
        (D("89899.9"), "back beyond the level"),
        (D("89900"), "entered"),  # on the level is not back beyond it
    ],
)
def test_what_cancels_an_entry(price: Decimal, state: str) -> None:
    m = waiting()
    m.trade(1, price)
    m.trade(2, 89942)
    assert entry(m, 2)["state"] == state


def test_the_entry_trade_itself_can_cancel_and_only_open_delays_fall() -> None:
    m = waiting()
    m.trade(2, 89942)
    m.trade(30, 89800)
    states = [f["state"] for f in m.kind("entry")]
    assert states == ["entered", "stop touched", "stop touched", "stop touched"]


def test_a_gap_before_the_entry_is_missing_data_not_no_price() -> None:
    m = waiting()
    m.trade(1, 89942)
    m.give(Gap("trades", m.now + 1000, m.now + 40_000, "LOST"))
    m.trade(41, 89942)
    assert {f["state"] for f in m.kind("entry")} == {"missing data"}


@pytest.mark.parametrize("until", [-1, 0, 1000, 3000])
def test_trades_lost_across_d_are_missing_data_for_every_delay(until: int) -> None:
    """Found by the PR Reviewer: the signal comes from filled minutes after the gap,
    and its entries must know of the loss. ``until``: its end, in ms after D."""
    m = market()
    m.calm(100)
    m.bar(90005, 89880, 89890)
    m.bar(89899, 89875, 89895, sell=5)
    base, d = m.now, m.now + MINUTE
    m.give(Gap("trades", base + 40_000, d + until, "LOST"))
    n = m.number + 9
    held: list[Any] = [Clock(d)]
    if until < 0:
        held.insert(0, Trade(n, n, n, D(89940), D(1), d + until, True))
    else:
        held.append(Trade(n, n, n, D(89940), D(1), d + until, True))
    held.append(Trade(n + 1, n + 1, n + 1, D(89942), D(1), d + 5000, True))
    candle = FilledMinute(base, D(89950), D(89885), D(89940), D(2), D(1))
    for event in with_candles(held, {base: candle}):
        m.give(event)
    assert len(m.kind("signal")) == 1
    states = {f["delay"]: f["state"] for f in m.kind("entry")}
    if until < 0:  # nothing after D was lost
        assert states == {2: "entered"}
    else:
        assert states == dict.fromkeys((2, 30, 60, 120), "missing data")


def test_a_candle_with_trades_for_a_minute_without_a_gap_is_refused() -> None:
    m = market()
    m.give(FilledMinute(m.now, D(2), D(1), D(1), D(5), D(1)))
    with pytest.raises(OrderError, match="no gap"):
        m.give(Clock(m.now + MINUTE))


@pytest.mark.parametrize(
    ("stop", "state", "same"),
    [
        ("91800", "entered", True),  # exactly 2%
        ("91800.1", "stop too far", False),
        ("91440", "entered", True),  # exactly 1.6%
        ("91439.9", "entered", False),
    ],
)
def test_the_exact_edges_of_the_stop(stop: str, state: str, same: bool) -> None:
    one = trades.Entry("x", "sell", 0, 2, 2000, D(stop), None)
    trade = Trade(1, 1, 1, D(90000), D(1), 2000, True)
    trades.step_entry(one, trade, "NO_BOOK", OrderRules("", *[D("0.1")] * 4))
    assert one.state == state and one.same_trade is same


def test_the_band_holds_both_its_ends() -> None:
    m = market()
    m.calm(1)
    replay = m.engine.book.current
    assert replay is not None
    view = View(replay, 0, 90_000 * 10**8, 90_001 * 10**8)
    replay.bids = {90_000 * 10**8: "1", 89_910 * 10**8: "2", 89_909 * 10**8: "4"}
    assert view.band("bids") == 3


def far(price: Any, second: float = 2) -> dict[str, Any]:
    """An OF3 sell with its own stop at 90,005.1, entered at ``price``."""
    m = market()
    m.calm(100)
    break_that_holds(m)
    m.book(m.now + 100, D(price))
    m.trade(second, price)
    return entry(m, 2)


def test_a_far_stop_up_to_exactly_two_percent() -> None:
    # 90,005.1 / 1.02 = 88,240.29...
    assert far("88240.3")["state"] == "entered"
    assert far("88240.2")["state"] == "stop too far"


def test_same_trade_from_1_6_percent_on() -> None:
    # 90,005.1 / 1.016 = 88,587.69...
    same = far("88587.6")
    assert same["same_trade"] and same["stops"]["close"]["stop"] == "90005.1"
    assert same["stops"]["wide"]["stop"] == "90005.1"
    other = far("88587.7")
    assert not other["same_trade"]
    assert other["stops"]["close"]["stop"] == "90005.1"
    assert other["stops"]["wide"]["stop"] == "90005.2"  # outward to a tick


def test_a_wide_sell_at_exactly_the_cap_is_taken_and_above_it_is_not() -> None:
    fact = far("90000")
    wide = fact["stops"]["wide"]
    assert wide["stop"] == "91440" and D(wide["cost_ratio"]) == D("0.1")
    assert wide["state"] == "open"
    m = waiting()
    m.book(m.now + 1000, D(90030))  # the ask stands 30 above the trade: 3.33 bps
    m.trade(2, 90000)
    stops = entry(m, 2)["stops"]
    assert (
        stops["wide"]["state"] == "over the cap" and stops["close"]["state"] == "open"
    )
    assert len(m.engine.positions) == 1


def test_a_book_that_does_not_hold_the_size_or_is_missing_is_not_priced() -> None:
    m = waiting()
    m.book(m.now + 1000, D(90000), "0.000004")  # 1,000 levels hold 0.004
    m.trade(2, 90000)
    stops = entry(m, 2)["stops"]
    assert (
        stops["close"]["state"] == "not priced"
        and stops["wide"]["state"] == "over the cap"
    )
    m.give(Gap("book", m.now + 3000, m.now + 3000, "CUT"))
    m.trade(30, 90000)
    assert {s["state"] for s in entry(m, 30)["stops"].values()} == {"not priced"}
    assert entry(m, 30)["state"] == "entered"


def test_the_size_pays_for_a_thin_book() -> None:
    m = waiting()
    m.book(m.now + 1000, D(90000), "0.0001")
    m.trade(2, 90000)
    close = entry(m, 2)["stops"]["close"]
    # 0.004 takes 40 levels: on average 9.75 above, under the floor of 3 bps (27)
    assert close["size"] == "0.005" and close["slippage_in"] == "0.0003"
    m = waiting()
    m.book(m.now + 1000, D(90000), "0.00001")
    m.trade(2, 90000)
    close = entry(m, 2)["stops"]["close"]
    # 0.004 takes 400 levels: on average 99.75 above = 0.00110833
    assert close["size"] == "0.004"
    assert close["slippage_in"].startswith("0.001108333")


def test_too_small_for_the_exchange() -> None:
    m = waiting()
    m.give(OrderRules("2027-02-10", D("0.1"), D("0.001"), D("0.001"), D("300")))
    m.trade(2, 90000)
    stops = entry(m, 2)["stops"]
    assert stops["wide"]["state"] == "too small" and stops["close"]["state"] == "open"
    assert entry(m, 2)["order_rules_of"] == "2027-02-10"


# ---- ends ----------------------------------------------------------------------


def opened() -> Market:
    m = waiting()
    m.book(m.now + 1000, D(90000))
    m.trade(2, 90000)
    return m


def close_exit(m: Market) -> dict[str, Any]:
    return next(
        f for f in m.kind("exit") if f["stop_kind"] == "close" and f["delay"] == 2
    )


def test_a_stop_fills_at_the_worse_price_and_a_missing_book_is_assumed() -> None:
    m = opened()
    m.give(Gap("book", m.now + 3000, m.now + 3000, "CUT"))
    m.trade(4, 89200)
    fact = close_exit(m)
    assert fact["price"] == "89200" and fact["reason"] == "stop"
    assert fact["exit_cost_assumed"]
    # gross −4.00; fees 0.0005 x 0.005 x 179,200; slippage 0.0003 on the same
    assert D(fact["gross"]) == -4 and D(fact["fees"]) == D("0.448")
    assert D(fact["slippage"]) == D("0.2688")


def test_an_assumed_exit_costs_what_the_entry_estimated_if_that_is_more() -> None:
    m = opened()
    position = m.engine.positions[0]
    position.rate_out = D("0.0011")
    _, _, slippage, assumed = trades.value(position, D(90000), "NO_BOOK")
    assert assumed and slippage == D("0.005") * 90000 * D("0.0014")


def test_the_time_limit_and_a_tie() -> None:
    m = opened()
    m.end()
    m.calm(12 * 60 - 1)
    assert not m.kind("exit")
    m.trade(1.999, 90000)
    m.trade(2, 90000)  # exactly 12 hours
    assert close_exit(m)["reason"] == "time"
    m = opened()
    m.end()
    m.calm(12 * 60 - 1)
    m.trade(3, 89000)
    assert close_exit(m)["reason"] == "stop"


def test_funding_falls_on_what_was_held_before_its_time() -> None:
    m = opened()
    m.give(Funding(m.now + 2000, D("0.0001"), D(90000)))  # the entry's own moment
    assert not m.kind("payment")
    m.give(Funding(m.now + 2001, D("0.0001"), D(90000)))
    paid = m.kind("payment")
    assert [(p["stop_kind"], p["amount"]) for p in paid] == [
        ("close", "-0.045"),
        ("wide", "-0.027"),
    ]
    m.trade(3, 89280)
    fact = close_exit(m)
    assert D(fact["funding"]) == D("-0.045")
    assert D(fact["result_1_5x"]) == D("-4.67568") - D("0.045")


def test_a_gap_makes_an_open_trade_unresolved() -> None:
    m = opened()
    m.give(Gap("trades", m.now + 2500, m.now + 9000, "LOST"))
    assert len(m.kind("unresolved")) == 2
    m.number += 7
    m.trade(9, 90000)
    rows = [r for r in m.engine.open_trades() if r.get("stop_kind") == "close"]
    assert rows[0]["state"] == "unresolved" and rows[0]["about_1_5x"] is None
    m.fresh(m.now + 9500)
    m.trade(10, 91500)
    assert not m.kind("exit")
    fact = m.kind("exit_if_repaired")[0]
    assert fact["reason"] == "target" and fact["price"] == "91440"
    hole = fact["holes"][0]
    assert hole["before"] - hole["after"] == 8


def test_his_moved_time_limit() -> None:
    m = market()
    m.calm(6 * 60)
    failed_break(m)  # D = 06:03, 12 hours later is 18:05: at night
    m.calm(1)
    m.calm(1)
    m.trade(0, 90000)
    limits = {
        (p.kind, p.limit): p.limit_at for p in m.engine.positions if p.delay == 120
    }
    assert limits[("close", "plain")] == at("2027-02-10", "18:05")
    assert limits[("close", "moved")] == at("2027-02-11", "03:00")
    assert {p.limit for p in m.engine.positions if p.delay != 120} == {"plain"}


def test_live_values_are_about_and_hold_no_price() -> None:
    m = opened()
    row = next(r for r in m.engine.open_trades() if r.get("stop_kind") == "close")
    # at the entry price: only the costs, 1.5 x 0.0016 x 450
    assert D(row["about_1_5x"]) == D("-1.08") and row["place"] == "0.33"
    assert "price" not in row
    assert m.engine.save() == Engine.load(m.engine.save()).save()


# ---- no later event changes an earlier fact ------------------------------------------


def busy() -> Market:
    """A day with all three patterns and trades that run."""
    m = market()
    pullback(m)
    m.bar(83300, 83090, 83200)
    m.calm(30, D(83200))
    m.calm(200)
    m.calm(1440 - 353)
    m.calm(100)
    m.bar(90005, 82990, 82995)
    m.bar(82999, 82985, 82995, sell=5)
    m.bar(83200, 82985, 83150)
    m.calm(60, D(83200))
    return m


def test_a_restart_at_any_moment_changes_nothing() -> None:
    whole = busy()
    assert {s[0] for s in signals(whole)} >= {"OF1", "OF2"}
    start = market()
    engine, facts = start.engine, []
    for number, event in enumerate(whole.events):
        if number % 97 == 0:
            engine = Engine.load(engine.save())
        facts += engine.take(event)
    assert facts == whole.facts
    assert engine.save() == whole.engine.save()


def test_later_events_change_no_earlier_fact() -> None:
    whole = busy()
    moments = sorted({fact["at"] for fact in whole.facts})
    for moment in moments:
        other = market()
        for event in whole.events:
            when = getattr(event, "at", getattr(event, "since", 0))
            if isinstance(event, Trade) and when > moment:
                event = Trade(
                    event.id,
                    event.first,
                    event.last,
                    event.price * 2,
                    event.quantity * 9,
                    event.at,
                    not event.buyer_rested,
                )
            if isinstance(event, Change) and when > moment:
                event = Change(
                    event.first,
                    event.final,
                    event.previous,
                    event.at,
                    (("1", "7"),),
                    event.asks,
                )
            other.give(event)
        before = [f for f in whole.facts if f["at"] <= moment]
        assert other.facts[: len(before)] == before


# ---- the rehearsal --------------------------------------------------------------


def test_the_rehearsal_shows_no_direction_no_price_and_no_trade() -> None:
    saved = json.loads(market().engine.save())
    saved["settings"]["f"][3] = True
    m = Market(Engine.load(json.dumps(saved)), START)
    m.number, m.change_id = 10**6, 10**6
    m.engine.last_trade = None
    m.give(Gap("book", m.now, m.now, "CUT"))
    m.calm(100)
    failed_break(m)
    m.calm(5)
    (fact,) = m.facts
    assert fact["id"] == "OF1-BTCUSDT-20270210T0143Z" and fact["flag"] == "yes"
    words = json.dumps(m.facts)
    assert not any(word in words for word in ("buy", "sell", "stop", "898", "level"))
    assert not m.engine.waiting


# ---- the feed ----------------------------------------------------------------------


def test_raw_messages_give_the_same_facts() -> None:
    whole = busy()
    start = market()
    feed = Feed("BTCUSDT", patience_ms=None, resume=start.engine.resume())
    engine, facts = start.engine, []
    for event in whole.events:
        if isinstance(event, Clock):
            continue
        if isinstance(event, BtcClose):
            engine.take(event)
            continue
        for one in feed.message(*raw(event)):
            facts += engine.take(one)
        for one in feed.message(*raw(event)):  # and a second time
            facts += engine.take(one)
    for one in feed.finish():
        facts += engine.take(one)
    assert facts == whole.facts


def test_the_feed_orders_two_streams_and_names_every_hole() -> None:
    def trade(number: int, moment: int) -> Trade:
        return Trade(number, number, number, D(1), D(1), moment, True)

    def change(number: int, moment: int) -> Change:
        return Change(number, number, number - 1, moment, (), ())

    minute = 27_000_000 * MINUTE
    feed = Feed("BTCUSDT", patience_ms=None)
    out: list[Any] = []
    for event in (
        trade(1, minute + 10),
        trade(2, minute + 100),
        change(1, minute + 100),
        change(2, minute + 200),
        trade(5, minute + 300),
        change(5, minute + 400),
        trade(6, minute + MINUTE),
        change(6, minute + MINUTE + 5),
        trade(7, minute + MINUTE + 9),
    ):
        out += feed.message(*raw(event))
    assert out == [
        Gap("trades", minute + 10, minute + 10, "NO_EARLIER_TRADE"),
        trade(1, minute + 10),
        trade(2, minute + 100),
        Gap("trades", minute + 100, minute + 300, "TRADE_NUMBER_JUMP"),
        change(1, minute + 100),
        change(2, minute + 200),
        trade(5, minute + 300),
        Gap("book", minute + 200, minute + 400, "BOOK_CHAIN_BROKEN"),
        change(5, minute + 400),
        Clock(minute + MINUTE),
        trade(6, minute + MINUTE),
    ]


def test_a_silent_book_holds_the_live_feed_for_five_seconds_only() -> None:
    minute = 27_000_000 * MINUTE
    feed = Feed("BTCUSDT", patience_ms=5000)
    out: list[Any] = []
    for number, second in enumerate((1, 2, 6, 58, 64, 66), start=1):
        event = Trade(number, number, number, D(1), D(1), minute + second * 1000, True)
        out += feed.message(*raw(event))
    assert [e.at for e in out if isinstance(e, Trade)] == [
        minute + s * 1000 for s in (1, 2, 6, 58)
    ]
    assert Clock(minute + MINUTE) in out


def test_filled_minutes_take_the_place_of_lost_ones_and_stay_provisional() -> None:
    m = market()
    m.calm(100)
    held: list[Any] = []
    base = m.now
    held.append(Gap("trades", base - 1000, base + 2 * MINUTE + 5000, "LOST"))
    # one trade did arrive in the last lost minute; it must not count twice
    n = m.number + 50
    held += [Clock(base + MINUTE), Clock(base + 2 * MINUTE)]
    held.append(Trade(n, n, n, D(89000), D(99), base + 2 * MINUTE + 5000, True))
    held.append(Clock(base + 3 * MINUTE))
    candles = {
        base: FilledMinute(base, D(90005), D(89880), D(89890), D(4), D(1)),
        base + MINUTE: FilledMinute(
            base + MINUTE, D(89899), D(89875), D(89895), D(6), D(1)
        ),
        base + 2 * MINUTE: FilledMinute(
            base + 2 * MINUTE, D(89950), D(89885), D(89940), D(2), D(1)
        ),
    }
    m.engine.rules.minutes[-1].close = MID
    for event in with_candles(held, candles):
        m.give(event)
    (signal,) = m.kind("signal")
    assert signal["flag"] == "yes" and signal["provisional"]
    assert signal["parts"][0]["value"] == "5"


def test_what_a_first_start_needs() -> None:
    engine = Engine("ETHUSDT", Settings(START, END))
    now = START + 5 * 60 * MINUTE + 1234
    wanted = engine.wanted(now)
    assert wanted["minutes_from"] == START - DAY
    assert wanted["minutes_to"] == START + 300 * MINUTE
    assert len(wanted["candles_4h"]) == 900
    assert wanted["candles_4h"][-1] == START - DAY - FOUR_HOURS
    assert len(wanted["btc_closes"]) == 29 and wanted["btc_closes"][-1] == "2027-02-09"
