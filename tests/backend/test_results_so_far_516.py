"""The results so far of the common signal card (#516, ``common-signal-card-rules`` and
its addition 1). ALL DATA SYNTHETIC: made-up prices, candles, trades and notes; no result
about any market, and no request leaves the test."""

from __future__ import annotations

import asyncio
import json
from collections import Counter
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from types import SimpleNamespace
from typing import Any

import httpx
import pytest
import test_all_hours_desk_516 as night
import test_order_flow_paper_api_516 as flow
import test_practice_signals_516 as made_up
from test_all_hours_desk_516 import whole
from test_common_card_fields_516 import OPEN_IN_ETH, both, names_in
from test_docker_local import ORIGIN, PROXY_HEADER, client, docker_environment
from test_hand_paper_marks_516 import WEB, Desk, app, later, raw, rows, stack
from test_order_flow_paper_api_516 import place
from trading_platform_api import hand_paper_marks as notes
from trading_platform_api import hidden_coins
from trading_platform_api import open_signals as lists
from trading_platform_api import results_so_far as results
from trading_platform_api.open_signals import Part, Signal
from trading_platform_api.practice_signals import document, rules
from trading_platform_api.practice_signals.engine import SourceError, Throttled
from trading_platform_api.practice_signals.rules import Bar, Event
from trading_platform_api.research import hand_paper_record as rec
from trading_platform_api.research.broad_data import DAY_MS

__all__ = ["app", "both", "docker_environment", "later", "place", "raw", "rows"]
__all__ += ["stack", "whole"]
D = Decimal
M, H = timedelta(minutes=1), timedelta(hours=1)
NINE = datetime(2027, 3, 1, 9, 0, tzinfo=UTC)
URL = "/api/results-so-far"
AFTER, NOT_NOW = hidden_coins.AFTER, hidden_coins.NOT_NOW


class Exchange:
    """SYNTHETIC prices: flat candles at ``price`` but for the ones set by hand."""

    def __init__(self, **prices: str) -> None:
        self.now = prices
        self.odd: dict[tuple[str, datetime], tuple[str, str]] = {}  # low, high
        self.fails: Exception | None = None
        self.no_candles: set[str] = set()
        self.asked: list[tuple[Any, ...]] = []
        self.wait: asyncio.Event | None = None
        self.then: Any = None

    async def prices(self, coin: str | None = None) -> dict[str, Decimal]:
        self.asked.append(("price", coin))
        if self.wait is not None:
            await self.wait.wait()
        if self.then is not None:
            self.then()
        if self.fails is not None:
            raise self.fails
        return {
            name: D(price)
            for name, price in self.now.items()
            if coin in (None, name) and price
        }

    async def bars(
        self, coin: str, step: str, start: datetime, end: datetime
    ) -> list[Bar]:
        self.asked.append((coin, step, start, end))
        if coin in self.no_candles:
            raise SourceError("HTTP 503")
        found, size = [], {"1m": M, "15m": 15 * M}[step]
        at = start
        while at < end:
            lows, highs = [D(self.now[coin])], [D(self.now[coin])]
            for (name, when), (low, high) in self.odd.items():
                if name == coin and at <= when < at + size:
                    lows.append(D(low))
                    highs.append(D(high))
            price = D(self.now[coin])
            found.append(Bar(at, price, max(highs), min(lows), price, D(1), D(1)))
            at += size
        return found


def part(**more: Any) -> Part:
    facts: dict[str, Any] = {
        "name": "",
        "entered_at": NINE - 30 * M + timedelta(seconds=20),
        "entry": D(100),
        "rate": D("0.001"),
        "size": D(200),
        "stop": D(95),
        "target": D(110),
    }
    return Part(**facts | more)


def signal(name: str = "one", coin: str = "BTCUSDT", side: int = 1, **more: Any):
    some = (part(**more),)
    return Signal(lists.PRACTICE, name, coin, side, lists.OPEN, some)


class Service(results.ResultsSoFar):
    def __init__(self, source: Any, *signals: Signal, now: datetime = NINE) -> None:
        self.at, self.found = now, list(signals)

        async def reads(money: Any) -> lists.Found:
            return lists.Found(tuple(self.found), ())

        super().__init__(source, reads, clock=lambda: self.at)

    def check(self, at: datetime | None = None) -> bool:
        self.at = at or self.at
        return asyncio.run(self.step())

    def row(self, one: Signal, why: str | None = None, now: Any = None) -> Any:
        return super().row(one, why, now or self.at)


