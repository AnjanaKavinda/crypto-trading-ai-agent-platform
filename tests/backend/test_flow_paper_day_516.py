"""``order-flow-paper-v1``: the accounts and the daily check.

SYNTHETIC data only: a made-up recorder writes the files, the check reads them."""

from __future__ import annotations

import gzip
import json
import shutil
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from flow_paper_made_up import (
    END,
    LEAD,
    MID,
    START,
    market,
    raw,
)
from flow_paper_world import COMMIT, HOUR, World, made_up_world, public_day
from trading_platform_api.research import flow_paper_accounts as ledgers
from trading_platform_api.research import flow_paper_day as days
from trading_platform_api.research import flow_paper_rules as rules
from trading_platform_api.research import flow_paper_table as table
from trading_platform_api.research.flow_paper_events import (
    COINS,
    DAY,
    FOUR_HOURS,
    MINUTE,
    Candle4h,
    Gap,
    Trade,
)
from trading_platform_api.research.read_only_report import ReadOnlyError

D = Decimal
FIRST = LEAD - 60 * MINUTE


@pytest.fixture(scope="module")
def world() -> World:
    return made_up_world()


ENGINE_KINDS = {
    "signal",
    "entry",
    "exit",
    "exit_if_repaired",
    "unresolved",
    "payment",
    "lost",
}


def engine_facts(world: World) -> list[dict[str, Any]]:
    """What the engine said, without what the check adds to a signal."""
    return [
        {k: v for k, v in f.items() if not k.startswith("replacement_candles")}
        for f in days.all_facts(world.run)
        if f["kind"] in ENGINE_KINDS
    ]


def test_the_check_day_by_day_gives_the_facts_of_one_continuous_engine(
    world: World,
) -> None:
    for coin, m in world.direct.items():
        mine = [f for f in engine_facts(world) if f["coin"] == coin]
        until = START + 2 * DAY
        assert mine == [f for f in m.facts if f["at"] < until]
    kinds = {f["kind"] for f in engine_facts(world)}
    assert kinds >= {"signal", "entry", "exit", "unresolved", "payment"}


def test_the_minutes_are_whole_and_only_the_real_hole_is_a_hole(world: World) -> None:
    names = [folder.name for folder in days.day_folders(world.run)]
    assert names == ["2027-02-09", "2027-02-10", "2027-02-11"]
    seen: dict[str, list[int]] = {coin: [] for coin in COINS}
    for folder in days.day_folders(world.run):
        body = gzip.decompress((folder / days.MINUTES).read_bytes()).decode()
        for line in body.splitlines():
            row = json.loads(line)
            seen[row["coin"]].append(row["start"])
    for starts in seen.values():
        assert starts == list(range(starts[0], starts[-1] + MINUTE, MINUTE))
        assert starts[0] == FIRST
    holes = [
        hole
        for folder in days.day_folders(world.run)
        for hole in days.read_manifest(folder)[0]["health"]["holes"]
    ]
    assert [(h["coin"], h["reason"]) for h in holes] == [
        ("BTCUSDT", "NO_EARLIER_TRADE"),
        ("ETHUSDT", "NO_EARLIER_TRADE"),
        ("ETHUSDT", "TRADE_NUMBER_JUMP"),
    ]


def test_lost_seconds_are_counted_for_each_part(world: World) -> None:
    folder = world.run / "check" / "2027-02-10"
    lost = days.read_manifest(folder)[0]["health"]["coins"]["ETHUSDT"]["lost_seconds"]
    assert lost["trades"] == 21  # 1.0 to 21.0: the seconds 1 to 21
    # The made-up book speaks once a minute: known for 5 s, the rest is too old.
    assert lost["book"] > 70_000 and lost["bids"] >= lost["book"]


def test_a_second_run_never_overwrites_and_a_changed_day_is_seen(
    world: World, tmp_path: Path
) -> None:
    run = tmp_path / "run"
    shutil.copytree(world.run, run)
    rows = run / "check" / "2027-02-10" / "rows.jsonl"
    rows.write_bytes(rows.read_bytes().replace(b'"yes"', b'"no"', 1))
    with pytest.raises(ReadOnlyError, match="CHANGED"):
        days.all_facts(run)
    folder = world.run / "check" / "2027-02-11"
    with pytest.raises(ReadOnlyError, match="DONE_BEFORE"):
        days.write_folder(folder, {}, {})


def test_the_check_waits_for_the_public_file_and_refuses_a_broken_raw_file(
    world: World, tmp_path: Path
) -> None:
    run, root = tmp_path / "run", tmp_path / "raw"
    shutil.copytree(world.run, run)
    shutil.copytree(world.root, root)
    other = World(root, run, world.direct)
    shutil.rmtree(run / "check" / "2027-02-11")
    public = run / "exchange" / "2027-02-11.json"
    body = public.read_text()
    public.unlink()
    with pytest.raises(ReadOnlyError, match="NOT_READY"):
        other.check()
    public.write_text(body.replace('"funding_asked_at": 18', '"funding_asked_at": 17'))
    with pytest.raises(ReadOnlyError, match="not whole"):
        other.check()
    public.write_text(body)
    name = "data/usdm/2027-02-11/usdm-20270211T05-0.jsonl.gz"
    (root / name).write_bytes(b"broken")
    with pytest.raises(ReadOnlyError, match="RAW_FILE_NOT_IN_ORDER"):
        other.check()
    folder = other.check(lost=(name,))
    manifest = days.read_manifest(folder)[0]
    assert manifest["raw_files_lost"] == [name]
    lost = manifest["health"]["coins"]["BTCUSDT"]["lost_seconds"]["trades"]
    assert 3600 <= lost <= 3700
    # the wide stop's trade of the day before was still open: nobody knows its end
    assert [f["kind"] for f in days.rows_of(folder)].count("exit") < 8


