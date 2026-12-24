"""Practice signals v2: v1 with rule C targets, adopted for comfort (#516).

Every candle, price, signal and outcome here is SYNTHETIC and no network call is
made: nothing is market data or a real result.
"""

from __future__ import annotations

import asyncio
import re
from dataclasses import replace
from datetime import timedelta
from decimal import ROUND_FLOOR, Decimal
from typing import Any

import pytest
from test_practice_signals_516 import (
    A_BAR,
    B_BAR,
    LEVELS,
    NOON,
    REPO,
    URL,
    FakeSource,
    FakeStore,
    close,
    filled,
    find,
    found_with,
    made,
    market,
    practice,
    serve,
)
from trading_platform_api.practice_alerts import signal_changes
from trading_platform_api.practice_signals import document, engine, rules, rules_v2
from trading_platform_api.practice_signals.rules import Bar, Plan, Track

D = Decimal
M = timedelta(minutes=1)
V1, V2 = rules.RULES_VERSION, rules_v2.VERSION
NOTE = (
    "Experimental: lost money on average in past data. Target rule chosen for"
    " comfort. Not shown to earn more than v1."
)
SHAPE = (
    "A target about 0.4R away needs roughly three wins in four to break even after"
    " costs; rule C won 69.8% in the 2025–2026 test."
)
# v1's rules hash before v2 existed: v1 is not changed by v2.
V1_SHA256 = "ff7b57afd5fb69ac79f9aecb88b7e31999275194448d2f22a826095e049450bc"  # pragma: allowlist secret


def made_v2(n: int = 0, **change: Any) -> dict[str, Any]:
    """``made`` with a v2 plan: entry 100, stop 98, rule C target 100.84."""
    item = made(n, **change)
    found = replace(find("S1", A_BAR, B_BAR), flow=((True, "a"), (True, "b")))
    plan = Plan(
        "LONG",
        D(100),
        D(98),
        D("100.84"),
        rules_v2.TARGET_NAME,
        (),
        D(99),
        D("0.42"),
        D("0.02"),
        D("0.0016"),
        D("0.08"),
    )
    return document.build(
        coin=item["coin"],
        timeframe=item["timeframe"],
        closed_at=document.parse(item["candle_close_time"]),
        created_at=document.parse(item["created_at"]),
        found=found,
        plan=plan,
        parts=item["strength"]["parts"],
        bars=[A_BAR, B_BAR],
        levels=LEVELS,
        trends={"4h": "DOWN", "1d": "UP"},
        tick=D("0.1"),
        sources={"history_sha256": "0" * 64},
        rules_version=V2,
    )


# ---- the written rules ---------------------------------------------------------------------


def test_the_v2_document_and_the_code_hold_the_same_rule() -> None:
    text = (REPO / "docs/research/practice-signals-v2.md").read_text("utf-8")
    table = text.split("## 2.")[1].split("## 3.")[0]
    written = dict(
        re.findall(r"^\| (S[123] (?:15m|1h|4h)) \| ([0-9.]+) \|$", table, re.M)
    )
    assert written == rules_v2.D_TEXT and len(written) == 9
    entries = dict(
        re.findall(r"^\| ([a-z_0-9]+) \| (.+?) \|$", text.split("## 4.")[1], re.M)
    )
    assert entries.pop("entry") == "value"  # the table's header
    assert entries == {
        name: value
        for name, value in rules_v2.RULES.items()
        if name not in rules.RULES and not name.startswith("d ")
    }
    assert NOTE in text and rules_v2.COMFORT_NOTE == NOTE
    assert SHAPE in text and rules_v2.BREAK_EVEN_NOTE == SHAPE


def test_v2_has_its_own_version_and_hash_and_v1_is_unchanged() -> None:
    assert (V1, V2) == ("practice-signals-v1", "practice-signals-v2")
    assert rules.RULES_SHA256 == V1_SHA256
    assert rules_v2.RULES_SHA256 != V1_SHA256
    assert {k: v for k, v in rules_v2.RULES.items() if k in rules.RULES} == rules.RULES
    assert rules_v2.RULES["target_percentile"] == "30"
    assert engine.CURRENT == V2
    assert document.VERSIONS == {V1: V1_SHA256, V2: rules_v2.RULES_SHA256}


