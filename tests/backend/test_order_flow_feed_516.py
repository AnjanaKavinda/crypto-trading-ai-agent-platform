"""The live order-flow program's connections, clock and log (#516).

A made-up exchange on this computer only: a local socket server and canned answers.
SYNTHETIC data; nothing here reaches a real market.
"""

from __future__ import annotations

import asyncio
import json
import random
from itertools import pairwise
from pathlib import Path
from typing import Any

import httpx
import pytest
from order_flow_exchange import T0, MadeUp
from trading_platform_api.order_flow_live import feed as feed_module
from trading_platform_api.order_flow_live.clock import ExchangeClock
from trading_platform_api.order_flow_live.feed import (
    Feed,
    PublicRequests,
    RequestFailed,
    address,
)
from trading_platform_api.order_flow_live.log import (
    LiveLog,
    StateUnreadable,
    read_lines,
)
from trading_platform_api.order_flow_live.merge import (
    BOOK,
    CONN,
    PICTURE,
    TRADES,
    Merger,
    Message,
)

COIN = "BTCUSDT"


def answers(handler: Any) -> tuple[PublicRequests, list[float]]:
    slept: list[float] = []

    async def sleep(seconds: float) -> None:
        slept.append(seconds)

    return PublicRequests(httpx.MockTransport(handler), sleep), slept


# ---- a whole feed against a local socket ----------------------------------------


class Local:
    """Serves the made-up history in real (short) time; can drop everybody."""

    def __init__(self, exchange: MadeUp, speed: int) -> None:
        self.exchange, self.speed = exchange, speed
        self.asked: list[str] = []
        self.sockets: set[Any] = set()
        self.zero = 0.0

    def now(self) -> int:
        passed = asyncio.get_running_loop().time() - self.zero
        return T0 + int(passed * 1000 * self.speed)

    async def serve(self, socket: Any) -> None:
        self.asked.append(socket.request.path)
        self.sockets.add(socket)
        kinds = ("change",) if "depth" in socket.request.path else ("trade",)
        joined = self.now()
        for one in self.exchange.sent:
            if one.kind not in kinds or one.at < joined:
                continue
            while self.now() < one.at + 40:
                await asyncio.sleep(0.002)
            data = {"s": COIN, **one.data}
            await socket.send(json.dumps({"stream": "x", "data": data}))
        await socket.wait_closed()


async def run_local(
    monkeypatch: pytest.MonkeyPatch, seconds: int, during: Any
) -> tuple[list[Message], Local, list[tuple[str, dict[str, Any]]], MadeUp]:
    from websockets.asyncio.client import connect
    from websockets.asyncio.server import serve

    exchange = MadeUp(11, seconds=seconds)
    local = Local(exchange, speed=20)
    notes: list[tuple[str, dict[str, Any]]] = []
    given: list[Message] = []
    async with serve(local.serve, "127.0.0.1", 0) as server:
        port = next(iter(server.sockets)).getsockname()[1]
        local.zero = asyncio.get_running_loop().time()

        def there(url: str) -> Any:
            assert url.startswith("wss://fstream.binance.com/")
            return connect(f"ws://127.0.0.1:{port}/{url.split('/', 3)[3]}")

        def depth(request: httpx.Request) -> httpx.Response:
            assert request.method == "GET" and "X-MBX-APIKEY" not in request.headers
            return httpx.Response(200, json=exchange.picture(local.now() - 60))

        async def sleep(value: float) -> None:
            await asyncio.sleep(value / local.speed)

        feed = Feed(
            {COIN: Merger(COIN)},
            PublicRequests(httpx.MockTransport(depth), sleep),
            local.now,
            lambda _, messages: given.extend(messages),
            connect=there,
            sleep=sleep,
            note=lambda kind, **more: notes.append((kind, more)),
        )
        task = asyncio.create_task(feed.run())
        fault = asyncio.create_task(during(local))
        while local.now() < T0 + (seconds + 3) * 1000:
            feed.poll()
            await asyncio.sleep(0.005)
        fault.cancel()
        task.cancel()
        await asyncio.gather(task, fault, return_exceptions=True)
    return given, local, notes, exchange


