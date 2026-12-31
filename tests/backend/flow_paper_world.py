"""SYNTHETIC days for the tests of the daily check: a made-up market of three days,
written by the recorder's own store, and a direct engine beside it."""

from __future__ import annotations

import json
from collections import deque
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from functools import cache
from pathlib import Path
from tempfile import mkdtemp
from typing import Any

from flow_paper_made_up import (
    END,
    HIGH,
    LEAD,
    LOW,
    MID,
    START,
    Market,
    raw,
)
from trading_platform_api.recorder.storage import RecorderStore
from trading_platform_api.research import flow_paper_day as days
from trading_platform_api.research.flow_paper_engine import Engine, Settings
from trading_platform_api.research.flow_paper_events import (
    COINS,
    DAY,
    FOUR_HOURS,
    MINUTE,
    BtcClose,
    Candle4h,
    Change,
    Event,
    Funding,
    Gap,
    OrderRules,
    Picture,
    Trade,
)

D = Decimal
SETTINGS = Settings(START, END)
HOUR = 60 * MINUTE
FIRST = LEAD - HOUR
COMMIT = "0" * 40


def rules_of(day: str) -> OrderRules:
    return OrderRules(day, D("0.1"), D("0.001"), D("0.001"), D(100))


def record(root: Path, events: list[tuple[str, Event]]) -> None:
    """Both coins' events through the recorder's own store, 40 ms after their time."""
    chosen = [(c, e) for c, e in events if isinstance(e, Trade | Change | Picture)]
    chosen.sort(key=lambda one: one[1].at)
    last = chosen[-1][1].at
    store = RecorderStore(root, lambda: datetime.fromtimestamp(last / 1000 + 9, UTC))
    for coin, event in chosen:
        conn, msg = raw(event, coin)
        store.write("usdm", conn, json.dumps(msg), event.at + 40)
        if event.id % 50 == 0 if isinstance(event, Trade) else False:
            mark = {"stream": f"{coin.lower()}@markPrice@1s", "data": {"E": event.at}}
            store.write("usdm", "usdm-market", json.dumps(mark), event.at + 40)
    store.close_all()


def public_day(folder: Path, day: int, rate: str = "0.0001") -> None:
    name = datetime.fromtimestamp(day / 1000, UTC).strftime("%Y-%m-%d")
    rules = {
        "tick": "0.1",
        "lot": "0.001",
        "smallest_quantity": "0.001",
        "market_lot": "0.001",
        "market_smallest_quantity": "0.001",
        "smallest_order_usdt": "100",
    }
    candles = [
        {
            "start": day + k * FOUR_HOURS,
            "high": "90010",
            "low": "89990",
            "close": "90000",
        }
        for k in range(6)
    ]
    body = {
        "format": "order-flow-paper-exchange-day-v1",
        "day": name,
        "order_rules": {
            "asked_at": day + 5 * MINUTE,
            "BTCUSDT": rules,
            "ETHUSDT": rules,
        },
        "funding": [
            {
                "coin": coin,
                "at": day + 8 * k * 60 * MINUTE,
                "rate": rate,
                "mark": "90000",
            }
            for coin in ("BTCUSDT", "ETHUSDT")
            for k in range(3)
        ],
        "funding_asked_at": day + DAY + 10 * MINUTE,
        "funding_interval_hours": {"BTCUSDT": None, "ETHUSDT": 8},
        "funding_interval_asked_at": day + DAY + 10 * MINUTE,
        "btc_close": "90000",
        "candles_4h": {"BTCUSDT": candles, "ETHUSDT": candles},
    }
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f"{name}.json").write_text(json.dumps(body))


def lead_in(folder: Path, until: int, start: int = START) -> None:
    """150 days of 4h candles up to ``until``: level, then 10% up at the end."""
    candles = []
    for k in range(900):
        price = MID * (D("0.90") if k < 890 else 1)
        candles.append(
            {
                "start": until - (900 - k) * FOUR_HOURS,
                "high": str(price + 5),
                "low": str(price - 5),
                "close": str(price),
            }
        )
    closes = [
        {
            "day": datetime.fromtimestamp((until - k * DAY) / 1000, UTC).strftime(
                "%Y-%m-%d"
            ),
            "close": str(MID - k),
        }
        for k in range(40, 0, -1)
    ]
    body = {
        "format": "order-flow-paper-lead-in-v1",
        "candles_4h": {"BTCUSDT": candles, "ETHUSDT": candles},
        "btc_closes": closes,
    }
    folder.mkdir(parents=True, exist_ok=True)
    name = datetime.fromtimestamp(start / 1000, UTC).strftime("%Y-%m-%d")
    (folder / f"lead-in-{name}.json").write_text(json.dumps(body))