# ---- the figure ------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("side", "price", "stress", "percent", "usdt"),
    [
        # way - stress x 0.1% x (1 + price/100), by hand
        (1, "102", "1", "1.80", "3.60"),
        (1, "102", "1.5", "1.70", "3.39"),
        (-1, "102", "1", "-2.20", "-4.40"),
        (-1, "96", "1.5", "3.71", "7.41"),
        (1, "100", "1", "-0.20", "-0.40"),
    ],
)
def test_the_figure_by_hand(side, price, stress, percent, usdt) -> None:
    one = signal(side=side, stress=D(stress), stop=None, target=None)
    found = results.block(one, one.parts[0], results.Track(D(price), NINE), NINE)
    assert (found["about_percent"], found["about_usdt"]) == (percent, usdt)
    assert found["state"] == "SO_FAR" and found["funding_counted"] is False


def test_funding_distances_and_no_size() -> None:
    one = signal(size=None, funding=D("-0.003"))
    found = results.block(one, one.parts[0], results.Track(D(100), NINE), NINE)
    assert found["about_percent"] == "-0.50" and found["about_usdt"] is None
    assert found["funding_counted"] is True
    assert (found["from_stop_percent"], found["from_target_percent"]) == (
        *("5.00", "10.00"),
    )
    short = signal(side=-1, stop=D(105), target=D(90))
    found = results.block(short, short.parts[0], results.Track(D(100), NINE), NINE)
    assert (found["from_stop_percent"], found["from_target_percent"]) == (
        *("5.00", "10.00"),
    )


# ---- the check -------------------------------------------------------------------------------


def test_once_each_full_hour_with_one_price_request_for_all_coins() -> None:
    source = Exchange(BTCUSDT="102", ETHUSDT="102")
    one, two = signal(), signal("two", "ETHUSDT")
    service = Service(source, one, two, now=NINE - 20 * M)
    assert service.head(service.at)["status"] == "STARTING"
    assert service.row(one)["state"] == "FIRST_CHECK_COMES"
    assert service.check()  # at once after the start
    assert not service.check(NINE - M)
    assert service.check(NINE + 3 * timedelta(seconds=1))
    assert not service.check(NINE + 59 * M)
    assert [a for a in source.asked if a[0] == "price"] == [("price", None)] * 2
    assert Counter(a[0] for a in source.asked) == {
        "price": 2,
        "BTCUSDT": 2,
        "ETHUSDT": 2,
    }
    head = service.head(NINE + 59 * M)
    assert (head["status"], head["missed_checks"], head["reason"]) == ("ON", 0, None)
    assert head["checked_at"] == "2027-03-01T09:00:03Z"
    assert head["next_check_at"] == "2027-03-01T10:00:00Z"


def test_missed_checks_keep_the_old_figure_and_try_again_each_five_minutes() -> None:
    source = Exchange(BTCUSDT="102")
    one = signal()
    service = Service(source, one)
    assert service.check()
    before = service.row(one)
    source.fails = SourceError("ConnectError")
    assert not service.check(NINE + H) and not service.check(NINE + H + 4 * M)
    assert len([a for a in source.asked if a[0] == "price"]) == 2
    assert not service.check(NINE + H + 5 * M)
    assert len([a for a in source.asked if a[0] == "price"]) == 3
    head = service.head(NINE + 2 * H + 5 * M)
    assert (head["status"], head["missed_checks"]) == ("FAILING", 2)
    assert head["reason"] == results.NO_ANSWER and "BTC" not in json.dumps(head)
    assert service.row(one) == before
    source.fails = Throttled("HTTP 429")
    service.check(NINE + 3 * H)
    assert service.head(service.at)["reason"] == results.FEWER
    source.fails = None
    assert service.check(NINE + 3 * H + 5 * M)
    head = service.head(service.at)
    assert (head["status"], head["missed_checks"]) == ("ON", 0)


@pytest.mark.parametrize("hours", [3, 20])
def test_asleep_what_was_touched_in_between_is_found(hours: int) -> None:
    source = Exchange(BTCUSDT="102")
    one = signal()
    service = Service(source, one)
    assert service.check()
    source.odd["BTCUSDT", NINE + 2 * M] = ("94", "102")
    source.asked.clear()
    assert service.check(NINE + hours * H)
    assert service.row(one)["state"] == "REACHED_STOP"
    steps = {a[1] for a in source.asked if a[0] != "price"}
    assert steps == ({"1m"} if hours == 3 else {"15m"})