def test_the_end_of_a_silent_book_does_not_hold_the_trades(world: World) -> None:
    carried = days.carried_from(world.run / "check" / "2027-02-09")
    public = days.read_public(world.run / "exchange", (START - DAY, START))
    btc = world.direct["BTCUSDT"]
    events = [e for e in btc.events if START <= getattr(e, "at", 0) < START + DAY]
    late = START + 20 * HOUR
    messages = [
        raw(e)
        for e in events
        if not isinstance(e, (days.Clock, Gap))
        and (isinstance(e, Trade) or getattr(e, "at", 0) < late)
    ]
    checked = days.replay(START, carried, messages, public)
    health = checked.health["coins"]["BTCUSDT"]
    assert health["clock_to"] == START + DAY - MINUTE
    # the next day needs only what is not used yet
    entries = [{"last_recv": f"2027-02-10T{h:02}:59:59.000Z"} for h in range(24)]
    assert len(days._still_needed(carried, START + DAY, entries)) >= 4


# ---- the accounts ----------------------------------------------------------------------


def account(world: World, **wanted: Any) -> dict[str, Any]:
    folder = days.day_folders(world.run)[-1]
    found = json.loads((folder / days.ACCOUNTS).read_bytes())
    return next(
        one
        for one in found
        if all(one[name] == value for name, value in wanted.items())
    )


def test_there_are_22_accounts_and_16_without_of3() -> None:
    names = ledgers.names()
    assert len(names) == len(set(names)) == 22
    assert sum(1 for name in names if name.stop == "close") == 14
    assert len(ledgers.names(with_of3=False)) == 16
    assert not any(name.twin and name.stop == "wide" for name in names)


def test_an_account_books_the_trade_of_the_signal_list(world: World) -> None:
    ends = [
        f
        for f in engine_facts(world)
        if f["kind"] == "exit" and f["delay"] == 120 and f["coin"] == "BTCUSDT"
    ]
    close = next(f for f in ends if f["stop_kind"] == "close")
    one = account(world, takes="OF1", twin=False, stop="close", hours="his hours")
    assert one["read_first"] and one["trades"] == 1 and one["winners"] == 0
    assert one["result_1_5x"] == close["result_1_5x"]
    assert D(one["cash_1_5x"]) == 1000 + D(close["result_1_5x"])
    assert D(one["cash_1x"]) == 1000 + D(close["result_1x"])
    group = account(world, takes="group", stop="close", hours="all hours")
    assert group["trades"] == 1 and group["state"] == "waiting for the repair"


def test_an_unresolved_trade_stops_its_accounts_at_the_hole(world: World) -> None:
    one = account(world, takes="OF3", twin=False, stop="close", hours="all hours")
    assert one["state"] == "waiting for the repair"
    assert one["since"] == START + 323 * MINUTE + 1000
    assert one["trades"] == 0 and not one["takes_new_entries"]
    facts = [
        f
        for f in days.all_facts(world.run)
        if f["coin"] == "ETHUSDT" and f["kind"] == "unresolved"
    ]
    done = [{**f, "kind": "repair", "end": None} for f in facts]
    after = ledgers.accounts([*days.all_facts(world.run), *done])
    again = next(a for a in after if a["name"] == one["name"])
    assert again["state"] == "running" and again["trades"] == 1
    before = json.loads((days.day_folders(world.run)[-1] / days.ACCOUNTS).read_bytes())
    assert ledgers.same_so_far(before, after) == []


# hand-made facts, for the rules inside an account


def signal(name: str, d: int, side: str = "buy", **more: Any) -> dict[str, Any]:
    strategy, coin = name.split("-")[:2]
    base = {
        "kind": "signal",
        "id": f"{name}-{side}-{d}",
        "coin": coin,
        "strategy": strategy,
        "side": side,
        "d": d,
        "at": d,
        "flag": "yes",
    }
    return base | more


def entered(
    of: dict[str, Any], price: str = "90000", size: str = "0.005", loss: str = "4.7"
) -> list[dict[str, Any]]:
    at = of["d"] + 120_000
    leg = {
        "state": "open",
        "stop": "89280",
        "target": "91440",
        "size": size,
        "limit_at": at + 12 * HOUR,
        "slippage_in": "0.0003",
        "slippage_out_estimate": "0.0003",
        "planned_loss": loss,
    }
    entry = {
        "kind": "entry",
        "id": of["id"],
        "coin": of["coin"],
        "at": at,
        "delay": 120,
        "state": "entered",
        "price": price,
        "his_hours": True,
        "stops": {"close": leg, "wide": leg},
    }
    return [entry, mark(at)]


def mark(at: int, day_end: bool = False, btc: str = "90000") -> dict[str, Any]:
    prices = {"BTCUSDT": btc, "ETHUSDT": "90000"}
    return {"kind": "mark", "coin": "", "at": at, "prices": prices, "day_end": day_end}


def ended(of: dict[str, Any], at: int, result: str, limit: str = "plain") -> Any:
    return {
        "kind": "exit",
        "id": of["id"],
        "coin": of["coin"],
        "at": at,
        "delay": 120,
        "stop_kind": "close",
        "limit": limit,
        "reason": "stop",
        "result_1x": result,
        "result_1_5x": result,
    }


