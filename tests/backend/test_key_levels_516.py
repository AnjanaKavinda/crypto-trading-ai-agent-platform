"""The engine's key levels for the desk (#516, owner-answer:key-levels-overlay).

Every candle and price here is SYNTHETIC and no network call is made. The levels
served must be the practice engine's own, and its signals must not change.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
from dataclasses import replace
from datetime import datetime, timedelta
from typing import Any

import pytest
from test_practice_signals_516 import (
    A_BAR,
    B_BAR,
    NOON,
    URL,
    D,
    FakeSource,
    FakeStore,
    M,
    bar,
    market,
    practice,
    series,
    serve,
    steady,
)
from trading_platform_api.docker_local import (
    ORIGINLESS_GET_PATHS,
    ORIGINLESS_GET_PATTERNS,
)
from trading_platform_api.practice_signals import engine, rules
from trading_platform_api.practice_signals.document import number
from trading_platform_api.practice_signals.key_levels import FORMING_LABEL, uses
from trading_platform_api.practice_signals.rules import Bar

V1 = rules.RULES_VERSION

LEVELS_URL = f"{URL}/levels"
NOW = NOON + timedelta(seconds=25)
TODAY = NOON.replace(hour=0)
# What the engine stored, logged and watched on these SYNTHETIC candles, hashed on
# ``dev`` (cedb7e7) before this change.
BEFORE = "aadb072dc6ed89e64b2d75a63d70271a47fe331c4e7dc29ec08af8df70269982"  # pragma: allowlist secret # noqa: E501


def with_today() -> dict[str, list[Bar]]:
    data = market()
    data["1m"] += steady("1m", TODAY, NOON, 99, 112)
    return data


def read(
    source: FakeSource, *, work: bool = True, now: datetime = NOW, **state: Any
) -> dict[str, Any]:
    """One engine start on ``source``, then one read; the read asks for nothing."""
    client, clock = serve(FakeStore(), source, NOW)
    worker = client.app.state.practice_engine
    if work:
        asyncio.run(worker._track_now())
    # The test app has the engine switched off; here it counts as running.
    for name, value in {"practice_disabled_reason": None, **state}.items():
        setattr(client.app.state, name, value)
    clock[0], asked = now, len(source.asked)
    with client:
        answer = client.get(LEVELS_URL, params={"coin": "BTCUSDT"})
    assert answer.status_code == 200 and len(source.asked) == asked
    return answer.json()


def no_numbers(item: dict[str, Any]) -> bool:
    return (
        item["status"] == item["today_forming"]["status"] == "UNAVAILABLE"
        and item["levels"] == item["left_out"] == item["today_forming"]["levels"] == []
    )


def test_the_signals_are_byte_identical_to_before() -> None:
    found = []
    for missing in (None, "48 hours", "prior day"):
        data = market()
        if missing == "48 hours":
            del data["15m"][700]
        if missing == "prior day":
            data["1m"].pop()
        kept = FakeStore()
        # v1 is still byte-identical (the v2 switch-over changes no v1 rule).
        worker, _ = practice(FakeSource(data), NOW, kept, rules_version=V1)
        asyncio.run(worker._track_now())
        asyncio.run(worker.run(NOON - M))
        stored = {key: item.document for key, item in kept.items.items()}
        assert len(stored) == 1
        found.append([stored, worker.last_run, list(worker.gaps), worker.watching])
    text = json.dumps(found, default=str, sort_keys=True)
    assert hashlib.sha256(text.encode()).hexdigest() == BEFORE


def test_the_levels_served_are_the_engines_own() -> None:
    body = read(FakeSource(with_today()))
    (item,) = body["items"]
    worker, _ = practice(FakeSource(with_today()), NOW)
    own, digests = asyncio.run(worker._levels("BTCUSDT", NOON))
    served = {level["name"]: level for level in item["levels"]}
    assert {name: level["price"] for name, level in served.items()} == {
        name: number(price) for name, price in own.items()
    }
    assert list(served) == list(rules.LEVEL_NAMES) and len(served) == 12
    assert item["status"] == "CURRENT" and item["reason"] is None
    assert item["left_out"] == [] and body["as_of"] == "2026-12-16T12:00:00Z"
    periods = {
        "prior_day": ("2026-12-15T00:00:00Z", "2026-12-16T00:00:00Z"),
        "hours48": ("2026-12-14T12:00:00Z", "2026-12-16T12:00:00Z"),
        "prior_week": ("2026-12-07T00:00:00Z", "2026-12-14T00:00:00Z"),
    }
    for name, level in served.items():
        group = name.rpartition("_")[0]
        assert level["group"] == group and level["calculation"] and level["label"]
        assert (level["period"]["start"], level["period"]["end"]) == periods[group]
        assert level["inputs_sha256"] == digests[f"{group}_sha256"]
        assert level["used_by"] == uses(name)


def test_the_levels_served_are_those_a_signal_stored() -> None:
    kept = FakeStore()
    worker, clock = practice(FakeSource(with_today()), NOW, kept)
    asyncio.run(worker.run(NOON - M))
    (stored,) = kept.items.values()
    # The signal's setup candle opened at 11:00: prior day and week are the same.
    served = worker.key_levels["coins"]["BTCUSDT"]["levels"]
    for name, price in stored.document["inputs"]["levels"].items():
        if not name.startswith("hours48"):
            assert number(served[name]) == price


@pytest.mark.parametrize("name", rules.LEVEL_NAMES)
@pytest.mark.parametrize("side", ["LONG", "SHORT"])
def test_what_uses_a_level_is_what_the_rules_do(name: str, side: str) -> None:
    """Candles that fit each setup at 100, and one level there: does it trigger?"""
    fits = {
        "S1": (A_BAR, B_BAR),
        "S2": (bar(105, 105, 98, "100.5"),),
        "S3": (bar("101.5", "101.5", 100, 100, 200, "-0.1"),),
    }
    alone = {name: D(100)} if side == "LONG" else rules.mirror_levels({name: D(-100)})
    said = uses(name)
    for setup, last in fits.items():
        found = rules.find(setup, series(*last), alone)
        assert (found is not None) == any(
            use["setup"] == setup and side in use["sides"] for use in said["trigger"]
        ), setup
    anywhere = rules.find("S1", series(A_BAR, B_BAR), {"prior_day_low": D(100)})
    assert anywhere is not None
    (seen,) = alone
    near = rules.level_part(anywhere, side, {seen: D("100.1")})["points"] == 2
    everyone = [{"setup": s, "sides": ["LONG", "SHORT"]} for s in rules.SETUPS]
    assert said["second_level"] == (everyone if near else [])
    short = replace(anywhere, high=D(-100), low=D(-102), atr=D(0), level=D(-102))
    long = replace(anywhere, high=D(100), low=D(98), atr=D(0))
    plan = rules.make_plan(
        "BTCUSDT",
        side,
        long if side == "LONG" else short,
        {seen: D(104) if side == "LONG" else D(-96)},
        D("0.1"),
    )
    assert isinstance(plan, rules.Plan) and said["target"] == everyone


def test_a_period_with_missing_data_gives_a_reason_and_no_price() -> None:
    def left_out(data: dict[str, list[Bar]]) -> dict[str, str]:
        (item,) = read(FakeSource(data))["items"]
        assert item["status"] == "CURRENT"
        names = {level["name"] for level in item["levels"]}
        out = {level["name"]: level["reason"] for level in item["left_out"]}
        assert names | set(out) == set(rules.LEVEL_NAMES) and not names & set(out)
        assert all("price" not in level for level in item["left_out"])
        return out

    data = with_today()
    del data["1m"][5]
    assert left_out(data) == dict.fromkeys(
        rules.DAY_LEVELS, "MISSING_DATA: the prior day is not complete"
    )
    data = with_today()
    del data["15m"][3]
    out = left_out(data)
    assert all(name.startswith("prior_week") for name in out) and len(out) == 5
    data = with_today()
    del data["15m"][-20]
    assert left_out(data) == dict.fromkeys(
        ("hours48_high", "hours48_low"), "MISSING_DATA: 15m candles have a gap"
    )


def test_stale_failed_or_switched_off_gives_a_reason_and_no_numbers() -> None:
    def reason(source: FakeSource, **how: Any) -> str:
        (item,) = read(source, **how)["items"]
        assert no_numbers(item)
        return item["reason"]

    fresh = FakeSource(with_today())
    assert read(fresh, now=NOON + 30 * M)["items"][0]["status"] == "CURRENT"
    late = reason(fresh, now=NOON + 30 * M + timedelta(seconds=1))
    assert late.startswith("STALE: computed at 2026-12-16T12:00:00Z")
    assert reason(fresh, work=False).startswith("NOT_COMPUTED_YET")
    off = reason(fresh, practice_disabled_reason="not enabled")
    assert off == "ENGINE_OFF: not enabled"
    failing = FakeSource(with_today())
    failing.fail = engine.SourceError("HTTP 503")
    assert reason(failing) == "MISSING_DATA: HTTP 503"


def test_yesterdays_levels_are_not_served_after_utc_midnight() -> None:
    client, clock = serve(FakeStore(), FakeSource(with_today()), NOW)
    client.app.state.practice_disabled_reason = None
    worker = client.app.state.practice_engine
    asyncio.run(worker._track_now())
    midnight = TODAY + timedelta(days=1)
    for kept in (worker.key_levels, worker.forming):
        kept["as_of"] = midnight - 15 * M
    with client:
        clock[0] = midnight - M
        (item,) = client.get(LEVELS_URL).json()["items"]
        assert item["status"] == "CURRENT"
        clock[0] = midnight
        (item,) = client.get(LEVELS_URL).json()["items"]
    assert no_numbers(item) and "before the current UTC day" in item["reason"]


def test_todays_levels_are_flagged_as_still_forming() -> None:
    (item,) = read(FakeSource(with_today()))["items"]
    forming = item["today_forming"]
    today = rules.volume_profile(steady("1m", TODAY, NOON, 99, 112))
    assert {level["name"]: level["price"] for level in forming["levels"]} == {
        "today_high": "112",
        "today_low": "99",
        "today_poc": number(today.poc),
    }
    assert forming["label"] == FORMING_LABEL and forming["used_by_signals"] is False
    assert "never used by signals" in FORMING_LABEL and forming["status"] == "FORMING"
    assert all("used_by" not in level for level in forming["levels"])
    assert forming["levels"][0]["period"] == {
        "start": "2026-12-16T00:00:00Z",
        "end": "2026-12-16T12:00:00Z",
    }


def test_incomplete_forming_candles_leave_the_signal_levels_alone() -> None:
    data = with_today()
    del data["1m"][-5]
    (item,) = read(FakeSource(data))["items"]
    assert item["status"] == "CURRENT" and len(item["levels"]) == 12
    assert item["today_forming"]["status"] == "UNAVAILABLE"
    assert item["today_forming"]["levels"] == []
    assert "not complete" in item["today_forming"]["reason"]
    worker, _ = practice(FakeSource(data), NOW)
    asyncio.run(worker.form(TODAY))
    assert worker.forming["failed"] == {"BTCUSDT": "the UTC day has just started"}


@pytest.mark.parametrize(
    "error, reason",
    [
        (engine.Throttled("HTTP 429"), "the exchange asked for fewer requests"),
        (engine.SourceError("HTTP 503"), "HTTP 503"),
        (RuntimeError("bug"), "RuntimeError"),
    ],
)
def test_a_failed_forming_read_changes_nothing_else(
    error: Exception, reason: str
) -> None:
    class NoToday(FakeSource):
        async def bars(self, coin: str, timeframe: str, *period: Any) -> list[Bar]:
            if timeframe == "1m" and period[0] == TODAY:
                raise error
            return await super().bars(coin, timeframe, *period)

    def ran(source: FakeSource) -> tuple[Any, list[Any]]:
        kept = FakeStore()
        worker, _ = practice(source, NOW, kept)
        asyncio.run(worker.run(NOON - M))
        stored = [item.document for item in kept.items.values()]
        return worker, [stored, worker.last_run, list(worker.gaps), worker.watching]

    worker, same = ran(NoToday(with_today()))
    assert same == ran(FakeSource(with_today()))[1]
    assert worker.forming["failed"] == {"BTCUSDT": reason}


def test_slow_forming_reads_are_given_up(monkeypatch: pytest.MonkeyPatch) -> None:
    class Slow(FakeSource):
        async def bars(self, *_: Any) -> list[Bar]:
            await asyncio.sleep(5)
            return []

    monkeypatch.setattr(engine, "FORMING_SECONDS", 0.01)
    worker, _ = practice(Slow({}), NOW)
    asyncio.run(worker.form(NOON))
    assert worker.forming["failed"] == {"BTCUSDT": "not read in time"}


def test_a_throttled_run_asks_for_nothing_more() -> None:
    source = FakeSource(with_today())
    source.fail = engine.Throttled("HTTP 429")
    worker, _ = practice(source, NOW)
    asyncio.run(worker.run(NOON - M))
    assert len(source.asked) == 1 and worker.forming is None


def test_only_a_read_of_known_coins_passes_the_local_gate() -> None:
    assert LEVELS_URL in ORIGINLESS_GET_PATHS
    assert not any(p.fullmatch(LEVELS_URL) for p in ORIGINLESS_GET_PATTERNS)
    client, _ = serve(FakeStore())
    with client:
        assert client.get(LEVELS_URL, params={"coin": "NOPE"}).status_code == 422
        assert client.post(LEVELS_URL).status_code in (403, 405)