def test_a_long_time_between_two_quarters_misses_no_minute() -> None:
    source = Exchange(BTCUSDT="102")
    one = signal()
    service = Service(source, one, now=NINE + 7 * M)
    assert service.check()
    source.odd["BTCUSDT", NINE + 9 * M] = ("94", "102")
    assert service.check(NINE + 20 * H)
    assert service.row(one)["state"] == "REACHED_STOP"


def test_one_coin_without_a_price_or_candles_is_told_only_on_its_card() -> None:
    source = Exchange(BTCUSDT="102", ETHUSDT="")
    one, two = signal(), signal("two", "ETHUSDT")
    service = Service(source, one, two)
    assert service.check()
    assert service.row(one)["state"] == "SO_FAR"
    assert service.row(two) == {
        "list": "practice",
        "signal_id": "two",
        "state": "NO_PRICE",
    }
    whole = service.head(service.at)
    source.now["ETHUSDT"] = "102"
    assert service.check(NINE + H)
    old = service.row(two)
    source.no_candles = {"ETHUSDT"}
    assert service.check(NINE + 2 * H)
    assert service.row(two) == old and old["price_at"] == "2027-03-01T10:00:00Z"
    assert service.row(one)["price_at"] == "2027-03-01T11:00:00Z"
    same = ("status", "reason", "missed_checks")
    now = service.head(service.at)
    assert {k: now[k] for k in same} == {k: whole[k] for k in same}


@pytest.mark.parametrize(
    ("at", "low", "high", "state"),
    [
        (NINE + 20 * M, "95", "102", "REACHED_STOP"),
        (NINE + 20 * M, "101", "110", "REACHED_TARGET"),
        (NINE + 20 * M, "94", "111", "REACHED_BOTH"),
        (NINE + 20 * M, "95.01", "109.99", "SO_FAR"),
        (NINE - 30 * M, "94", "111", "SO_FAR"),  # the minute of the entry: not said
        (NINE - 29 * M, "94", "102", "REACHED_STOP"),
    ],
)
def test_touched_and_back(at, low, high, state) -> None:
    source = Exchange(BTCUSDT="102")
    source.odd["BTCUSDT", at] = (low, high)
    one = signal()
    service = Service(source, one)
    service.check()
    service.check(NINE + H)
    found = service.row(one)
    assert found["state"] == state
    if state == "SO_FAR":
        return
    first = at < NINE
    times = ("08:30:20", "09:00:00") if first else ("09:00:00", "10:00:00")
    assert found["between"] == [f"2027-03-01T{one}Z" for one in times]
    assert set(found) == {"list", "signal_id", "state", "between"}
    service.check(NINE + 2 * H)  # the price is back: it stays
    assert service.row(one) == found


def test_the_minute_of_a_practice_entry_is_left_out_also_after_a_look() -> None:
    """With the engine's own event, whose time is the opening of that minute."""
    item = made_up.made()
    start = document.parse(item["track_from"])
    wide = made_up.minutes(("99.5", "105", "99", "100"), start=start)
    events = rules.track(document.track_plan(item), wide)
    assert [(e.state, e.at) for e in events] == [("TRIGGERED", start)]
    kept = made_up.filled(item)
    asyncio.run(kept.add_events(item["signal_id"], events, start + M))
    state = SimpleNamespace(practice_engine=SimpleNamespace(store=kept))
    (one,) = asyncio.run(lists.practice(state, None))
    assert one.parts[0].target <= 105
    for first in (start + timedelta(seconds=40), start + 20 * M):  # and a restart
        source = Exchange(BTCUSDT="100")
        source.odd["BTCUSDT", start] = ("99", "105")
        service = Service(source, one, now=first)
        service.check()
        assert service.row(one)["state"] == "SO_FAR"
        service.check(start + 2 * H)
        assert service.row(one)["state"] == "SO_FAR"
        source.odd["BTCUSDT", start + 2 * H + M] = ("99", "105")
        service.check(start + 3 * H)
        assert service.row(one)["state"] == "REACHED_TARGET"


def test_a_look_inside_the_minute_of_the_entry_does_not_bring_it_back() -> None:
    source = Exchange(BTCUSDT="102")
    source.odd["BTCUSDT", NINE - 30 * M] = ("94", "111")
    one = signal()
    service = Service(source, one, now=NINE - 30 * M + timedelta(seconds=40))
    service.check()
    service.check(NINE)
    assert service.row(one)["state"] == "SO_FAR"