NINE = START + 9 * HOUR
OF = ledgers.Name


def run(facts: list[dict[str, Any]], name: Any) -> dict[str, Any]:
    return ledgers.shown(ledgers.run(ledgers.settle(facts), name))


def whats(one: dict[str, Any]) -> list[tuple[str, str | None]]:
    return [(row["what"], row.get("reason")) for row in one["rows"]]


ALL_CLOSE = OF("group", False, "close", "all hours")


def test_a_held_coin_refuses_with_the_right_word() -> None:
    first = signal("OF1-BTCUSDT", NINE)
    same = signal("OF2-BTCUSDT", NINE + HOUR)
    other = signal("OF3-BTCUSDT", NINE + 2 * HOUR, "sell")
    waiting = signal("OF2-BTCUSDT", NINE + MINUTE, "sell")
    eth = signal("OF1-ETHUSDT", NINE)
    facts = [first, same, other, waiting, eth, *entered(first), *entered(eth)]
    facts += [*entered(same), *entered(other), *entered(waiting)]
    one = run(facts, ALL_CLOSE)
    assert whats(one) == [
        ("refused", "conflicts"),
        ("entered", None),
        ("entered", None),
        ("refused", "agrees"),
        ("refused", "conflicts"),
    ]


def test_two_opposite_signals_at_once_are_both_skipped_and_the_order_is_fixed() -> None:
    buy, sell = signal("OF1-BTCUSDT", NINE), signal("OF2-BTCUSDT", NINE, "sell")
    one = run([sell, buy, *entered(buy), *entered(sell)], ALL_CLOSE)
    assert whats(one) == [("refused", "conflicts")] * 2
    third, second = signal("OF3-BTCUSDT", NINE), signal("OF2-BTCUSDT", NINE)
    one = run([third, second, *entered(third), *entered(second)], ALL_CLOSE)
    assert one["open"] == [second["id"]] and one["refused"] == {"agrees": 1}


def test_an_end_at_the_same_moment_frees_the_money_but_not_the_coin() -> None:
    first, later = signal("OF1-BTCUSDT", NINE), signal("OF2-BTCUSDT", NINE + HOUR)
    end = ended(first, later["d"], "-4.7")
    one = run([first, later, *entered(first), *entered(later), end], ALL_CLOSE)
    # D uses only what is strictly before it: the coin was still held
    assert whats(one)[-2:] == [("refused", "agrees"), ("ended", "stop")]
    # but an end at the moment of ETH's entry comes before that entry
    eth = signal("OF1-ETHUSDT", NINE + HOUR)
    end = ended(first, eth["d"] + 120_000, "100")
    big = entered(eth, size="0.0115")  # 1,035 USDT: fits only after the +100
    one = run([first, eth, *entered(first), *big, end], ALL_CLOSE)
    assert whats(one)[-1] == ("entered", None)
    one = run([first, eth, *entered(first), *big], ALL_CLOSE)
    assert whats(one)[-1] == ("refused", "limit")


def test_the_limits_of_exposure_and_of_one_side() -> None:
    first, eth = signal("OF1-BTCUSDT", NINE), signal("OF1-ETHUSDT", NINE)
    # value before the second entry: 1,000 − 1.08 of costs already spent
    fits = [first, eth, *entered(first), *entered(eth, size="0.0060991")]
    assert run(fits, ALL_CLOSE)["refused"] == {}
    over = [first, eth, *entered(first), *entered(eth, size="0.0061")]
    assert run(over, ALL_CLOSE)["refused"] == {"limit": 1}
    side = [first, eth, *entered(first, loss="10"), *entered(eth, loss="10")]
    assert run(side, ALL_CLOSE)["refused"] == {"limit": 1}  # 20 > 2% of 998.92
    short = signal("OF1-ETHUSDT", NINE, "sell")
    both = [first, short, *entered(first, loss="10"), *entered(short, loss="10")]
    assert run(both, ALL_CLOSE)["refused"] == {}


def test_the_account_stops_at_750_at_a_days_end_for_good() -> None:
    first = signal("OF1-BTCUSDT", NINE)
    late = signal("OF1-ETHUSDT", START + DAY - MINUTE)
    later = signal("OF1-ETHUSDT", START + DAY + HOUR)
    facts = [first, late, later, *entered(first), *entered(late), *entered(later)]
    facts += [ended(first, NINE + HOUR, "-250"), mark(START + DAY, day_end=True)]
    one = run(facts, ALL_CLOSE)
    assert whats(one)[2:] == [
        ("account stopped at 750", None),
        ("cancelled", "account stopped at 750"),
        ("refused", "account stopped at 750"),
    ]
    facts[-2] = ended(first, NINE + HOUR, "-249.99")
    assert whats(run(facts, ALL_CLOSE))[2:] == [
        ("entered", None),
        ("refused", "agrees"),
    ]


def test_his_hours_need_d_and_the_planned_entry() -> None:
    his = OF("OF1", False, "close", "his hours")
    for minute, taken in ((-1, 0), (0, 1), (14 * 60 - 3, 1), (14 * 60 - 2, 0)):
        one = signal("OF1-BTCUSDT", START + 3 * HOUR + minute * MINUTE)
        assert len(run([one, *entered(one)], his)["open"]) == taken


