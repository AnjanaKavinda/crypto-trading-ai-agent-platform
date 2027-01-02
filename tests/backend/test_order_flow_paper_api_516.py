"""``order-flow-paper-v1`` for the desk and the daily check line (#516).

Every signal, price, time and result here is SYNTHETIC."""

from __future__ import annotations

import json
from copy import deepcopy
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from test_docker_local import ORIGIN, PROXY_HEADER, client, docker_environment
from trading_platform_api import order_flow_paper_api as api
from trading_platform_api.order_flow_live import desk
from trading_platform_api.research.daily_check import order_flow_check

__all__ = ["docker_environment"]

NOW = int(datetime(2027, 2, 3, 6, 0, tzinfo=UTC).timestamp()) * 1000
D = NOW - 3_600_000  # 05:00 UTC, 10:30 Colombo
PATH = "/api/research/order-flow-paper"
START = {
    "mode": "RECORD",
    "from": "2027-02-01",
    "until": "2028-02-01",
    "approval": "synthetic",
    "rules_sha256": "0" * 64,
}


def signal(name: str = "OF1-BTCUSDT-buy-1", **more: Any) -> dict[str, Any]:
    strategy, coin, side, _ = name.split("-")
    return {
        "kind": "signal",
        "id": name,
        "event": f"event of {name}",
        "strategy": strategy,
        "coin": coin,
        "side": side,
        "d": D,
        "flag": "yes",
        "parts": [{"name": "heavy", "state": "yes", "value": "9", "limit": "5"}],
        "pattern": {},
        "provisional": False,
        **more,
    }


def published(name: str, after: int | None = 1_200, **more: Any) -> dict[str, Any]:
    at = None if after is None else D + after
    return {"kind": "published", "id": name, "published_at": at, **more}


def plan(state: str = "open", **more: Any) -> dict[str, Any]:
    return {
        "state": state,
        "stop": "99.2",
        "target": "101.6",
        "size": "0.005",
        "limit_at": D + 43_320_000,
        "cost_ratio": "0.2",
        **more,
    }


def entry(name: str, delay: int = 120, **more: Any) -> dict[str, Any]:
    return {
        "kind": "entry",
        "id": name,
        "delay": delay,
        "state": "entered",
        "price": "100",
        "entered_at": D + delay * 1000 + 50,
        "same_trade": False,
        "stops": {"close": plan(), "wide": plan(cost_ratio="0.1")},
        **more,
    }


def end(name: str, stop: str, result: str, delay: int = 120) -> dict[str, Any]:
    return {
        "kind": "exit",
        "id": name,
        "delay": delay,
        "stop_kind": stop,
        "limit": "plain",
        "at": D + 1_800_000,
        "reason": "target" if float(result) > 0 else "stop",
        "result_1x": result,
        "result_1_5x": result,
        "exit_cost_assumed": False,
    }


def running(name: str, stop: str, state: str = "open") -> dict[str, Any]:
    return {
        "id": name,
        "delay": 120,
        "stop_kind": stop,
        "state": state,
        "price_at": NOW - 1_000,
        "about_1x": "0.40",
        "about_1_5x": "0.34",
        "place": "0.4",
    }


def health(**more: Any) -> dict[str, Any]:
    streams = {"trades": {"lost_since": None}, "book": {"lost_since": None}}
    return {
        "state": "RUNNING",
        "wall_at": NOW - 1_000,
        "updated_at": NOW - 1_000,
        "running_since": NOW - 9_000_000,
        "last_message_at": NOW - 1_050,
        "clock_difference_ms": 12,
        "clock_checked_at": NOW - 60_000,
        "coins": {"BTCUSDT": deepcopy(streams), "ETHUSDT": deepcopy(streams)},
        "open_trades": [],
        **more,
    }