def test_fewer_requests_wanted_during_the_candles_is_a_failed_try() -> None:
    source = Exchange(BTCUSDT="102", ETHUSDT="102")
    one, two = signal(), signal("two", "ETHUSDT")
    service = Service(source, one, two)
    service.check()
    old, real = service.row(two), source.bars

    async def asked_too_much(coin: str, *more: Any) -> list[Bar]:
        if coin == "ETHUSDT":
            raise Throttled("HTTP 429")
        return await real(coin, *more)

    source.bars = asked_too_much  # type: ignore[method-assign]
    assert not service.check(NINE + H)
    head = service.head(service.at)
    assert (head["status"], head["reason"]) == ("FAILING", results.FEWER)
    assert head["checked_at"] == "2027-03-01T09:00:00Z" and "ETH" not in str(head)
    assert service.row(one)["price_at"] == "2027-03-01T10:00:00Z"
    assert service.row(two) == old
    source.bars = real  # type: ignore[method-assign]
    assert not service.check(NINE + H + 4 * M)
    assert service.check(NINE + H + 5 * M)
    head = service.head(service.at)
    assert (head["status"], head["missed_checks"]) == ("ON", 0)
    assert service.row(two)["price_at"] == "2027-03-01T10:05:00Z"


def test_a_short_touches_the_other_way_round() -> None:
    source = Exchange(BTCUSDT="98")
    one = signal(side=-1, stop=D(105), target=D(90))
    source.odd["BTCUSDT", NINE - M] = ("98", "105")
    service = Service(source, one)
    service.check()
    assert service.row(one)["state"] == "REACHED_STOP"


def test_time_is_up_and_a_later_touch_is_not_said() -> None:
    source = Exchange(BTCUSDT="102")
    one = signal(until=NINE + 30 * M)
    source.odd["BTCUSDT", NINE + 30 * M] = ("90", "102")
    service = Service(source, one)
    service.check()
    assert service.row(one)["state"] == "SO_FAR"
    assert service.row(one, now=NINE + 30 * M)["state"] == "TIME_IS_UP"
    service.check(NINE + H)
    assert service.row(one)["state"] == "TIME_IS_UP"


def test_a_signal_entered_after_the_check_has_no_figure_from_before_it() -> None:
    source = Exchange(BTCUSDT="102")
    one = signal(entered_at=NINE + 5 * M)
    service = Service(source)
    service.check()
    service.found = [one]
    service.at = NINE + 10 * M
    assert service.row(one)["state"] == "FIRST_CHECK_COMES"


def test_opening_the_desk_checks_once_and_moves_no_rhythm() -> None:
    source = Exchange(BTCUSDT="102")
    service = Service(source, signal(), now=NINE + 50 * M)
    service.check()
    service.at = NINE + 54 * M
    asyncio.run(service.opened())
    assert len([a for a in source.asked if a[0] == "price"]) == 1
    service.at = NINE + 56 * M
    asyncio.run(service.opened())
    assert len([a for a in source.asked if a[0] == "price"]) == 2
    assert service.head(service.at)["next_check_at"] == "2027-03-01T10:00:00Z"
    assert service.check(NINE + H)


# ---- the round arrow -----------------------------------------------------------------------------


def test_ten_quick_presses_send_one_request_and_change_one_card() -> None:
    source = Exchange(BTCUSDT="102")
    one, two = signal(), signal("two")
    service = Service(source, one, two)
    service.check()
    other = service.row(two)
    source.asked.clear()
    source.now["BTCUSDT"] = "104"
    service.at = NINE + 24 * M

    async def many() -> list[Any]:
        return await asyncio.gather(*(service.press(one) for _ in range(10)))

    found = asyncio.run(many())
    assert set(found) == {(service.at + results.PAUSE, None)}
    assert [a[0] for a in source.asked] == ["price", "BTCUSDT"]
    mine = service.row(one)
    assert mine["price_at"] == "2027-03-01T09:24:00Z" and mine["checked_by_you"]
    assert service.row(two) == other
    # In the pause the other card of this coin takes the price there is.
    service.at += timedelta(seconds=10)
    asyncio.run(service.press(two))
    assert service.row(two)["price_at"] == mine["price_at"]
    assert len(source.asked) == 2
    service.check(NINE + H)
    assert not service.row(one)["checked_by_you"]