def test_his_night_time_limit_uses_the_moved_end() -> None:
    his = OF("OF1", False, "close", "his hours")
    one = signal("OF1-BTCUSDT", NINE)  # 12 hours later is 21:02 UTC
    plain = ended(one, NINE + 12 * HOUR, "3")
    moved = ended(one, NINE + 18 * HOUR, "-4", limit="moved")
    facts = [one, *entered(one), plain, moved]
    assert run(facts, his)["rows"][-1]["extended"]
    assert run(facts, his)["result_1_5x"] == "-4"
    assert run(facts, ALL_CLOSE)["result_1_5x"] == "3"


def test_twins_take_every_flag_and_ended_parts_take_nothing() -> None:
    twin = OF("OF1", True, "close", "all hours")
    for flag, strategy, other in (("yes", 1, 1), ("no", 0, 1), ("not known", 0, 1)):
        one = signal("OF1-BTCUSDT", NINE, flag=flag)
        facts = [one, *entered(one)]
        assert (
            len(run(facts, OF("OF1", False, "close", "all hours"))["open"]) == strategy
        )
        assert len(run(facts, twin)["open"]) == other
    one = signal("OF1-BTCUSDT", NINE, ended_for_lost_data=True)
    assert not run([one, *entered(one)], twin)["open"]


# ---- lost data, month by month --------------------------------------------------------


def test_more_than_ten_percent_ends_a_part() -> None:
    lost = {coin: dict.fromkeys(days.PARTS, 0) for coin in COINS}
    lost["BTCUSDT"]["bids"], lost["ETHUSDT"]["trades"] = 101, 100
    carried = days.Carried({}, lost, 1000, [], "")
    (fact,) = days.judge_month(carried, START)
    assert (fact["coin"], fact["part"]) == ("BTCUSDT", "bids")
    carried.ended = [dict(fact)]
    assert days.judge_month(carried, START) == []
    thin = {"name": "thin", "state": "yes", "reason": ""}
    heavy = {"name": "heavy", "state": "yes", "reason": ""}
    of3 = signal("OF3-BTCUSDT", START + 1, "sell", parts=[heavy, thin])
    changed = days.apply_ended(of3, carried.ended)
    assert changed["flag"] == "not known" and changed["parts"][0]["state"] == "yes"
    assert days.apply_ended({**of3, "side": "buy"}, carried.ended)["flag"] == "yes"
    assert days.apply_ended({**of3, "d": START - 1}, carried.ended)["flag"] == "yes"
    ended_trades = [{**fact, "part": "trades"}]
    assert days.apply_ended(of3, ended_trades)["ended_for_lost_data"]


# ---- the live log ----------------------------------------------------------------------


def live(
    of: dict[str, Any], published: int | None, **more: Any
) -> list[dict[str, Any]]:
    line = {**of, "event": of["event"], "written_at": 1} | more
    said = {"kind": "published", "id": line["id"], "published_at": published}
    return [line, said]


@pytest.mark.parametrize(
    ("change", "published", "state"),
    [
        ({}, 30_000, "published within 30 seconds"),
        ({}, 30_001, "late"),
        ({}, None, "time not known"),
        ({"flag": "no"}, 1000, "changed"),
        ({"id": "another"}, 1000, "changed"),
    ],
)
def test_the_alert_states(change: Any, published: int | None, state: str) -> None:
    parts = [{"name": "heavy", "state": "yes"}, {"name": "thin", "state": "yes"}]
    fact = signal("OF3-BTCUSDT", NINE, "sell", event="e", parts=parts)
    checked = days.Checked("", [fact], [], [], {}, None)  # type: ignore[arg-type]
    moment = None if published is None else NINE + published
    spans = dict.fromkeys(COINS, (START, START + DAY))
    (row,) = days.alerts(checked, live(fact, moment, **change), spans)
    assert row["state"] == state and not row["book_part_differed"]
    assert days.alerts(checked, [], spans)[0]["state"] == "not alerted"
    unsaid = live(fact, moment, **change)[:1]
    assert days.alerts(checked, unsaid, spans)[0]["state"] in (
        "time not known",
        "changed",
    )
    missed = live(fact, None)
    missed[1]["not_alerted"] = True
    assert days.alerts(checked, missed, spans)[0]["state"] == "not alerted"


def test_a_clock_that_was_wrong_gives_time_not_known() -> None:
    parts = [{"name": "heavy", "state": "yes"}]
    fact = signal("OF1-BTCUSDT", NINE, event="e", parts=parts)
    checked = days.Checked("", [fact], [], [], {}, None)  # type: ignore[arg-type]
    spans = dict.fromkeys(COINS, (START, START + DAY))
    lines = live(fact, NINE + 1000)
    lines[1]["clock_checked_at"] = 77
    for wrong, state in ((77, "time not known"), (78, "published within 30 seconds")):
        said = [*lines, {"kind": "clock_wrong", "clock_checked_at": wrong}]
        (row,) = days.alerts(checked, said, spans)
        assert row["state"] == state
        assert (row["published_at"] is None) == (wrong == 77)


def test_other_kinds_of_live_lines_change_nothing() -> None:
    fact = signal("OF1-BTCUSDT", NINE, event="e", parts=[])
    checked = days.Checked("", [fact], [], [], {}, None)  # type: ignore[arg-type]
    spans = dict.fromkeys(COINS, (START, START + DAY))
    lines = live(fact, NINE + 1000)
    others = [
        {"kind": "page", "id": fact["id"], "d": NINE, "levels": []},
        {"kind": "stop_read", "at_ms": NINE},
        {"kind": "lead_in_saved"},
    ]
    mixed = [*others, *lines, *others]
    assert days.alerts(checked, mixed, spans) == days.alerts(checked, lines, spans)


