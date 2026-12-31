"""The exchange's public figures of one day, for the daily check (readings note 1,
#516 issuecomment-8232084375). SYNTHETIC exchange only."""

from __future__ import annotations

import asyncio
import json
from datetime import date
from pathlib import Path
from typing import Any

import httpx
import pytest
from order_flow_exchange import MINUTE, Exchange, QuickLoop
from test_order_flow_program_516 import at, failed_break, kind, play, write_start
from trading_platform_api.order_flow_live import day_files
from trading_platform_api.order_flow_live.feed import PublicRequests, RequestFailed
from trading_platform_api.order_flow_live.log import LiveLog
from trading_platform_api.research import flow_paper_day

BTC, ETH = "BTCUSDT", "ETHUSDT"
HOUR = 60 * MINUTE


class Holes(Exchange):
    """An exchange that leaves things out of correct answers."""

    def __init__(self, start: int) -> None:
        super().__init__(start, {})
        self.no_candle: dict[tuple[str, str, int], int] = {}  # which: until when
        self.no_payment: set[tuple[str, int]] = set()
        self.paid_at: list[int] = []  # more payments than every 8 hours

    def _body(self, path: str, asked: Any) -> Any:
        rows = super()._body(path, asked)
        if path.endswith("klines"):
            coin, interval = asked["symbol"], asked["interval"]
            gone = self.no_candle
            return [
                row
                for row in rows
                if gone.get((coin, interval, row[0]), 0) <= self.now()
            ]
        if path.endswith("fundingRate"):
            since, until = int(asked["startTime"]), int(asked["endTime"])
            more = [one for one in self.paid_at if since <= one <= until]
            rows = sorted(
                rows + [rows[0] | {"fundingTime": one} for one in more],
                key=lambda row: row["fundingTime"],
            )
            return [
                row
                for row in rows
                if (row["symbol"], row["fundingTime"]) not in self.no_payment
            ]
        return rows


def save(root: Path, exchange: Exchange, day: str, now: str) -> dict[str, Any]:
    exchange.start = at(*now.split(" "))

    async def go() -> Any:
        requests = PublicRequests(httpx.MockTransport(exchange.answer))
        one, log = date.fromisoformat(day), LiveLog(root, exchange.now)
        return await day_files.save_day(root, requests, (BTC, ETH), one, log)

    with asyncio.Runner(loop_factory=QuickLoop) as runner:
        runner.run(go())
    return read(root, day)


def read(root: Path, day: str) -> dict[str, Any]:
    body: dict[str, Any] = json.loads((root / "exchange" / f"{day}.json").read_text())
    return body