class Told(Market):
    """A direct engine that gets the public figures at their time, as the check does."""

    def __init__(self, coin: str) -> None:
        super().__init__(Engine(coin, SETTINGS), FIRST)
        self.coin = coin
        given: list[tuple[int, Event]] = []
        for k in range(12):
            at = START - DAY + k * 8 * HOUR
            given.append((at, Funding(at, D("0.0001"), D(90000))))
        for k, name in enumerate(("2027-02-09", "2027-02-10", "2027-02-11")):
            at = START - DAY + k * DAY + 5 * MINUTE
            given.append((at, rules_of(name)))
        self.public = deque(sorted(given, key=lambda one: one[0]))

    def give(self, event: Event) -> None:
        at = event.since if isinstance(event, Gap) else getattr(event, "at", 0)
        while at and self.public and self.public[0][0] <= at:
            self.facts += self.engine.take(self.public.popleft()[1])
        super().give(event)

    def end(self) -> None:
        """The recorder takes a new picture of the book every hour."""
        super().end()
        if self.now % HOUR == 0:
            self.book(self.now + 100)


@dataclass
class World:
    root: Path  # the raw copy
    run: Path
    direct: dict[str, Told]

    def check(self, **more: Any) -> Path:
        source = days.Source(self.root)
        return days.check_day(self.run, source, SETTINGS, COMMIT, "s" * 64, **more)


def told(coin: str, files: Path) -> Told:
    m = Told(coin)
    lead = json.loads((files / "lead-in-2027-02-10.json").read_text())
    for row in lead["candles_4h"][coin]:
        m.engine.take(
            Candle4h(row["start"], D(row["high"]), D(row["low"]), D(row["close"]))
        )
    for row in lead["btc_closes"]:
        m.engine.take(BtcClose(row["day"], D(row["close"])))
    for day in ("2027-02-09", "2027-02-10", "2027-02-11"):
        m.engine.take(BtcClose(day, D(90000)))
    m.engine.take(rules_of("2027-02-08"))
    m.give(Gap("trades", FIRST, FIRST, "NO_EARLIER_TRADE"))
    m.trade(0, MID)
    m.book(m.now)
    m.fresh(m.now + 100)
    return m


@cache
def made_up_world() -> World:
    """Three days and a half. BTC: a failed break at 04:00 that runs into its stop,
    and one the next day; ETH: a break that holds, and a hole while it is open."""
    base = Path(mkdtemp(prefix="made-up-"))
    run = base / "run"
    files = run / "exchange"
    lead_in(files, LEAD)
    for k in range(-1, 3):
        public_day(files, START + k * DAY)
    direct = {coin: told(coin, files) for coin in COINS}
    for m in direct.values():
        m.calm(660)
        m.bar(HIGH, LOW, MID)
        m.calm(int((START - m.now) / MINUTE))
    btc, eth = direct["BTCUSDT"], direct["ETHUSDT"]
    btc.calm(240)
    btc.bar(90005, 89880, 89890, sell="3")
    btc.bar(89899, 89875, 89895, sell="5")
    btc.bar(89950, 89885, 89940)
    btc.calm(30)
    btc.bar(90000, 89100, 89200)  # through the close stops only
    btc.calm(int((START + DAY - btc.now) / MINUTE), D(89600))
    btc.calm(300, D(89600))
    eth.calm(300)
    eth.bar(90005, 89880, 89890, sell="5")
    eth.bar(89899, 89870, 89880)
    eth.book(eth.now + 100, MID, "0.9")
    eth.bar(89890, 89860, 89870)
    eth.calm(20, D(89850))
    eth.trade(1, 89850)
    eth.give(Gap("trades", eth.now + 1000, eth.now + 21_000, "TRADE_NUMBER_JUMP"))
    eth.number += 5
    eth.trade(21, 89850)
    eth.fresh(eth.now + 59_900)
    eth.end()
    eth.calm(int((START + DAY - eth.now) / MINUTE), D(89850))
    eth.calm(300, D(89850))
    for m in direct.values():
        m.calm(int((START + 2 * DAY - m.now) / MINUTE) + 90, D(89700))
    record(base / "raw", [(m.coin, e) for m in direct.values() for e in m.events])
    made = World(base / "raw", run, direct)
    for _ in range(3):
        made.check()
    return made