def test_a_live_alert_that_the_check_does_not_find_is_kept() -> None:
    parts = [{"name": "heavy", "state": "yes"}, {"name": "thin", "state": "yes"}]
    fact = signal("OF3-BTCUSDT", NINE, "sell", event="e", parts=parts)
    checked = days.Checked("", [], [], [], {}, None)  # type: ignore[arg-type]
    spans = dict.fromkeys(COINS, (START, START + DAY))
    (row,) = days.alerts(checked, live(fact, NINE + 5), spans)
    assert row["kind"] == "live_only" and row["id"] == fact["id"]
    assert (
        days.alerts(checked, live(fact, NINE + 5), dict.fromkeys(COINS, (0, 1))) == []
    )
    unknown = [
        {"name": "heavy", "state": "yes"},
        {"name": "thin", "state": "not known"},
    ]
    checked.facts.append(fact)
    lines = live(fact, NINE + 5, parts=unknown, flag="not known")
    (row,) = days.alerts(checked, lines, spans)
    assert row["state"] == "changed" and row["book_part_differed"]


# ---- found by planting faults ------------------------------------------------------------


def follower(world: World, day: int = START) -> days.Follower:
    folder = world.run / "check" / days.name_of(day - DAY)
    engine = days.carried_from(folder).engines["ETHUSDT"]
    public = days.read_public(world.run / "exchange", (day - DAY, day))
    return days.Follower(engine, public, day)


def test_order_rules_are_taken_when_they_were_asked_and_no_earlier(
    world: World,
) -> None:
    one = follower(world)
    for at, day in ((0, "2027-02-09"), (4, "2027-02-09"), (5, "2027-02-10")):
        while one.engine.clock is None or one.engine.clock < START + at * MINUTE:
            one.take(days.Clock((one.engine.clock or 0) + MINUTE))
        assert one.engine.order_rules is not None
        assert one.engine.order_rules.day == day


def test_until_the_order_rules_are_known_no_signal_is_formed(
    world: World, tmp_path: Path
) -> None:
    """The program did not run on the day before the start. BTC's break begins at
    04:00 and would be decided at 04:03, ETH's at 05:03."""

    def checked(asked: dict[str, int | None], times: int = 3) -> World:
        run = tmp_path / str(len(list(tmp_path.iterdir())))
        shutil.copytree(world.run / "exchange", run / "exchange")
        for name, at in asked.items():
            path = run / "exchange" / f"{name}.json"
            body = json.loads(path.read_text())
            if at is None:
                body["order_rules"] = None
            else:
                body["order_rules"]["asked_at"] = at
            path.write_text(json.dumps(body))
        made = World(world.root, run, world.direct)
        for _ in range(times):
            made.check()
        return made

    def of(made: World, coin: str, day: int = START) -> list[dict[str, Any]]:
        facts = [f for f in engine_facts(made) if f["coin"] == coin]
        return [f for f in facts if day <= f["at"] < day + DAY]

    def gap(made: World) -> list[tuple[str, int, int | None]]:
        body = days.write_now(
            made.run, days.Source(made.root), days.Settings(START, END)
        )
        rows = body["order_rules_not_known"]
        return [(one["coin"], one["since"], one["until"]) for one in rows]

    assert gap(world) == []
    known = START + 4 * HOUR + 2 * MINUTE
    late = checked({"2027-02-09": None, "2027-02-10": known})
    assert of(world, "BTCUSDT") and not of(late, "BTCUSDT")
    assert of(late, "ETHUSDT") == of(world, "ETHUSDT")  # it begins after that moment
    assert gap(late) == [(coin, START, known) for coin in COINS]
    before = checked({"2027-02-09": None, "2027-02-10": START + 4 * HOUR}, 2)
    assert of(before, "BTCUSDT")[0]["kind"] == "signal"
    never = checked({"2027-02-09": None, "2027-02-10": None, "2027-02-11": None})
    assert not engine_facts(never)
    # the day's first break was used up, as on a day without signals
    folder = never.run / "check" / "2027-02-10"
    assert days.carried_from(folder).engines["BTCUSDT"].rules.breached[1]
    assert gap(never) == [(coin, START, None) for coin in COINS]


def test_a_candle_with_a_lost_minute_is_the_exchanges_own(world: World) -> None:
    engine = days.carried_from(world.run / "check" / "2027-02-11").engines["ETHUSDT"]
    assert engine.rules.candles.missing(START + 2 * DAY - 4 * HOUR) == []


@pytest.mark.parametrize("lost", [False, True])
def test_a_candle_that_ends_at_the_minute_is_there_for_its_decision(lost: bool) -> None:
    m = market()
    public = days.Public(
        {coin: [] for coin in COINS},
        {coin: [] for coin in COINS},
        {coin: {} for coin in COINS},
        [],
    )
    given = Candle4h(START, D(90011), D(89989), D(90001))
    public.candles["BTCUSDT"][START] = given
    one = days.Follower(m.engine, public, START)
    m.give = one.take  # type: ignore[method-assign]
    m.calm(239)
    if lost:
        m.trade(1, MID)
        one.take(Gap("trades", m.now + 1000, m.now + 2000, "TRADE_NUMBER_JUMP"))
        m.number += 3
    m.trade(9, MID)
    m.fresh(m.now + 59_900)
    assert m.engine.rules.candles.trend(m.now) == 1
    m.end()
    candles = m.engine.rules.candles
    assert m.now == START + 4 * HOUR and candles.trend(m.now) == 1
    assert candles.last[-1].public == lost
    assert candles.last[-1].close == (given.close if lost else MID)