def test_a_candle_that_is_not_given_is_marked_and_comes_later(tmp_path) -> None:
    exchange = Holes(0)
    lost = at("2027-02-10", "08:00")
    exchange.no_candle[BTC, "4h", lost] = at("2027-02-13", "12:00")
    said = "4h candle of BTCUSDT at 2027-02-10 08:00 UTC is missing"
    # Within a day of the day's end it is asked for again, not marked.
    for now in ("2027-02-11 00:10", "2027-02-11 23:59"):
        with pytest.raises(RequestFailed, match=said):
            save(tmp_path, exchange, "2027-02-10", now)
    # A failure of the network proves nothing, whatever the time.
    exchange.refuse["/fapi/v1/klines"] = 1
    with pytest.raises(RequestFailed, match="HTTP 500"):
        save(tmp_path, exchange, "2027-02-10", "2027-02-12 00:00")
    assert not (tmp_path / "exchange").exists()

    first = save(tmp_path, exchange, "2027-02-10", "2027-02-12 00:00")
    rows = first["candles_4h"][BTC]
    assert [row["start"] for row in rows] == [lost + k * 4 * HOUR for k in range(-2, 4)]
    assert rows[2] == {"start": lost, "missing": True}
    assert not [row for row in rows + first["candles_4h"][ETH] if "missing" in row][1:]

    nothing: dict[str, Any] = {BTC: [], ETH: []}
    kept = (tmp_path / "exchange" / "2027-02-10.json").read_bytes()
    second = save(tmp_path, exchange, "2027-02-11", "2027-02-12 00:10")
    assert second["late_candles_4h"] == first["late_candles_4h"] == nothing
    third = save(tmp_path, exchange, "2027-02-13", "2027-02-14 00:10")
    assert [row["start"] for row in third["late_candles_4h"][BTC]] == [lost]
    assert {"high", "low", "close"} <= set(third["late_candles_4h"][BTC][0])
    # The check uses it from the moment it was received.
    known = third["late_candles_4h"][BTC][0]["known_at"]
    assert at("2027-02-14", "00:10") <= known < at("2027-02-14", "00:11")
    # Lane R's reader of the daily check takes these files as they are.
    folder, day = tmp_path / "exchange", 24 * HOUR
    marked = flow_paper_day.read_public(folder, [lost // day * day])
    assert marked.not_given == [{"coin": BTC, "start": lost}]
    assert not marked.interval_not_certain
    came = flow_paper_day.read_public(folder, [at("2027-02-13")])
    assert [(k, c.start) for k, c in came.late[BTC]] == [(known, lost)]
    assert came.not_given == [] and came.late[ETH] == []
    # Named once, also if an older day's file is only saved now.
    for day in ("2027-02-12", "2027-02-14"):
        body = save(tmp_path, exchange, day, "2027-02-15 00:10")
        assert body["late_candles_4h"] == nothing
    assert (tmp_path / "exchange" / "2027-02-10.json").read_bytes() == kept


def test_btcs_close_is_never_marked_as_missing(tmp_path) -> None:
    exchange = Holes(0)
    exchange.no_candle[BTC, "1d", at("2027-02-10")] = at("2028-01-01")
    with pytest.raises(RequestFailed, match="1d candle of BTCUSDT"):
        save(tmp_path, exchange, "2027-02-10", "2027-02-20 00:00")


def test_every_regular_payment_must_be_there(tmp_path) -> None:
    exchange = Holes(0)
    exchange.no_payment.add((ETH, at("2027-02-10", "08:00")))
    for now in ("2027-02-11 00:10", "2027-02-20 00:00"):
        with pytest.raises(RequestFailed, match="ETHUSDT at 2027-02-10 08:00 UTC"):
            save(tmp_path, exchange, "2027-02-10", now)
    exchange.no_payment.clear()
    body = save(tmp_path, exchange, "2027-02-10", "2027-02-20 00:00")
    assert [(one["coin"], one["at"]) for one in body["funding"]] == [
        (coin, at("2027-02-10", clock))
        for coin in (BTC, ETH)
        for clock in ("00:00", "08:00", "16:00")
    ]
    # Neither coin is in the exchange's list: said so, and no number made up.
    assert body["funding_interval_hours"] == {BTC: None, ETH: None}
    assert body["funding_interval_asked_at"] == at("2027-02-11", "00:10")


def test_a_shorter_interval_from_the_exchanges_list(tmp_path) -> None:
    """The first list asked for a day counts for that day, also when its file waits for
    long and the list has changed meanwhile."""
    exchange = Holes(0)
    exchange.paid_every = {ETH: 4}
    said = "ETHUSDT at 2027-02-10 04:00 UTC"
    exchange.refuse["/fapi/v1/fundingInfo"] = 1
    with pytest.raises(RequestFailed, match="HTTP 500"):
        save(tmp_path, exchange, "2027-02-10", "2027-02-11 00:10")
    with pytest.raises(RequestFailed, match=said):
        save(tmp_path, exchange, "2027-02-10", "2027-02-11 23:55")
    exchange.paid_every = {}
    with pytest.raises(RequestFailed, match=said):
        save(tmp_path, exchange, "2027-02-10", "2027-02-20 00:00")
    exchange.paid_at = [at("2027-02-10", f"{hour:02}:00") for hour in (4, 12, 20)]
    body = save(tmp_path, exchange, "2027-02-10", "2027-02-21 00:00")
    assert len([one for one in body["funding"] if one["coin"] == ETH]) == 6
    assert body["funding_interval_hours"] == {BTC: None, ETH: 4}
    asked = body["funding_interval_asked_at"]
    assert at("2027-02-11", "23:55") <= asked < at("2027-02-11", "23:56")


def test_a_list_asked_days_later_says_nothing_about_that_day(tmp_path) -> None:
    """The computer was off: the three times of the note are enough, and the file says
    what the list said and when."""
    exchange = Holes(0)
    exchange.paid_every = {ETH: 4}
    body = save(tmp_path, exchange, "2027-02-10", "2027-02-12 00:10")
    assert len(body["funding"]) == 6
    assert body["funding_interval_hours"] == {BTC: None, ETH: 4}
    assert body["funding_interval_asked_at"] == at("2027-02-12", "00:10")
    read_by = flow_paper_day.read_public(tmp_path / "exchange", [at("2027-02-10")])
    assert read_by.interval_not_certain == [BTC, ETH]
    # At exactly a day after the day's end both sides still ask for them.
    with pytest.raises(RequestFailed, match="2027-02-09 04:00"):
        save(tmp_path, exchange, "2027-02-09", "2027-02-11 00:00")


@pytest.mark.parametrize("hours", [0, 3, 12, 48, "8", None])
def test_an_interval_that_does_not_read_is_refused(tmp_path, hours) -> None:
    exchange = Holes(0)
    exchange.paid_every = {ETH: hours}
    with pytest.raises(RequestFailed, match="payment intervals"):
        save(tmp_path, exchange, "2027-02-10", "2027-02-11 00:10")


def test_one_coins_missing_candle_stops_nothing_else(tmp_path) -> None:
    """From 06:30 to 06:32 there is no connection and no 1m candle: neither coin's own
    4h candle is whole at 08:00. The exchange gives BTC's only from 08:30 on."""
    write_start(tmp_path)
    exchange = Holes(at("2027-02-10", "05:00"))
    start, back = at("2027-02-10", "04:00"), at("2027-02-10", "08:30")
    lost = at("2027-02-10", "06:30")
    exchange.down.append((lost, lost + 2 * MINUTE))
    for coin in (BTC, ETH):
        for minute in range(lost - MINUTE, lost + 4 * MINUTE, MINUTE):
            exchange.no_candle[coin, "1m", minute] = at("2028-01-01")
    exchange.no_candle[BTC, "4h", start] = back
    exchange.no_payment.add((ETH, at("2027-02-09", "08:00")))
    log = play(tmp_path, exchange, back + 2 * MINUTE)
    taken = {one["coin"]: one for one in kind(log, "candle_taken")}
    # One line each, and none for the 900 candles of the lead-in.
    assert len(kind(log, "candle_taken")) == 2
    assert {one["start"] for one in taken.values()} == {start}
    eight = at("2027-02-10", "08:00")
    assert eight < taken[ETH]["taken_at"] < eight + MINUTE
    assert back <= taken[BTC]["taken_at"] < back + MINUTE
    assert [one["reason"] for one in kind(log, "candle_not_given")] == [
        "the 4h candle of BTCUSDT at 2027-02-10 04:00 UTC is missing"
    ]
    # Yesterday's file waits for its payment; the day before has its own already.
    assert [one["day"] for one in kind(log, "exchange_day_saved")] == ["2027-02-08"]
    assert kind(log, "failed") == []


@pytest.mark.parametrize("lead_in_saved", [True, False])
def test_a_lost_state_with_a_hole_in_the_last_150_days(tmp_path, lead_in_saved) -> None:
    """In the middle of the record it goes on with what there is (readings note 1, B2:
    OF2 alone is silent). Before the first start it waits for the whole lead-in."""
    write_start(tmp_path)
    exchange = Holes(at("2027-02-20", "05:00"))
    exchange.shapes = failed_break(at("2027-02-20", "06:00"))
    exchange.no_candle[BTC, "4h", at("2027-02-15", "08:00")] = at("2028-01-01")
    if lead_in_saved:
        (tmp_path / "exchange").mkdir()
        (tmp_path / "exchange" / "lead-in-2027-02-10.json").write_text("{}")
    log = play(tmp_path, exchange, at("2027-02-20", "06:10"))
    said = "the 4h candle of BTCUSDT at 2027-02-15 08:00 UTC is missing"
    name = "candle_not_given" if lead_in_saved else "request_failed"
    assert [one["reason"] for one in kind(log, name)] == [said]
    assert len(kind(log, "signal")) == (1 if lead_in_saved else 0)
    assert kind(log, "failed") == []