def numbers(given: list[Message], stream: str) -> list[int]:
    kind, name = ("aggTrade", "a") if stream == TRADES else ("depthUpdate", "u")
    return [m["data"][name] for _, m in given if m["data"].get("e") == kind]


def jumps(found: list[int]) -> list[tuple[int, int]]:
    return [(a, b) for a, b in pairwise(found) if b != a + 1]


def test_the_feed_starts_loses_and_finds_its_connection(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def drop(local: Local) -> None:
        while local.now() < T0 + 25_000:
            await asyncio.sleep(0.005)
        for socket in list(local.sockets):
            await socket.close()

    given, local, notes, exchange = asyncio.run(run_local(monkeypatch, 50, drop))
    assert sorted(p.split("?")[0] for p in local.asked[:2]) == [
        "/market/stream",
        "/public/stream",
    ]
    assert [k for k, _ in notes].count("disconnected") == 2
    trades = numbers(given, TRADES)
    assert trades == sorted(set(trades)) and trades[-1] > 0.9 * len(exchange.trades())
    assert len(jumps(trades)) == 1  # the hole of the lost connection, not hidden
    assert sum(conn == PICTURE for conn, _ in given) >= 2


def test_a_renewed_connection_loses_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(feed_module, "RENEW_SECONDS", 1.0)
    monkeypatch.setattr(feed_module, "OVERLAP_SECONDS", 0.2)

    async def nothing(_: Local) -> None:
        await asyncio.sleep(3600)

    given, local, notes, _ = asyncio.run(run_local(monkeypatch, 50, nothing))
    assert [k for k, _ in notes].count("renewed") >= 2
    assert len(local.asked) >= 4
    for stream in (TRADES, BOOK):
        found = numbers(given, stream)
        assert found == sorted(set(found))
    assert jumps(numbers(given, TRADES)) == []
    changes = [msg["data"] for conn, msg in given if conn == CONN[BOOK]]
    assert all(b["pu"] == a["u"] for a, b in pairwise(changes))


def test_waits_grow_and_start_over_only_after_a_connection_that_held() -> None:
    slept: list[float] = []
    clock = [T0]

    class Refused:
        async def __aenter__(self) -> Any:
            if len(slept) == 8:
                clock[0] += 61_000  # this one held for a minute
            raise OSError("no")

        async def __aexit__(self, *_: Any) -> None: ...

    async def sleep(seconds: float) -> None:
        slept.append(seconds)
        if len(slept) == 11:
            raise asyncio.CancelledError

    async def go() -> None:
        feed = Feed(
            {COIN: Merger(COIN)},
            PublicRequests(httpx.MockTransport(lambda _: httpx.Response(500))),
            lambda: clock[0],
            lambda *_: None,
            connect=lambda _: Refused(),  # type: ignore[arg-type, return-value]
            sleep=sleep,
        )
        await feed.keep(TRADES)

    with pytest.raises(asyncio.CancelledError):
        asyncio.run(go())
    assert slept == [1, 2, 4, 8, 16, 32, 60, 60, 1, 2, 4]


def test_only_public_streams_of_the_two_coins() -> None:
    assert address(TRADES, ("BTCUSDT", "ETHUSDT")).endswith(
        "/market/stream?streams=btcusdt@aggTrade/ethusdt@aggTrade"
    )
    assert address(BOOK, ("BTCUSDT",)).endswith(
        "/public/stream?streams=btcusdt@depth@100ms"
    )


# ---- putting two connections together ---------------------------------------------


@pytest.mark.parametrize("seed", range(8))
def test_two_connections_that_lose_and_delay_give_each_message_once(seed: int) -> None:
    exchange, rng = MadeUp(seed), random.Random(seed)
    arrivals = []
    for one in exchange.sent:
        kept = [rng.random() > 0.05, rng.random() > 0.05]
        if not any(kept):
            kept[0] = True
        for n, there in enumerate(kept):
            if there:
                arrivals.append((one.at + 40 + 25 * n + rng.randint(0, 600), one))
    merger, given = Merger(COIN), []
    for received, one in sorted(arrivals, key=lambda pair: pair[0]):
        given += merger.poll(received)
        data = {"s": COIN, **one.data}
        stream = BOOK if one.kind == "change" else TRADES
        given += merger.message(stream, {"data": data}, received)
    given += merger.poll(received + 5_000)
    # The very first may come out of step: nothing says that one was before it.
    assert jumps(numbers(given, TRADES)) == []
    assert len(numbers(given, TRADES)) >= len(exchange.trades()) - 5
    changes = [m["data"] for conn, m in given if conn == CONN[BOOK]]
    assert all(b["pu"] == a["u"] for a, b in pairwise(changes))


def test_a_lost_message_is_handed_on_as_a_hole_after_a_second() -> None:
    trades = MadeUp(3).trades()
    merger, given = Merger(COIN), []
    for one in trades[:3] + trades[4:6]:
        given += merger.message(TRADES, {"data": {"s": COIN, **one.data}}, one.at)
    assert len(given) == 3
    waited = trades[4].at
    assert merger.poll(waited + 999) == []
    assert len(merger.poll(waited + 1_000)) == 2


@pytest.mark.parametrize(
    "change",
    [{"p": "NaN"}, {"q": "0"}, {"p": "-5"}, {"m": "true"}, {"T": None}, {"p": "x"}],
)
def test_an_unreadable_trade_becomes_a_hole_not_a_guess(change: dict[str, Any]) -> None:
    merger = Merger(COIN)
    bad = {"s": COIN, **MadeUp(3).trades()[0].data, **change}
    assert merger.message(TRADES, {"data": bad}, T0) == []
    assert merger.unreadable == 1


def test_a_book_that_breaks_asks_for_a_picture_and_a_running_one_does_not() -> None:
    exchange = MadeUp(4)
    changes = [one for one in exchange.sent if one.kind == "change"]
    merger = Merger(COIN)
    for one in changes[:20]:
        merger.message(BOOK, {"data": {"s": COIN, **one.data}}, one.at)
    assert merger.needs_picture
    ((conn, msg),) = merger.picture(exchange.picture(changes[10].at))
    assert conn == PICTURE and msg["stream"] == "btcusdt@depthSnapshot"
    assert not merger.needs_picture and merger.known_range is not None
    for one in changes[21:23]:
        merger.message(BOOK, {"data": {"s": COIN, **one.data}}, one.at)
    assert not merger.needs_picture
    merger.poll(changes[23].at + 2_000)
    assert merger.needs_picture
    for bad in ({}, {"lastUpdateId": 5, "bids": [], "asks": []}):
        with pytest.raises((KeyError, IndexError)):
            merger.picture(bad)


# ---- requests --------------------------------------------------------------------


def test_a_limit_holds_every_request_as_long_as_the_exchange_says() -> None:
    codes = [429, 200, 418, 200]

    def answer(_: httpx.Request) -> httpx.Response:
        code = codes.pop(0)
        return httpx.Response(
            code, json={"serverTime": 5}, headers={"Retry-After": "300"}
        )

    requests, slept = answers(answer)

    async def go() -> None:
        for _ in range(2):
            with pytest.raises(RequestFailed):
                await requests.server_time()
            assert await requests.server_time() == 5

    asyncio.run(go())
    assert slept == [300, 300]


def exchange_info(**changed: Any) -> dict[str, Any]:
    filters = [
        {"filterType": "PRICE_FILTER", "tickSize": "0.10"},
        {"filterType": "LOT_SIZE", "stepSize": "0.001", "minQty": "0.001"},
        {"filterType": "MARKET_LOT_SIZE", "stepSize": "0.001", "minQty": "0.001"},
        {"filterType": "MIN_NOTIONAL", "notional": "50", **changed},
    ]
    return {"symbols": [{"symbol": COIN, "filters": filters}, {"symbol": "X"}]}


def test_the_order_rules_of_the_day_are_read_or_refused() -> None:
    good, _ = answers(lambda _: httpx.Response(200, json=exchange_info()))
    rules = asyncio.run(good.order_rules([COIN]))
    assert rules[COIN]["tick"] == "0.10" and rules[COIN]["smallest_order_usdt"] == "50"
    for coins, body in (
        ([COIN], exchange_info(notional="0")),
        ([COIN], exchange_info(notional="NaN")),
        ([COIN, "ETHUSDT"], exchange_info()),
        ([COIN], []),
    ):
        bad, _ = answers(lambda _, body=body: httpx.Response(200, json=body))
        with pytest.raises(RequestFailed):
            asyncio.run(bad.order_rules(coins))


# ---- clock -----------------------------------------------------------------------


def test_the_clock_is_corrected_and_says_when_it_is_not_known() -> None:
    wall, steady, journey = [T0], [50], [100]

    async def ask() -> int:
        wall[0] += journey[0]
        steady[0] += journey[0]
        return wall[0] - journey[0] // 2 + 7_000  # the computer is 7 s behind

    clock = ExchangeClock(ask, wall=lambda: wall[0], steady=lambda: steady[0])
    assert not clock.known and clock.due
    assert asyncio.run(clock.check()) == {
        "ok": True,
        "journey_ms": 100,
        "difference_ms": 7_000,
    }
    assert clock.known and not clock.due and clock.now() == wall[0] + 7_000
    journey[0] = 5_000
    assert asyncio.run(clock.check())["ok"] is False  # too slow: nothing changes
    assert clock.offset == 7_000
    wall[0] += 600_000
    steady[0] += 600_000
    assert clock.due and clock.known
    wall[0] += 3_600_000  # the computer slept, or its clock was set
    assert clock.jumped and clock.due and not clock.known
    wall[0] -= 3_600_000
    wall[0] += 3_600_000
    steady[0] += 3_600_000
    assert not clock.known


def test_a_clock_set_during_the_question_is_no_answer() -> None:
    wall, steady = [T0], [50]

    async def ask() -> int:
        steady[0] += 100
        wall[0] += 100 - 60_000
        return T0 + 50

    clock = ExchangeClock(ask, wall=lambda: wall[0], steady=lambda: steady[0])
    assert asyncio.run(clock.check())["ok"] is False
    assert not clock.known and clock.due


# ---- log -------------------------------------------------------------------------


def test_the_log_only_grows_and_a_cut_line_is_counted_not_guessed(
    tmp_path: Path,
) -> None:
    now = [T0]
    log = LiveLog(tmp_path, lambda: now[0])
    log.write("start", coin=COIN)
    path = next((tmp_path / "live").glob("*.jsonl"))
    before = path.read_bytes()
    with path.open("ab") as handle:
        handle.write(b'{"kind":"sig')  # the power went
    assert [line and line["kind"] for line in read_lines(path)] == ["start"]
    log = LiveLog(tmp_path, lambda: now[0])
    log.write("signal", id="a")
    assert path.read_bytes().startswith(before + b'{"kind":"sig\n')
    assert [line and line["kind"] for line in read_lines(path)] == [
        "start",
        None,
        "signal",
    ]
    now[0] += 86_400_000
    log.write("signal", id="b")
    assert len(list((tmp_path / "live").glob("*.jsonl"))) == 2


def test_a_damaged_state_is_refused(tmp_path: Path) -> None:
    log = LiveLog(tmp_path, lambda: T0)
    assert log.load_state(COIN, "RECORD a") is None
    log.save_state(COIN, "RECORD a", '{"minute": 1}')
    assert log.load_state(COIN, "RECORD a") == '{"minute": 1}'
    assert log.load_state(COIN, "RECORD b") is None  # another run's state
    path = tmp_path / "live" / f"state-{COIN}.json"
    path.write_text(path.read_text().replace('minute\\": 1', 'minute\\": 2'))
    with pytest.raises(StateUnreadable):
        log.load_state(COIN, "RECORD a")