def test_a_press_without_an_answer_keeps_the_old_figure_and_pauses_too() -> None:
    source = Exchange(BTCUSDT="102")
    one = signal()
    service = Service(source, one)
    service.check()
    old, head = service.row(one), service.head(NINE + 24 * M)
    source.fails = SourceError("ConnectError")
    service.at = NINE + 24 * M
    assert asyncio.run(service.press(one)) == (service.at + results.PAUSE, service.at)
    assert service.row(one) == old and service.head(service.at) == head
    source.fails = None
    service.at += timedelta(seconds=29)
    asyncio.run(service.press(one))
    assert service.row(one) == old
    service.at += timedelta(seconds=1)
    assert asyncio.run(service.press(one))[1] is None
    assert service.row(one)["checked_by_you"]


def test_a_press_that_hangs_is_given_up() -> None:
    async def hang() -> Any:
        source = Exchange(BTCUSDT="102")
        source.wait = asyncio.Event()
        service = Service(source, signal())
        service.press_seconds = 0.01
        return await service.press(service.found[0]), service.at

    (_, failed), at = asyncio.run(hang())
    assert failed == at


def test_a_press_also_finds_a_touch_and_stays_after_it() -> None:
    source = Exchange(BTCUSDT="102")
    one = signal()
    service = Service(source, one)
    service.check()
    source.odd["BTCUSDT", NINE + 10 * M] = ("94", "102")
    service.at = NINE + 24 * M
    asyncio.run(service.press(one))
    assert service.row(one)["state"] == "REACHED_STOP"


# ---- only public prices -------------------------------------------------------------------------