# ---- the plan --------------------------------------------------------------------------------


def named(**levels: Any) -> dict[str, Decimal]:
    return {name: D(1) for name in LEVELS} | {
        name: D(str(price)) for name, price in levels.items()
    }


@pytest.mark.parametrize(
    "timeframe, setup, expected",
    [
        # risk 2: 100 + 0.4312238... x 2 = 100.8624... -> 100.86 (towards entry)
        ("1h", "S2", "100.86"),
        ("15m", "S2", "100.76"),  # 100 + 0.382080078125 x 2 = 100.76416...
        ("4h", "S1", "100.84"),  # 100 + 0.42386... x 2 = 100.8477...
    ],
)
def test_the_target_is_entry_plus_d_times_risk(
    timeframe: str, setup: str, expected: str
) -> None:
    found = replace(found_with(98), setup=setup)
    levels = named(prior_day_vah=103, prior_day_poc=101)
    v1 = rules.make_plan("BTCUSDT", "LONG", found, levels, D("0.01"))
    v2 = rules_v2.make_plan("BTCUSDT", "LONG", found, levels, D("0.01"), timeframe)
    assert isinstance(v1, Plan) and isinstance(v2, Plan)
    assert v2.target == D(expected) and v2.target_name == "rule_c"
    assert v2.reward_to_risk == (D(expected) - 100) / 2
    aim = D(100) + rules_v2.D[f"{setup} {timeframe}"] * 2
    assert v2.target == (aim / D("0.01")).to_integral_value(ROUND_FLOOR) * D("0.01")
    # Everything else is v1's plan, field for field.
    assert replace(v2, target=v1.target, target_name=v1.target_name,
                   reward_to_risk=v1.reward_to_risk) == v1  # fmt: skip


def test_a_short_target_is_the_mirror_rounded_towards_the_entry() -> None:
    long = found_with(98)
    mirrored = replace(long, high=D(-100), low=D(-102), level=-long.level)
    up = rules_v2.make_plan(
        "BTCUSDT", "LONG", long, named(prior_day_vah=103), D("0.01"), "1h"
    )
    real = named(prior_day_vah=97)  # a short's target level, below its entry
    view = {name: -price for name, price in real.items()}  # the mirrored view
    down = rules_v2.make_plan("BTCUSDT", "SHORT", mirrored, view, D("0.01"), "1h")
    assert isinstance(up, Plan) and isinstance(down, Plan)
    # S1 1h, short entry 100, stop 102: 100 - 0.8477... = 99.1522... -> 99.16
    # (towards the entry), the mirror of the long's 100.8477... -> 100.84.
    assert (down.entry, down.stop, down.target) == (D(100), D(102), D("99.16"))
    assert up.target == D("100.84") and down.reward_to_risk == up.reward_to_risk


def test_which_signals_exist_is_v1s_choice() -> None:
    found = found_with(98)
    for levels in (named(prior_day_vah="102.99"), named(prior_day_vah="110.01")):
        assert rules_v2.make_plan(
            "BTCUSDT", "LONG", found, levels, D("0.01"), "1h"
        ) == ("NO_TARGET_LEVEL")
    costly = found_with("98.41")
    levels = named(prior_day_high=105)
    assert rules_v2.make_plan("BTCUSDT", "LONG", costly, levels, D("0.01"), "1h") == (
        "COST_OVER_LIMIT"
    )


# ---- the stored document ---------------------------------------------------------------------