def test_prices_for_the_accounts_are_strictly_before(world: World) -> None:
    one = follower(world)
    one.times.extend([10, 20, 20, 30])
    one.prices.extend([10**8 * k for k in (1, 2, 3, 4)])
    assert [one.price_before(at) for at in (20, 21, 30, 31)] == [D(1), D(3), D(3), D(4)]
    assert one.first_price is not None and one.price_before(10) == one.first_price.price


def test_payments_must_have_been_asked_after_the_days_end(
    world: World, tmp_path: Path
) -> None:
    path = tmp_path / "2027-02-10.json"
    body = json.loads((world.run / "exchange" / path.name).read_text())
    path.write_text(json.dumps(body | {"funding_asked_at": START + DAY}))
    days.read_public(tmp_path, (START,))
    path.write_text(json.dumps(body | {"funding_asked_at": START + DAY - 1}))
    with pytest.raises(ReadOnlyError, match="not whole"):
        days.read_public(tmp_path, (START,))


def test_a_state_of_another_record_is_refused(world: World, tmp_path: Path) -> None:
    run = tmp_path / "run"
    shutil.copytree(world.run, run)
    other = days.Settings(START, END, with_of3=False)
    public_day(run / "exchange", START + 2 * DAY)
    with pytest.raises(ReadOnlyError, match="OTHER_RECORD"):
        days.check_day(run, days.Source(world.root), other, COMMIT, "")


def test_lost_seconds_belong_to_their_own_month(world: World) -> None:
    """Seconds before midnight count for the old month, also if the check of the first
    finds them; the new month begins at zero."""
    one = follower(world)
    first = days.start_of("2027-03-01")
    lost = {coin: dict.fromkeys(days.PARTS, 0) for coin in COINS}
    lost["ETHUSDT"]["trades"] = 9
    carried = days.Carried({}, lost, 100, [], "")
    one.lost = {
        first - DAY: dict.fromkeys(days.PARTS, 0) | {"trades": 2},
        first: dict.fromkeys(days.PARTS, 0) | {"trades": 4},
    }
    settings = days.Settings(START, END)
    (fact,) = days._count_lost(first, settings, carried, {"ETHUSDT": one})
    assert (fact["lost_seconds"], fact["due_seconds"]) == (11, 100)
    assert carried.lost["ETHUSDT"]["trades"] == 4 and carried.due == 86_400
    assert len(carried.ended) == 1
    assert days._count_lost(first + DAY, settings, carried, {}) == []
    assert carried.due == 2 * 86_400


def test_the_value_at_a_days_end_holds_payments_and_only_these_lines_count(
    tmp_path: Path,
) -> None:
    first = signal("OF1-BTCUSDT", NINE)
    paid = ended(first, NINE + HOUR, "") | {"kind": "payment", "amount": "-7"}
    facts = [first, *entered(first), paid, mark(START + DAY, day_end=True)]
    # 0.005 x 90,000: both sides' costs at 1.5 times are 1.08
    assert run(facts, ALL_CLOSE)["value_at_the_last_day_end"] == "991.92"
    lines = [{"id": "a", "run": name} for name in ("RECORD 2027-02-10", "RECORD", None)]
    lines.append({"id": "b", "run": "REHEARSAL 2027-02-10"})
    wrong = {"kind": "clock_wrong", "clock_checked_at": 5, "run": "RECORD 2027-02-10"}
    lines.insert(1, wrong)
    path = tmp_path / "2027-02-10.jsonl"
    path.write_text("".join(json.dumps(line) + "\n" for line in lines) + '{"id": "c')
    mine = days.run_name(days.Settings(START, END))
    assert days._live_lines(tmp_path, [START], mine) == lines[:2]


# ---- readings note 1: candles that are missing, late or never there -------------------


def candle(k: int, close: int = 90_000) -> rules.Candle:
    price = D(close + k % 7)
    return rules.Candle(k * FOUR_HOURS, price + 5, price - 5, price, public=k % 2 == 0)


def offered(*which: range | tuple[int, ...]) -> rules.Candles:
    found = rules.Candles()
    for part in which:
        for k in part:
            found.offer(candle(k, 80_000 if k < 895 else 90_000))
    return found


def figures(one: rules.Candles) -> Any:
    at = one.next or 0
    return one.next, one.trend(at), one.fast.value, one.slow.value, list(one.last)


def test_the_averages_start_afresh_after_900_unbroken_candles() -> None:
    almost = offered(range(900), range(901, 1800))
    assert almost.next == 900 * FOUR_HOURS and almost.first == 0
    assert almost.trend(1800 * FOUR_HOURS) is None
    fresh = offered(range(900), range(901, 1801))
    alone = offered(range(901, 1801))
    assert figures(fresh) == figures(alone) and not fresh.waiting
    assert fresh.first == 901 * FOUR_HOURS and fresh.trend(fresh.next or 0) is not None
    before = figures(fresh)
    fresh.offer(candle(900))  # it comes too late to be used
    assert figures(fresh) == before