def test_the_source_asks_for_public_prices_only() -> None:
    seen: list[httpx.Request] = []
    now = int(datetime.now(UTC).timestamp() * 1000)
    fresh = {"symbol": "BTCUSDT", "price": "60000.10", "time": now}
    stale = {"symbol": "ETHUSDT", "price": "3000", "time": now - 3_600_000}

    def answer(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        one = request.url.params.get("symbol")
        return httpx.Response(200, json=fresh if one else [fresh, stale])

    source = results.PublicPrices(httpx.MockTransport(answer))
    assert asyncio.run(source.prices()) == {"BTCUSDT": D("60000.10")}
    assert asyncio.run(source.prices("BTCUSDT")) == {"BTCUSDT": D("60000.10")}
    assert {(r.method, r.url.host, r.url.path) for r in seen} == {
        ("GET", "fapi.binance.com", "/fapi/v2/ticker/price")
    }
    assert all("x-mbx-apikey" not in r.headers for r in seen)
    for bad in ({"msg": "x"}, [{"symbol": "BTCUSDT", "price": "x", "time": now}], []):
        transport = httpx.MockTransport(
            lambda _, bad=bad: httpx.Response(200, json=bad)
        )
        with pytest.raises(SourceError):
            asyncio.run(results.PublicPrices(transport).prices())


# ---- through the route, with each list's own answer -------------------------------------------------

BTC, ETH = "OF1-BTCUSDT-buy-1", "OF1-ETHUSDT-buy-1"
PRICES = {"BTCUSDT": "100", "ETHUSDT": "100", "SOLUSDT": "100", "XAUUSDT": "4000"}


@pytest.fixture
def desk(both: Desk, place: Any, monkeypatch: pytest.MonkeyPatch) -> Any:
    """Paper record, VT-EMA, order flow and two practice signals; clock: the paper's."""
    both.at(rec._parse(OPEN_IN_ETH))
    at, state = both.now, both.api.app.state
    shift = int(at.timestamp() * 1000) - flow.NOW
    monkeypatch.setattr(flow, "D", flow.D + shift)
    monkeypatch.setattr(flow, "NOW", flow.NOW + shift)
    lines = [
        x
        for n in (BTC, ETH)
        for x in (flow.signal(n), flow.published(n), flow.entry(n))
    ]
    held = [flow.running(n, s) for n in (BTC, ETH) for s in ("close", "wide")]
    place(*lines, open_trades=held)
    item = {
        coin: made_up.made(coin=coin, n=n)
        for n, coin in enumerate(("BTCUSDT", "ETHUSDT"))
    }
    kept = made_up.filled(*item.values())
    entered = [Event("TRIGGERED", at - H, "ENTRY_REACHED", D(100))]
    for one in item.values():
        asyncio.run(kept.add_events(one["signal_id"], entered, at))
    state.practice_engine = SimpleNamespace(store=kept)
    source = Exchange(**PRICES)
    service = state.results_so_far
    service.source, service.clock = source, lambda: both.now
    both.source, both.item = source, item
    return both


def get(desk: Any, query: str = "") -> dict[str, Any]:
    answer = desk.api.get(f"{URL}{query}")
    assert answer.status_code == 200, answer.text
    return answer.json()


def post(desk: Any, body: Any, **more: Any) -> Any:
    return desk.api.post(URL, json=body, headers={"Origin": WEB}, **more)


def rows_in(body: dict[str, Any]) -> dict[tuple[str, str], dict[str, Any]]:
    return {(one["list"], one["signal_id"]): one for one in body["signals"]}


def mark_all(desk: Any) -> None:
    for name in sorted(desk.checker.last["open"], key=lambda n: n.split(":", 3)[3]):
        said = desk.save(name)
        assert said.status_code == 201, said.text


def test_every_list_has_its_rows_when_nothing_is_hidden(desk: Any) -> None:
    mark_all(desk)
    asyncio.run(desk.api.app.state.results_so_far.step())
    body = get(desk, "?account_size=1000&risk_percent=0.5")
    found = rows_in(body)
    assert {one[0] for one in found} == {"practice", "paper", "vt", "flow"}
    assert body["lists_not_read"] == [] and body["status"] == "ON"
    assert body["answered_at"] and body["protected_coins"] == []
    vt = found["vt", "BTCUSDT"]
    assert vt["state"] == "SO_FAR" and vt["from_stop_percent"] is None
    assert vt["funding_counted"] is True
    mine = found["practice", desk.item["BTCUSDT"]["signal_id"]]
    assert mine["state"] == "SO_FAR" and mine["about_usdt"] is not None
    bare = rows_in(get(desk))["practice", desk.item["BTCUSDT"]["signal_id"]]
    assert bare == mine | {"about_usdt": None}
    both_stops = found["flow", BTC]
    assert both_stops["state"] == "SO_FAR"
    assert set(both_stops["parts"]) == {"close", "wide"}
    paper = {name for which, name in found if which == "paper"}
    assert set(desk.checker.last["open"]) <= paper


def test_vt_ema_and_order_flow_count_as_their_lists_do(desk: Any) -> None:
    """Against the lists' own running figures at their own last price."""
    from trading_platform_api import vt_paper_record_api as vt_api

    answer = vt_api.record_answer(vt_api.datetime.now(UTC))
    for one in lists.vt_signals(answer):
        held = next(c for c in answer["coins"] if c["symbol"] == one.coin)
        held = held["at_last_daily_close"]
        _, money = results.about(one, one.parts[0], D(held["last_close"]))
        fee = one.parts[0].size * one.parts[0].rate  # the list leaves it out
        assert abs(money + fee - D(held["open_result_usdt"])) <= D("0.01")


def test_a_hidden_coin_tells_nothing_whatever_its_trade_does(desk: Any) -> None:
    """ETH waits for a note: far up, far down, through each stop, without a price and
    without candles: the same answer letter by letter."""
    for name in names_in(desk, "BTCUSDT"):
        desk.save(name)
    service = desk.api.app.state.results_so_far
    older, newer = names_in(desk, "ETHUSDT")
    seen = set()
    for price in ("100", "9000", "1", "", "no candles"):
        service.tracks, service.no_price, service.checked_at = {}, set(), None
        service.problem = None
        desk.source.no_candles = {"ETHUSDT"} if price == "no candles" else set()
        desk.source.now["ETHUSDT"] = "100" if price == "no candles" else price
        asyncio.run(service.step())
        body = get(desk)
        seen.add(json.dumps(body, sort_keys=True))
        refused = [
            post(desk, {"list": kind, "signal_id": name})
            for kind, name in (
                ("vt", "ETHUSDT"),
                ("flow", ETH),
                ("paper", older),
                ("paper", newer),
                ("practice", desk.item["ETHUSDT"]["signal_id"]),
            )
        ]
        assert {(r.status_code, r.text) for r in refused} == {
            (409, '{"code":"AFTER_YOUR_NOTE","detail":"After your note."}')
        }
    assert len(seen) == 1
    found = rows_in(body)
    assert ("paper", older) not in found  # the hidden trade itself
    for key in (
        *(("vt", "ETHUSDT"), ("flow", ETH), ("paper", newer)),
        ("practice", desk.item["ETHUSDT"]["signal_id"]),
    ):
        assert found[key] == {"list": key[0], "signal_id": key[1], "state": AFTER}
    assert found["vt", "BTCUSDT"]["state"] == "SO_FAR"


def test_after_the_note_all_is_there_at_once_without_a_request(desk: Any) -> None:
    """Also that a stop was touched while the coin was hidden."""
    for name in names_in(desk, "BTCUSDT"):
        desk.save(name)
    service = desk.api.app.state.results_so_far
    asyncio.run(service.step())
    desk.source.odd["ETHUSDT", desk.now - 5 * M] = ("1", "100")
    service.tracks.clear()
    service.checked_at = None
    asyncio.run(service.step())
    asked = len(desk.source.asked)
    older, newer = names_in(desk, "ETHUSDT")
    desk.save(older)
    found = rows_in(get(desk))
    assert found["paper", older]["state"] == AFTER  # its later one waits now
    assert ("paper", newer) not in found
    desk.save(newer)
    found = rows_in(get(desk))
    assert found["vt", "ETHUSDT"]["state"] == "SO_FAR"
    mine = found["practice", desk.item["ETHUSDT"]["signal_id"]]
    assert mine["state"] == "REACHED_STOP" and "between" in mine
    assert len(desk.source.asked) == asked


def test_notes_that_do_not_read_or_an_old_look_close_everything_but_gold(
    desk: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    gold = Signal(
        *("gold", "g", "XAUUSDT", 1, lists.OPEN),
        (part(entry=D(3900), stop=None, target=None, size=None),),
    )

    async def one_gold(*_: Any) -> list[Signal]:
        return [gold]

    monkeypatch.setattr(lists, "gold", one_gold)
    mark_all(desk)
    asyncio.run(desk.api.app.state.results_so_far.step())
    (desk.place / notes.MARKS).rename(desk.place / "kept")
    (desk.place / notes.MARKS).write_text("{")
    body = get(desk)
    states = {key: one["state"] for key, one in rows_in(body).items()}
    assert states.pop(("gold", "g")) == "SO_FAR" and body["protected_coins"] == "all"
    assert set(states.values()) <= {AFTER, NOT_NOW}
    assert not any(key[0] == "paper" and key[1] in desk.checker.last["open"]
                   and states[key] != AFTER for key in states)  # fmt: skip
    (desk.place / "kept").rename(desk.place / notes.MARKS)
    desk.now += 9 * H
    states = {key: one["state"] for key, one in rows_in(get(desk)).items()}
    assert states.pop(("gold", "g")) == "SO_FAR"
    assert states["vt", "BTCUSDT"] == NOT_NOW
    assert post(desk, {"list": "vt", "signal_id": "BTCUSDT"}).json()["code"] == NOT_NOW


def test_a_press_through_the_route(desk: Any) -> None:
    mark_all(desk)
    asyncio.run(desk.api.app.state.results_so_far.step())
    key = {"list": "practice", "signal_id": desk.item["BTCUSDT"]["signal_id"]}
    desk.now += 2 * M
    desk.source.now["BTCUSDT"] = "101"
    said = post(desk, key, params={"account_size": "1000", "risk_percent": "0.5"})
    assert said.status_code == 200, said.text
    body = said.json()
    assert body["signal"]["checked_by_you"] and body["signal"]["about_usdt"]
    assert body["again_at"] and body["no_connection_at"] is None
    assert "signals" not in body and body["answered_at"]
    assert body["signal"]["price_at"] == notes.iso(desk.now)


def test_a_press_on_its_way_when_the_coin_closes_shows_nothing(desk: Any) -> None:
    mark_all(desk)
    key = {"list": "practice", "signal_id": desk.item["ETHUSDT"]["signal_id"]}

    def closes() -> None:
        (desk.place / notes.MARKS).write_text("")

    desk.source.then = closes
    said = post(desk, key)
    assert ("price", "ETHUSDT") in desk.source.asked
    assert said.status_code == 409 and set(said.json()) == {"code", "detail"}


def test_what_a_request_must_be(desk: Any) -> None:
    assert desk.api.post(URL, json={}).status_code == 403
    for bad in ({"list": "vt"}, {"list": 1, "signal_id": "x"}, {"all": True}, []):
        assert post(desk, bad).status_code == 422, bad
    assert post(desk, {"list": "vt", "signal_id": "DOGEUSDT"}).status_code == 404
    assert desk.api.get(f"{URL}?account_size=1000").status_code == 422
    asked = len(desk.source.asked)
    assert asked == 0
    opened = post(desk, {})
    assert opened.status_code == 200 and opened.json()["checked_at"]
    assert opened.headers["cache-control"] == "no-store"
    asked = len(desk.source.asked)
    assert post(desk, {}).status_code == 200 and len(desk.source.asked) == asked


def test_the_desk_answer_has_the_time_of_its_hiding(desk: Any) -> None:
    body = desk.api.get("/api/research/hand-paper-record/desk").json()
    assert datetime.fromisoformat(body["answered_at"])


def test_order_flow_without_its_feed_and_a_turned_vt_position(desk: Any) -> None:
    from trading_platform_api import order_flow_paper_api as flow_api
    from trading_platform_api import vt_paper_record_api as vt_api

    answer = flow_api.answer(flow_api._root(), None, flow.NOW)
    assert {s.state for s in lists.flow_signals(answer)} == {lists.OPEN}
    lost = json.loads(json.dumps(answer))
    lost["feed"]["state"] = "LOST"
    lost["feed"]["coins"]["BTCUSDT"]["trades"]["lost_since"] = 1
    states = {s.coin: s.state for s in lists.flow_signals(lost)}
    assert states == {"BTCUSDT": lists.FEED_LOST, "ETHUSDT": lists.OPEN}
    old = flow_api.answer(flow_api._root(), None, flow.NOW + 60_000)
    assert {s.state for s in lists.flow_signals(old)} == {lists.FEED_LOST}
    vt = vt_api.record_answer(vt_api.datetime.now(UTC))
    vt["coins"][0]["direction_now"]["differs_from_figures"] = True
    assert lists.vt_signals(vt)[0].state == lists.TURNED


def test_a_list_that_fails_is_named_and_the_others_stay(
    desk: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    mark_all(desk)

    def broken(*_: Any) -> Any:
        raise KeyError("synthetic")

    monkeypatch.setattr(lists, "vt_signals", broken)
    asyncio.run(desk.api.app.state.results_so_far.step())
    body = get(desk)
    assert body["lists_not_read"] == ["vt"]
    assert {key[0] for key in rows_in(body)} == {"practice", "paper", "flow"}


def test_docker_lets_the_page_read_it(docker_environment) -> None:
    secret = {PROXY_HEADER: docker_environment["LOCAL_PROXY_SECRET"]}
    with client() as api:
        assert api.get(URL).status_code == 421
        said = api.get(URL, headers=secret)
        assert said.status_code == 200 and said.json()["status"] == "OFF"
        assert api.post(URL, json={}, headers=secret).status_code == 421
        said = api.post(URL, json={}, headers=secret | {"Origin": ORIGIN})
        assert said.status_code == 200


def test_the_24_hour_record_has_a_part_for_each_account(tmp_path, whole) -> None:
    """What the record holds back itself has no row; after the notes it is there."""
    marks = tmp_path / "marks"
    marks.mkdir()
    folders = tmp_path / night.api.FOLDER, marks
    key, trade = night.open_one(whole)
    name, now = night.ah.name_of(key), trade.entry + 2 * DAY_MS
    moment = night.at(now)

    def those() -> dict[str, Signal]:
        answer = night.asked(folders, whole, now)
        return {s.signal_id: s for s in lists.all_hours_signals(answer, moment)}

    assert name not in those()
    for other in night.made.hand(whole, now)["open"]:
        night.note(marks, other)
    one = those()[name]
    assert one.state == lists.OPEN and "B" in {p.name for p in one.parts}
    mine = next(p for p in one.parts if p.name == "B")
    assert mine.entry == trade.legs[0].price_in and mine.stress == D("1.5")
    assert abs(mine.size - trade.size) <= D("0.01") and mine.until is not None


def test_gold_is_a_percentage_with_its_own_costs(desk: Any) -> None:
    state = desk.api.app.state
    record = made_up.gold()
    state.signal_store = made_up.FakeSignalStore([record])
    state.signal_outcome_store = made_up.NoOutcomes()
    (one,) = asyncio.run(lists.gold(state, desk.now))
    (only,) = one.parts
    assert one.key == ("gold", str(record.signal_id)) and one.state == lists.OPEN
    assert only.size is None and only.stop is None and only.stress == 1
    assert only.entry == record.simulated_entry
    both_sides = 2 * (record.fee_bps + record.slippage_bps) / 10_000
    assert 2 * only.rate == both_sides