def test_a_v2_document_records_its_version_rule_and_note() -> None:
    v1, v2 = made(), made_v2()
    assert (v2["rules_version"], v2["rules_sha256"]) == (V2, rules_v2.RULES_SHA256)
    assert v2["signal_id"] != v1["signal_id"]  # each version has its own ids
    assert (v2["target_note"], v2["break_even_note"]) == (NOTE, SHAPE)
    assert v2["plan"]["target_level"] == "rule_c"
    assert v2["plan"]["target_rule"] == {
        "rule": "C",
        "d": "0.4238618524332810047095761381",
        "percentile": "30",
        "targets_freeze_sha256": rules_v2.TARGETS_FREEZE_SHA256,
    }
    assert v2["words"]["target"].startswith("100.84, rule C: 0.42 times the risk")
    assert document.track_plan(v2).target == D("100.84")
    # A v1 document carries none of it.
    assert (v1["rules_version"], v1["rules_sha256"]) == (V1, V1_SHA256)
    assert "target_note" not in v1 and "break_even_note" not in v1
    assert "target_rule" not in v1["plan"]
    assert v1["words"]["target"] == "104, the top of yesterday's value area (VAH)" + (
        " (2.0 times the risk, before costs)"
    )


def test_a_plan_and_a_version_that_do_not_match_are_refused() -> None:
    item = made()
    with pytest.raises(ValueError, match="does not match"):
        document.build(
            **{
                "coin": "BTCUSDT",
                "timeframe": "1h",
                "closed_at": NOON,
                "created_at": NOON + timedelta(seconds=40),
                "found": find("S1", A_BAR, B_BAR),
                "plan": Plan("LONG", D(100), D(98), D(104), "prior_day_vah", (),
                             D(99), D(2), D("0.02"), D("0.0016"), D("0.08")),
                "parts": item["strength"]["parts"],
                "bars": [A_BAR, B_BAR],
                "levels": LEVELS,
                "trends": {"4h": "DOWN", "1d": "UP"},
                "tick": D("0.1"),
                "sources": {},
            },
            rules_version=V2,
        )  # fmt: skip


# ---- the engine: switch-over ------------------------------------------------------------------


def test_new_signals_are_v2_and_an_open_v1_signal_finishes_first() -> None:
    kept = FakeStore()
    earlier = made(-1, setup="S3")  # a v1 signal still open, same coin/tf/side
    asyncio.run(kept.add_signal(earlier))
    worker, _ = practice(FakeSource(market()), NOON + timedelta(seconds=25), kept)
    assert asyncio.run(worker.evaluate("BTCUSDT", "1h", NOON)) == {"ALREADY_OPEN": 1}
    close(kept, earlier, "-1", NOON)
    assert asyncio.run(worker.evaluate("BTCUSDT", "1h", NOON)) == {"STORED": 1}
    new = next(i.document for i in kept.items.values() if i.document is not earlier)
    assert new["rules_version"] == V2 and new["target_note"] == NOTE
    plan = new["plan"]
    # Entry 101, stop 97.8 (as v1); S2 1h: 101 + 0.4312... x 3.2 = 102.37991... -> 102.37.
    assert (plan["entry"], plan["stop"], plan["target"]) == ("101", "97.8", "102.37")
    # The old v1 signal is untouched.
    assert kept.items[earlier["signal_id"]].document == earlier


def test_the_engine_still_makes_v1_exactly_when_asked() -> None:
    kept = FakeStore()
    worker, _ = practice(
        FakeSource(market()), NOON + timedelta(seconds=25), kept, rules_version=V1
    )
    assert asyncio.run(worker.evaluate("BTCUSDT", "1h", NOON)) == {"STORED": 1}
    (item,) = kept.items.values()
    assert item.document["rules_version"] == V1 and "target_note" not in item.document
    with pytest.raises(ValueError, match="unknown rules version"):
        practice(FakeSource(market()), NOON, rules_version="practice-signals-v9")


# ---- API and Telegram ------------------------------------------------------------------------


def test_the_list_and_card_show_the_version_and_the_note() -> None:
    v1, v2 = made(0), made_v2(1, coin="ETHUSDT")
    client, _ = serve(filled(v1, v2))
    with client:
        listed = client.get(URL).json()
        card = client.get(f"{URL}/{v2['signal_id']}").json()["signal"]
        old = client.get(f"{URL}/{v1['signal_id']}").json()["signal"]
    assert (listed["rules_version"], listed["rules_sha256"]) == (
        V2,
        rules_v2.RULES_SHA256,
    )
    shown = {item["signal_id"]: item for item in listed["items"]}
    assert shown[v2["signal_id"]]["rules_version"] == V2
    assert shown[v2["signal_id"]]["target_note"] == NOTE
    assert shown[v2["signal_id"]]["break_even_note"] == SHAPE
    assert shown[v1["signal_id"]]["rules_version"] == V1
    assert not {"target_note", "break_even_note"} & set(shown[v1["signal_id"]])
    assert card["target_note"] == NOTE and card["rules_sha256"] == rules_v2.RULES_SHA256
    assert "target_note" not in old and old["rules_sha256"] == V1_SHA256