def test_a_further_missing_candle_starts_the_count_again() -> None:
    whole = offered(range(900), range(901, 1500), range(1501, 2400))
    assert whole.first == 0
    whole.offer(candle(2400))
    assert whole.first == 1501 * FOUR_HOURS
    # the second one is found first: the row then goes back to the first hole
    other = offered(range(900), range(901, 1500), range(1501, 1801), (1500,))
    assert other.first == 901 * FOUR_HOURS and other.next == 1801 * FOUR_HOURS


def test_a_missing_candle_that_comes_in_time_gives_the_old_averages() -> None:
    late = offered(range(900), range(901, 1800), (900,))
    assert figures(late) == figures(offered(range(1800))) and late.first == 0


def test_a_lead_in_with_a_hole_keeps_only_of2_silent() -> None:
    assert offered(range(500), range(501, 900)).trend(900 * FOUR_HOURS) is None
    after = offered(range(500), range(501, 1401))
    assert figures(after) == figures(offered(range(501, 1401)))


def of2_market(given: dict[int, Candle4h], late: Any = ()) -> days.Follower:
    """A pullback whose turn is at 04:20; 00:05 of that day was lost."""
    m = market()
    public = days.Public(
        {coin: [] for coin in COINS},
        {coin: [] for coin in COINS},
        {"BTCUSDT": given, "ETHUSDT": {}},
        [],
    )
    replaced: list[int] = []
    one = days.Follower(m.engine, public, START, late, replaced)
    m.give = one.take  # type: ignore[method-assign]
    low = D(83700)
    m.calm(5, low)
    m.trade(1, low)
    one.take(Gap("trades", m.now + 1000, m.now + 2000, "TRADE_NUMBER_JUMP"))
    m.number += 3
    m.trade(9, low)
    m.fresh(m.now + 59_900)
    m.end()
    m.calm(232, low)
    m.bar(83600, 83000, 83100, sell="5")
    m.calm(19, D(83200))
    m.bar(83180, 83050, 83100, sell="5")
    m.bar(83300, 83090, 83200)
    return one


GIVEN = Candle4h(START, D(83710), D(83000), D(83200))


def test_a_signal_names_the_replacement_candles_it_used() -> None:
    one = of2_market({START: GIVEN})
    (fact,) = [f for f in one.facts if f["kind"] == "signal"]
    assert fact["d"] == START + 4 * HOUR + 20 * MINUTE
    assert fact["replacement_candles"] == one.replaced == [START]
    assert fact["replacement_candles_in_averages"] == 1
    # one that is not in the 42 any more stays in the averages
    one.replaced.append(START - 50 * FOUR_HOURS)
    again = one._with_replaced({**fact})
    assert again["replacement_candles"] == [START]
    assert again["replacement_candles_in_averages"] == 2
    of1 = one._with_replaced({**fact, "strategy": "OF1", "replacement_candles": None})
    assert (
        of1["replacement_candles_in_averages"] == 2 and not of1["replacement_candles"]
    )
    one.engine.rules.candles.first = START  # the averages began afresh here
    assert one._with_replaced(fact)["replacement_candles_in_averages"] == 1


@pytest.mark.parametrize(("seconds", "found"), [(0, 1), (1, 0)])
def test_a_late_candle_counts_from_the_moment_it_is_known(
    seconds: int, found: int
) -> None:
    turn = START + 4 * HOUR + 20 * MINUTE
    assert not [f for f in of2_market({}).facts if f["kind"] == "signal"]
    one = of2_market({}, [(turn + seconds * 1000, GIVEN)])
    assert len([f for f in one.facts if f["kind"] == "signal"]) == found
    assert len(one.late) == 1 - found and one.replaced == [START] * found


def test_whether_the_live_program_had_the_candle() -> None:
    fact = signal("OF2-BTCUSDT", NINE, event="e", parts=[])
    fact |= {"replacement_candles": [START, START + FOUR_HOURS]}
    checked = days.Checked("", [fact], [], [], {}, None)  # type: ignore[arg-type]
    spans = dict.fromkeys(COINS, (START, START + DAY))

    def taken(start: int, at: int | None, coin: str = "BTCUSDT") -> dict[str, Any]:
        return {"kind": "candle_taken", "coin": coin, "start": start, "taken_at": at}

    def said(*lines: dict[str, Any]) -> Any:
        return days.alerts(checked, lines, spans)[0]["live_had_replacement_candles"]

    first, second = taken(START, NINE - 5), taken(START + FOUR_HOURS, NINE)
    assert said(first, second) == "yes"
    assert said(first, taken(START + FOUR_HOURS, NINE + 1), second) == "no"
    assert said(first) == said() == "not known"
    assert said(first, taken(START + FOUR_HOURS, None)) == "not known"
    assert said(first, taken(START + FOUR_HOURS, NINE, "ETHUSDT")) == "not known"
    assert said(*live(fact, NINE + 5)) == "yes"  # it found the signal itself
    del fact["replacement_candles"]
    assert said(first) is None


def test_the_log_of_a_week_ago_is_read_only_for_its_candles(tmp_path: Path) -> None:
    lines = [
        {"run": "record", "kind": "candle_taken", "start": START},
        {"run": "record", "id": "OF2-old"},
        {"run": "rehearsal", "kind": "candle_taken", "start": START},
    ]
    text = "".join(json.dumps(line) + "\n" for line in lines)
    (tmp_path / f"{days.name_of(START)}.jsonl").write_text(text)
    used: list[dict[str, Any]] = [{"replacement_candles": [START]}]
    for later, found in ((1, lines[:2]), (9, lines[:1]), (10, [])):
        day = START + later * DAY
        assert days._live_near(tmp_path, day, "record", used) == found
    assert days._live_near(tmp_path, START + 9 * DAY, "record", [{}]) == []