@pytest.fixture
def place(tmp_path: Path):
    root, notes = tmp_path / api.FOLDER, tmp_path / "notes"
    for folder in (root / "live", root / "check", notes):
        folder.mkdir(parents=True, exist_ok=True)
    (root / "start.json").write_text(json.dumps(START))
    (root / "live" / "health.json").write_text(json.dumps(health()))

    def give(*lines: dict[str, Any], check: Any = None, **facts: Any) -> dict[str, Any]:
        text = "".join(
            json.dumps({"written_at": NOW, "run": "RECORD 2027-02-01", **line}) + "\n"
            for line in lines
        )
        (root / "live" / "2027-02-03.jsonl").write_text(text)
        (root / "live" / "health.json").write_text(json.dumps(health(**facts)))
        if check is not None:
            body = {
                "run": "RECORD 2027-02-01",
                "last_check": "2027-02-02",
                "missing_data": [],
                "signals": [],
            }
            (root / "check" / "now.json").write_text(json.dumps(body | check))
        return api.answer(root, notes, NOW)

    give.root, give.notes = root, notes  # type: ignore[attr-defined]
    return give


def by_hand(one: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
    close, wide = (t for t in one["trades"] if t["delay_seconds"] == 120)
    assert (close["stop_kind"], wide["stop_kind"]) == ("close", "wide")
    return close, wide


A = "OF1-BTCUSDT-buy-1"


def test_nothing_is_shown_before_a_start(tmp_path: Path) -> None:
    assert api.answer(None, None, NOW)["status"] == "NOT_STARTED"
    empty = api.answer(tmp_path, None, NOW)
    assert empty["status"] == "NOT_STARTED" and empty["signals"] == []
    (tmp_path / "start.json").write_text(json.dumps(START | {"from": "2027-03-01"}))
    assert api.answer(tmp_path, None, NOW)["status"] == "WAITING_FOR_THE_START"
    (tmp_path / "start.json").write_text(json.dumps(START | {"until": "2027-02-03"}))
    assert api.answer(tmp_path, None, NOW)["status"] == "ENDED"
    (tmp_path / "start.json").write_text("{")
    assert api.answer(tmp_path, None, NOW)["status"] == "UNREADABLE"


def test_a_waiting_an_open_and_a_half_ended_signal_are_active(place) -> None:
    (one,) = place(signal(), published(A))["signals"]
    assert one["group"] == "WITH_ORDER_FLOW" and one["tab"] == "ACTIVE"
    assert {t["state"] for t in one["trades"]} == {"WAITING"} and one["can_be_seen"]
    assert one["in_his_hours"] and one["times"]["planned_entry"] == D + 120_000

    lines = (signal(), published(A), entry(A))
    open_now = [running(A, "close"), running(A, "wide")]
    (one,) = place(*lines, open_trades=open_now)["signals"]
    close, wide = by_hand(one)
    assert close["state"] == wide["state"] == "OPEN"
    assert close["about"]["result_1_5x_usdt"] == "0.34" and not close["is_final"]
    assert (close["cost_percent"], wide["cost_percent"]) == ("20.0", "10.0")

    lines = (*lines, end(A, "close", "-4.68"))
    (one,) = place(*lines, open_trades=open_now[1:])["signals"]
    close, wide = by_hand(one)
    assert (close["state"], wide["state"], one["tab"]) == ("ENDED", "OPEN", "ACTIVE")
    assert one["outcome"] is None

    (one,) = place(*lines, end(A, "wide", "7.98"))["signals"]
    # Both ended, seen live: closed, but neither a win nor a loss before the check.
    assert one["tab"] == "CLOSED" and one["outcome"] is None and not one["final"]
    assert not one["can_be_seen"]


def checked(**more: Any) -> dict[str, Any]:
    return {
        **signal(),
        "alert": "published within 30 seconds",
        "entries": [entry(A)],
        "marks": [],
        **more,
    }


def with_results(close: Any, wide: Any) -> list[dict[str, Any]]:
    one = entry(A)
    one["stops"]["close"]["result"], one["stops"]["wide"]["result"] = close, wide
    return [one]


@pytest.mark.parametrize(
    ("close", "outcome"), [("6.11", "WIN"), ("-4.68", "LOSS"), ("0.00", "EVEN")]
)
def test_the_buttons_follow_the_close_stop_once_both_are_final(
    place, close: str, outcome: str
) -> None:
    live = (signal(), published(A), entry(A), end(A, "close", "1.23"))
    entries = with_results(end(A, "close", close), None)
    (one,) = place(*live, check={"signals": [checked(entries=entries)]})["signals"]
    assert one["outcome"] is None and one["tab"] == "ACTIVE"  # the wide one is open
    entries = with_results(end(A, "close", close), end(A, "wide", "-4.96"))
    (one,) = place(*live, check={"signals": [checked(entries=entries)]})["signals"]
    line, _ = by_hand(one)
    assert one["outcome"] == outcome and one["tab"] == "CLOSED" and one["final"]
    assert line["final"]["result_1_5x_usdt"] == close
    assert line["about"]["result_1_5x_usdt"] == "1.23"  # the live one stays beside it


def test_a_refused_wide_stop_is_no_loss_and_the_card_follows_the_close_one(
    place,
) -> None:
    refused = entry(A)
    refused["stops"]["wide"] = {"state": "over the cap", "cost_ratio": "0.125"}
    (one,) = place(signal(), published(A), refused)["signals"]
    close, wide = by_hand(one)
    assert wide["state"] == "REFUSED_OVER_THE_CAP" and wide["cost_percent"] == "12.5"
    assert wide["stop"] is wide["target"] is wide["about"] is wide["final"] is None
    assert one["tab"] == "ACTIVE" and close["state"] == "OPEN"
    refused["stops"]["close"]["result"] = end(A, "close", "6.11")
    refused["stops"]["wide"]["result"] = None
    done = {"signals": [checked(entries=[refused])]}
    (one,) = place(signal(), published(A), refused, check=done)["signals"]
    assert one["outcome"] == "WIN" and one["tab"] == "CLOSED"


def test_after_a_lost_feed_no_result_is_shown_until_the_check(place) -> None:
    lost = {
        "kind": "unresolved",
        "id": A,
        "delay": 120,
        "limit": "plain",
        "since": D + 200_000,
        "until": D + 260_000,
    }
    lines = (
        signal(),
        published(A),
        entry(A),
        lost | {"stop_kind": "close"},
        lost | {"stop_kind": "wide"},
    )
    states = [running(A, "close", "unresolved"), running(A, "wide", "unresolved")]
    (one,) = place(*lines, open_trades=states)["signals"]
    assert [t["state"] for t in by_hand(one)] == ["RESULT_NOT_KNOWN"] * 2
    assert all(t["about"] is None for t in by_hand(one)) and one["tab"] == "ACTIVE"
    entries = with_results("unresolved", "unresolved")
    (one,) = place(*lines, check={"signals": [checked(entries=entries)]})["signals"]
    assert one["tab"] == "CLOSED" and one["outcome"] is None


@pytest.mark.parametrize(
    ("line", "said"),
    [
        (published(A, 30_000), "published within 30 seconds"),
        (published(A, 30_001), "late"),
        (published(A, None), "time not known"),
        (published(A, 100, not_alerted=True), "not alerted"),
        (None, "time not known"),
    ],
)
def test_what_was_not_published_in_time_could_not_have_been_taken(
    place, line: Any, said: str
) -> None:
    lines = (signal(), line) if line else (signal(),)
    (one,) = place(*lines)["signals"]
    good = said == "published within 30 seconds"
    assert one["alert"] == said and one["can_be_seen"] is good
    assert one["group"] == ("WITH_ORDER_FLOW" if good else "COULD_NOT_HAVE_TAKEN")


def test_groups_are_counted_apart_and_his_hours_too(place) -> None:
    names = ["OF1-BTCUSDT-buy-1", "OF2-ETHUSDT-buy-2", "OF3-ETHUSDT-sell-3"]
    night = int(datetime(2027, 2, 2, 16, 59, tzinfo=UTC).timestamp()) * 1000
    lines = [
        signal(names[0]),
        published(names[0]),
        signal(names[1], flag="no", d=night),
        published(names[1], night - D + 500),
        signal(names[2], flag="not known"),
        published(names[2]),
    ]
    body = place(*lines)
    assert body["counts"]["all_hours"] == {
        "WITH_ORDER_FLOW": 1,
        "ORDER_FLOW_NOT_KNOWN": 1,
        "COULD_NOT_HAVE_TAKEN": 0,
        "PRICE_PATTERN_ONLY": 1,
    }
    # D at 22:29 Colombo, but the entry two minutes later is outside.
    assert body["counts"]["his_hours"]["PRICE_PATTERN_ONLY"] == 0
    assert [one["id"] for one in body["signals"]][-1] == names[1]  # newest first


def test_the_edges_of_his_hours() -> None:
    day = int(datetime(2027, 2, 3, tzinfo=UTC).timestamp()) * 1000
    first, last = day + 3 * 3_600_000, day + 17 * 3_600_000
    assert desk.his_hours(first, first) and not desk.his_hours(first - 1, first)
    assert desk.his_hours(first, last - 1) and not desk.his_hours(first, last)
    assert not desk.his_hours(last - 1, last - 1 + 86_400_000)


def test_a_signal_the_check_sees_differently_stands_once(place) -> None:
    other = checked(id="OF1-BTCUSDT-buy-9", d=D + 60_000, flag="no", alert="changed")
    other["entries"] = []
    (one,) = place(signal(), published(A), check={"signals": [other]})["signals"]
    assert one["id"] == "OF1-BTCUSDT-buy-9" and one["live_flag"] == "yes"
    assert one["group"] == "COULD_NOT_HAVE_TAKEN"
    assert "changed by the check" in one["marks"]


def test_a_signal_the_check_does_not_find_is_shown_without_a_result(place) -> None:
    lines = (signal(), published(A), entry(A), end(A, "close", "6.11"))
    body = place(*lines, check={"live_only": [{"id": A}]})
    (one,) = body["signals"]
    assert body["counts"]["all_hours"]["WITH_ORDER_FLOW"] == 0
    assert one["confirmed"] is False and one["outcome"] is None
    assert one["tab"] == "CLOSED" and not one["can_be_seen"]
    assert all(t["about"] is None and t["final"] is None for t in one["trades"])


def test_a_card_says_when_it_stands_beside_an_open_trade(place) -> None:
    second = "OF2-BTCUSDT-sell-2"
    lines = [
        signal(),
        published(A),
        entry(A),
        signal(second, d=D + 600_000),
        published(second),
    ]
    new, old = place(*lines)["signals"]
    assert (new["id"], new["beside_open_trade"]) == (second, "against")
    assert old["beside_open_trade"] is None
    ended = (end(A, "close", "-4.68"), end(A, "wide", "-4.96"))
    lines[3] = signal(second, d=D + 1_800_001)
    new, _ = place(*lines, *ended)["signals"]
    assert new["beside_open_trade"] is None


def test_the_feed_is_lost_when_a_stream_or_the_program_is_silent(place) -> None:
    assert place()["feed"]["state"] == "OK"
    old = place(wall_at=NOW - 15_001, updated_at=NOW - 15_001)["feed"]
    assert old["state"] == "LOST" and old["since"] == NOW - 15_001
    coins = health()["coins"]
    coins["ETHUSDT"]["book"]["lost_since"] = NOW - 5_000
    assert place(coins=coins)["feed"]["since"] == NOW - 5_000
    assert place(state="WAITING", waiting_for="the start")["feed"]["state"] == (
        "NOT_RUNNING"
    )
    off = {"kind": "started", "off_since": NOW - 7_000}
    assert place(off)["feed"]["off"] == [{"from": NOW - 7_000, "to": NOW}]


def test_a_rehearsal_shows_counts_and_nothing_else(place) -> None:
    (place.root / "start.json").write_text(json.dumps(START | {"mode": "REHEARSAL"}))
    bare = signal("OF1-BTCUSDT-x-1", side=None, run="REHEARSAL 2027-02-01")
    said = published(bare["id"], run="REHEARSAL 2027-02-01")
    again = signal("OF1-BTCUSDT-y-1", run="REHEARSAL 2027-01-13")  # an earlier try
    body = place(bare, said, again, signal("OF2-BTCUSDT-buy-7"))  # the last: a record
    assert body["status"] == "REHEARSAL" and body["signals"] == []
    assert body["counts"] is None and body["monthly_table"] is None
    counted = body["rehearsal"]
    assert counted["live_signals"] == [
        {"strategy": "OF1", "coin": "BTCUSDT", "hour_utc": 5, "count": 1}
    ]
    assert counted["published_after_ms"]["within_30_seconds"] == 1
    assert "buy" not in json.dumps(body)


def test_the_check_of_an_earlier_run_is_not_shown(place) -> None:
    body = place(signal(), check={"run": "RECORD 2027-01-13", "monthly_table": [1]})
    assert body["last_check"] is None and body["monthly_table"] is None
    assert [one["confirmed"] for one in body["signals"]] == [None]


def test_no_price_of_the_moment_and_no_place_leaves_the_api(place) -> None:
    lines = (signal(), published(A), entry(A))
    body = place(*lines, open_trades=[running(A, "close") | {"price": "12345.6"}])
    assert "12345.6" not in json.dumps(body)
    (place.root / "check" / "now.json").write_text('{"signals": 5')
    broken = api.answer(place.root, place.notes, NOW)
    assert broken["status"] == "UNREADABLE" and broken["signals"] == []
    assert str(place.root) not in json.dumps(broken)


def test_seen_is_saved_once_and_only_while_it_matters(place) -> None:
    late = "OF3-BTCUSDT-sell-5"
    place(signal(), published(A), signal(late), published(late, 40_000))

    def tap(name: str) -> tuple[int, str]:
        said = api.save_seen(place.root, place.notes, name, NOW)
        return said.status_code, json.loads(said.body).get("code", "")

    assert tap(A) == (201, "") and tap(A) == (409, "ALREADY_SEEN")
    assert tap(late) == (409, "TOO_LATE_FOR_SEEN")
    assert tap("OF9") == (404, "UNKNOWN_SIGNAL")
    (line,) = (place.notes / api.SEEN).read_text().splitlines()
    assert json.loads(line)["seen_at"] == NOW
    one = next(
        s for s in api.answer(place.root, place.notes, NOW)["signals"] if s["id"] == A
    )
    assert one["times"]["seen"] == NOW and not one["can_be_seen"]
    (place.notes / api.SEEN).write_text("{")
    assert tap(A)[1] == "NOT_SAVED"


def test_the_routes_behind_the_apps_own_gate(docker_environment) -> None:
    secret = {PROXY_HEADER: docker_environment["LOCAL_PROXY_SECRET"]}
    with client() as app:
        body = app.get(PATH, headers=secret)
        assert body.status_code == 200 and body.json()["status"] == "NOT_STARTED"
        assert body.headers["cache-control"] == "no-store"
        good = {"signal_id": "x"}
        headers = secret | {"Origin": ORIGIN}
        off = app.post(f"{PATH}/seen", json=good, headers=headers)
        assert off.status_code == 503 and off.json()["code"] == "SEEN_OFF"
        bad = app.post(f"{PATH}/seen", json={"signal_id": 5}, headers=headers)
        assert bad.status_code == 422
        assert app.post(f"{PATH}/seen", json=good, headers=secret).status_code == 421


def test_the_stack_gains_one_service_that_is_off_and_reaches_nothing() -> None:
    text = (Path(__file__).parents[2] / "compose.yaml").read_text("utf-8")
    block = text.split("  order-flow-live:\n")[1].split("\n\n")[0]
    assert 'profiles: ["order-flow"]' in block and "network_mode: bridge" in block
    assert "TRADING_PLATFORM_ORDER_FLOW_LIVE:-disabled" in block
    for word in ("POSTGRES", "SECRET", "TELEGRAM", "ports:", "KEY", "networks:"):
        assert word not in block


# ---- the daily check line --------------------------------------------------------


def line(root: Path, now: str) -> Any:
    return order_flow_check(datetime.fromisoformat(now), root)


def test_the_daily_check_line(place) -> None:
    root = place.root
    place(updated_at=NOW)
    (root / "check" / "now.json").write_text(json.dumps({"last_check": "2027-02-01"}))
    without = line(root, "2027-02-03T06:01:00+00:00")
    assert not without.ready and "lead-in file is still missing" in without.detail
    place(updated_at=NOW, lead_in_problem="the 4h candle of X is missing")
    assert (
        "missing: the 4h candle of X" in line(root, "2027-02-03T06:01:00+00:00").detail
    )
    (root / "exchange").mkdir()
    (root / "exchange" / "lead-in-2027-02-01.json").write_text("{}")
    good = line(root, "2027-02-03T06:01:00+00:00")
    assert good.ready and "last day checked: 2027-02-01" in good.detail
    behind = line(root, "2027-02-04T02:10:00+00:00")
    assert not behind.ready and "it should have 2027-02-02" in behind.detail
    assert "not running" in behind.detail
    stop = int(datetime(2027, 2, 1, 9, tzinfo=UTC).timestamp()) * 1000
    (root / "stop.json").write_text(json.dumps({"at_ms": stop}))
    after = line(root, "2027-02-09T02:10:00+00:00")
    assert after.ready and "stopped by the owner at 2027-02-01 09:00" in after.detail
    (root / "stop.json").unlink()
    (root / "check" / "now.json").unlink()
    (root / "live" / "health.json").unlink()
    fresh = line(root, "2027-02-01T02:10:00+00:00")
    assert not fresh.ready and "has not run yet" in fresh.detail
    (root / "start.json").write_text("[]")
    broken = line(root, "2027-02-01T02:10:00+00:00")
    assert not broken.ready and str(root) not in broken.detail


def test_levels_saved_for_another_moment_are_not_the_signals(place) -> None:
    levels = {"values": {"prior_day_high": "9100"}, "not_known": {}}
    saved = {"levels": levels, "event_risk": {"status": "SYNTHETIC"}}
    one = {"kind": "page", "id": A, "d": D, "page": saved}
    (row,) = place(signal(), one)["signals"]
    assert row["page"] == saved
    (row,) = place(signal(), one | {"d": D + 60_000})["signals"]
    assert row["page"]["levels"]["values"] == {}
    assert set(row["page"]["levels"]["not_known"].values()) == {"CANDLES_MISSING"}
    assert row["page"]["event_risk"]["status"] in {"KNOWN", "NOT_KNOWN"}


def test_the_owners_stop_ends_the_list(place) -> None:
    place(signal())
    (place.root / "stop.json").write_text(json.dumps({"at_ms": NOW + 1}))
    body = api.answer(place.root, place.notes, NOW)
    assert (body["status"], body["stopped_at"]) == ("RUNNING", NOW + 1)
    assert api.answer(place.root, place.notes, NOW + 1)["status"] == "ENDED"


def test_what_the_check_waits_for_and_its_replacement_candles_are_named(place) -> None:
    waits = {
        "coin": "BTCUSDT",
        "since": 1,
        "until": 2,
        "signals": [A],
        "last_look_at": None,
        "reason": None,
    }
    uncertain = [{"day": "2027-02-01", "coin": "ETHUSDT"}]
    used = {
        "replacement_candles": [7],
        "replacement_candles_in_averages": 3,
        "live_had_replacement_candles": "no",
    }
    no_rules = [{"coin": "BTCUSDT", "since": 1, "until": None}]
    more = {
        "payment_interval_not_certain": uncertain,
        "order_rules_not_known": no_rules,
        "repairs_waiting": [waits],
    }
    body = place(signal(), check={"signals": [checked(**used)], **more})
    assert body["repairs_waiting"] == [waits]
    assert body["payment_interval_not_certain"] == uncertain
    assert body["order_rules_not_known"] == no_rules
    [one] = body["signals"]
    assert one["replacement_candles"] == {
        "among_the_42": [7],
        "in_the_averages": 3,
        "live_had_them": "no",
    }
    # Not checked yet: not known, and not "none". A rehearsal names no signal.
    [one] = place(signal(), check={})["signals"]
    assert one["replacement_candles"] is None
    start = json.dumps(START | {"mode": "REHEARSAL"})
    (place.root / "start.json").write_text(start)
    body = place(check={"run": "REHEARSAL 2027-02-01", **more})
    assert body["last_check"] is not None and body["repairs_waiting"] is None