def test_each_version_has_its_own_track_record() -> None:
    old = [made(n) for n in range(3)]
    new = [made_v2(10 + n, coin="ETHUSDT") for n in range(2)]
    kept = filled(*old, *new)
    for item in old:
        close(kept, item, "1.5", NOON + timedelta(days=1))
    client, _ = serve(kept)
    with client:
        current = client.get(f"{URL}/track-record").json()
        v1 = client.get(f"{URL}/track-record", params={"rules_version": V1}).json()
        bad = client.get(f"{URL}/track-record", params={"rules_version": "v3"})
    assert current["rules_version"] == current["current_rules_version"] == V2
    assert current["rules_versions"] == [V2, V1] and current["target_note"] == NOTE
    assert current["break_even_note"] == SHAPE
    assert v1["rules_version"] == V1 and "target_note" not in v1
    s1 = {r["setup"]: r for r in current["by_setup"]}["S1"]
    assert (s1["signals"], s1["open"], s1["n"]) == (2, 2, 0)
    s1 = {r["setup"]: r for r in v1["by_setup"]}["S1"]
    assert (s1["signals"], s1["open"], s1["n"]) == (3, 0, 3)
    assert bad.status_code == 422


def test_telegram_names_the_version_and_carries_the_note() -> None:
    class Item:
        def __init__(self, item: dict[str, Any]) -> None:
            self.document, self.events = item, []

    (v1,) = signal_changes(Item(made()))
    (v2,) = signal_changes(Item(made_v2()))
    assert " · v1\n" in v1.text
    assert NOTE not in v1.text and SHAPE not in v1.text
    assert " · v2\n" in v2.text and v2.text.endswith(f"{NOTE}\n{SHAPE}")
    assert " · v2 · " in (v2.member or "")


# ---- tracking: cancelled when a candle opens at or beyond the v2 target ---------------------


def minute(at_minute: int, o: Any, h: Any, low: Any, c: Any) -> Bar:
    return Bar(
        NOON + at_minute * M, D(str(o)), D(str(h)), D(str(low)), D(str(c)), D(10), D(5)
    )


def v2_track() -> Track:
    """A v2 long: entry 100, stop 98, rule C target 100.84 (the stored plan)."""
    return document.track_plan(made_v2(-1))


@pytest.mark.parametrize("opening", ["100.84", "101.5"])  # at, and beyond, the target
def test_a_v2_signal_not_entered_is_cancelled_when_a_candle_opens_at_its_target(
    opening: str,
) -> None:
    plan = v2_track()
    assert (plan.entry, plan.target) == (100, D("100.84"))
    found = rules.track(
        replace(plan, track_from=NOON),
        [minute(0, "99.5", "99.9", "99.4", "99.8"), minute(1, opening, 102, 100, 101)],
    )
    assert [(e.state, e.reason, e.at) for e in found] == [
        ("CANCELLED", "OPENED_BEYOND_TARGET", NOON + M)
    ]


def test_a_v2_signal_opening_below_its_target_is_entered_and_can_reach_it() -> None:
    plan = replace(v2_track(), track_from=NOON)
    found = rules.track(
        plan,
        [
            minute(0, "100.83", "100.83", "99.9", "100.5"),
            minute(1, "100.5", 101, "100.2", 101),
        ],
    )
    assert [(e.state, e.reason) for e in found] == [
        ("TRIGGERED", "ENTRY_REACHED"),
        ("CLOSED", "TARGET"),
    ]
    assert found[0].price == D("100.83") and found[1].price == D("100.84")