def test_a_used_replacement_candle_is_remembered_and_marked(world: World) -> None:
    carried = days.carried_from(days.day_folders(world.run)[-1])
    assert carried.replaced == {"BTCUSDT": [], "ETHUSDT": [START + 4 * HOUR]}
    facts = days.all_facts(world.run)
    one = next(f for f in facts if f["kind"] == "signal")
    mark = "used a replacement 4h candle"
    assert all(mark not in s["marks"] for s in table.desk_signals(facts))
    one["replacement_candles"] = [START]
    marked = [s["id"] for s in table.desk_signals(facts) if mark in s["marks"]]
    assert marked == [one["id"]]


def test_a_candle_that_is_not_given_is_marked_and_a_late_one_is_carried(
    world: World, tmp_path: Path
) -> None:
    run = tmp_path / "run"
    shutil.copytree(world.run / "exchange", run / "exchange")
    path = run / "exchange" / "2027-02-10.json"
    body = json.loads(path.read_text())
    lost = START + 4 * HOUR  # the ETH candle with the hole
    row = body["candles_4h"]["ETHUSDT"][1]
    assert row["start"] == lost
    body["candles_4h"]["ETHUSDT"][1] = {"start": lost, "missing": True}
    path.write_text(json.dumps(body))
    later = run / "exchange" / "2027-02-11.json"
    after = json.loads(later.read_text())
    known = START + 2 * DAY + 10 * MINUTE  # when that file was written
    after["late_candles_4h"] = {"BTCUSDT": [], "ETHUSDT": [{**row, "known_at": known}]}
    later.write_text(json.dumps(after))
    made = World(world.root, run, world.direct)
    made.check()
    folder = made.check()
    health = days.read_manifest(folder)[0]["health"]
    assert health["candles_4h_not_given"] == [{"coin": "ETHUSDT", "start": lost}]
    eth = days.carried_from(folder).engines["ETHUSDT"]
    assert eth.rules.candles.next == lost
    carried = days.carried_from(made.check())
    assert [at for at, _ in carried.late["ETHUSDT"]] == [known]
    assert carried.engines["ETHUSDT"].rules.candles.next == lost
    assert carried.replaced["ETHUSDT"] == []
    engine = carried.engines["ETHUSDT"]
    assert engine.last_trade is not None
    last = engine.last_trade.at
    eth_late = [(last + 1, carried.late["ETHUSDT"][0][1])]
    public = days.read_public(run / "exchange", (START + DAY,))
    public.late["ETHUSDT"] = []
    one = days.Follower(engine, public, START, eth_late, carried.replaced["ETHUSDT"])
    one.take(Trade(10**6, 1, 1, D(89700), D(1), last, True))
    assert engine.rules.candles.next == lost
    one.take(Trade(10**6 + 1, 1, 1, D(89700), D(1), last + 1, True))
    assert engine.rules.candles.next == START + DAY + 20 * HOUR


def test_every_regular_payment_must_be_there(tmp_path: Path) -> None:
    def tried(change: Any) -> days.Public:
        public_day(tmp_path, START)
        path = tmp_path / "2027-02-10.json"
        body = json.loads(path.read_text())
        change(body)
        path.write_text(json.dumps(body))
        return days.read_public(tmp_path, (START,))

    def move(ms: int) -> Any:
        return lambda body: body["funding"][1].update(at=START + 8 * HOUR + ms)

    def interval(hours: Any, asked: int = START + 2 * DAY) -> Any:
        def change(body: Any) -> None:
            body["funding_interval_hours"]["ETHUSDT"] = hours
            body["funding_interval_asked_at"] = asked

        return change

    def four(body: Any) -> None:
        interval(4)(body)
        body["funding"] += [
            {"coin": "ETHUSDT", "at": START + h * HOUR, "rate": "0", "mark": "9"}
            for h in (4, 12, 20)
        ]

    assert tried(lambda _: None).interval_not_certain == []
    assert tried(move(60_000)).interval_not_certain == []
    with pytest.raises(ReadOnlyError, match="NOT_READY.*BTCUSDT at 08:00"):
        tried(move(60_001))
    with pytest.raises(ReadOnlyError, match="NOT_READY.*ETHUSDT at 16:00"):
        tried(lambda body: body["funding"].pop())
    for key, value in (("rate", None), ("mark", ""), ("mark", "0"), ("mark", "NaN")):
        with pytest.raises(ReadOnlyError, match="WRONG_FILE"):
            tried(lambda body, k=key, v=value: body["funding"][0].update({k: v}))
    with pytest.raises(ReadOnlyError, match="NOT_READY.*ETHUSDT at 04:00"):
        tried(interval(4))
    assert tried(four).interval_not_certain == []
    assert len(tried(four).funding["ETHUSDT"]) == 6
    assert tried(interval(4, START + 2 * DAY + 1)).interval_not_certain == [*COINS]

    def more(body: Any) -> None:  # an hour that nobody named
        four(body)
        interval(None)(body)

    assert tried(more).interval_not_certain == ["ETHUSDT"]
    for wrong in (3, "8", True):
        with pytest.raises(ReadOnlyError, match="WRONG_FILE"):
            tried(interval(wrong))
    with pytest.raises(ReadOnlyError, match="WRONG_FILE"):
        tried(lambda body: body["candles_4h"]["BTCUSDT"].pop())
