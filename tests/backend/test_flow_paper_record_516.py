"""``order-flow-paper-v1``: the comparison, the repair and the commands.

SYNTHETIC data only."""

from __future__ import annotations

import hashlib
import io
import json
import shutil
import zipfile
from argparse import ArgumentParser
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from flow_paper_made_up import START, at
from flow_paper_world import COMMIT, HOUR, SETTINGS, World, made_up_world
from trading_platform_api.research import flow_paper_day as days
from trading_platform_api.research import flow_paper_record as commands
from trading_platform_api.research import flow_paper_repair as repairs
from trading_platform_api.research import flow_paper_table as table
from trading_platform_api.research.crowded_positioning import CrowdedError
from trading_platform_api.research.flow_paper_events import DAY, MINUTE
from trading_platform_api.research.flow_paper_readings import READINGS
from trading_platform_api.research.flow_paper_self_check import self_check
from trading_platform_api.research.read_only_report import ReadOnlyError

D = Decimal
HOLE = START + 323 * MINUTE + 1000


@pytest.fixture
def copy(tmp_path: Path) -> World:
    made = made_up_world()
    shutil.copytree(made.run, tmp_path / "run")
    return World(made.root, tmp_path / "run", made.direct)


# ---- the comparison --------------------------------------------------------------------


def listed(
    number: int, flag: str, result: str | None, strategy: str = "OF1", **more: Any
) -> list[dict[str, Any]]:
    """One made-up signal in his hours with its entry by hand and its end."""
    d = START + 4 * HOUR + number * MINUTE
    name = f"{strategy}-{number}"
    parts = more.pop("parts", [{"name": "heavy", "state": flag}])
    signal = {
        "kind": "signal", "id": name, "at": d, "d": d, "strategy": strategy,
        "coin": "BTCUSDT", "side": "buy", "flag": flag, "parts": parts,
    }  # fmt: skip
    leg = {"state": more.pop("leg", "open")}
    entry = {
        "kind": "entry", "id": name, "at": d + 120_000, "delay": 120,
        "state": more.pop("state", "entered"), "stops": {"close": leg, "wide": leg},
    }  # fmt: skip
    found = [signal | more, entry]
    if result is not None:
        found.append(
            {
                "kind": "exit", "id": name, "at": d + HOUR, "delay": 120,
                "stop_kind": "close", "limit": "plain", "result_1x": result,
                "result_1_5x": result, "planned_multiple": result,
                "exit_cost_assumed": False,
            }
        )  # fmt: skip
    return found


def row_of(facts: list[dict[str, Any]], **wanted: Any) -> dict[str, Any]:
    wanted = {
        "strategy": "OF1",
        "view": "his hours",
        "stop": "close",
        "delay": 120,
    } | wanted
    shown = table.comparison(facts, START + 30 * DAY, START, True, False)
    (row,) = [r for r in shown["rows"] if all(r[k] == v for k, v in wanted.items())]
    return row


@pytest.mark.parametrize(
    ("yes", "no", "word"),
    [(40, 60, None), (39, 61, "too few to say"), (60, 39, "too few to say")],
)
def test_figures_need_100_trades_and_40_in_each_group(
    yes: int, no: int, word: Any
) -> None:
    facts = [f for k in range(yes) for f in listed(k, "yes", "2")]
    facts += [f for k in range(no) for f in listed(100 + k, "no", "-1")]
    row = row_of(facts)
    assert row["word"] == word and row["yes"]["trades"] == yes
    assert ("usdt_a_trade_1_5x" in row["yes"]) == (word is None)
    if word is None:
        assert row["yes"]["usdt_a_trade_1_5x"] == "2.0000"
        assert row["no"] == {
            "trades": 60, "usdt_a_trade_1_5x": "-1.0000", "usdt_a_trade_1x": "-1.0000",
            "planned_losses_a_trade": "-1.0000", "winners": 0,
        }  # fmt: skip


def test_what_has_no_result_is_counted_and_never_zero() -> None:
    facts = listed(1, "not known", "5") + listed(2, "yes", None, leg="not priced")
    facts += listed(3, "yes", None, state="no price") + listed(4, "no", None)
    facts += listed(5, "yes", None, leg="over the cap")
    facts += listed(6, "yes", "3", ended_for_lost_data=True)
    hole = {**listed(7, "yes", "9")[2], "kind": "exit_if_repaired"}
    facts += listed(7, "yes", None) + [hole, hole | {"kind": "unresolved", "since": 5}]
    row = row_of(facts)
    assert row["yes"]["trades"] == row["no"]["trades"] == 0
    assert row["not_compared"] == {
        "after the end for lost data": 1,
        "no price": 1,
        "not priced": 1,
        "order flow not known": 1,
        "over the cap": 1,
        "still open": 1,
        "unresolved": 1,
    }
    assert row_of(facts, delay=30)["not_compared"]["waiting"] == 6


def test_the_parts_of_of2_and_of3_stand_apart() -> None:
    def of3(k: int, heavy: str, thin: str) -> list[dict[str, Any]]:
        parts = [{"name": "heavy", "state": heavy}, {"name": "thin", "state": thin}]
        flag = "yes" if heavy == thin == "yes" else "no"
        return listed(k, flag, "1", "OF3", parts=parts)

    facts = [f for k in range(50) for f in of3(k, "yes", "yes")]
    facts += [f for k in range(50, 95) for f in of3(k, "yes", "no")]
    facts += [f for k in range(95, 100) for f in of3(k, "no", "yes")]
    row = row_of(facts, strategy="OF3")
    combos = row["four_combinations"]
    assert [c["trades"] for c in combos] == [50, 45, 5, 0]
    assert ["usdt_a_trade_1x" in c for c in combos] == [True, True, False, False]
    parts = [{"name": "heavy_a", "state": "yes"}, {"name": "heavy_b", "state": "no"}]
    row = row_of(listed(1, "no", "1", "OF2", parts=parts), strategy="OF2")
    apart = row["each_test_apart"]
    assert apart["heavy_a"]["yes"]["trades"] == apart["heavy_b"]["no"]["trades"] == 1


def test_a_table_knows_nothing_after_its_end() -> None:
    facts = listed(1, "yes", "2")
    shown = table.comparison(facts, facts[2]["at"], START, True, False)
    row = next(r for r in shown["rows"] if r["delay"] == 120 and r["signals"])
    assert row["not_compared"] == {"still open": 1}
    assert len(shown["rows"]) == 3 * 2 * 2 * 4
    assert len(table.comparison(facts, START, START, False, False)["rows"]) == 32


def test_when_a_table_is_made() -> None:
    day = days.start_of
    assert days.table_until(day("2027-03-01"), SETTINGS, False) == day("2027-03-01")
    assert days.table_until(day("2027-03-02"), SETTINGS, False) is None
    assert days.table_until(day("2028-02-10"), SETTINGS, False) == day("2028-02-10")
    assert days.table_until(day("2028-02-11"), SETTINGS, False) is None
    assert days.table_until(day("2028-02-11"), SETTINGS, True) is None
    assert not days.whole_month(day("2027-03-01"), START)
    assert days.whole_month(day("2027-04-01"), START)
    assert not days.whole_month(day("2028-02-10"), START)


# ---- the desk's file ----------------------------------------------------------------------


def test_the_desk_file_names_every_state(copy: World) -> None:
    body = days.write_now(copy.run, days.Source(copy.root), SETTINGS)
    assert body == json.loads((copy.run / "check" / "now.json").read_text())
    assert body["run"] == "RECORD 2027-02-10"
    assert body["last_check"] == "2027-02-11" and len(body["accounts"]) == 22
    by_name = {(s["strategy"], s["coin"]): s for s in body["signals"]}
    btc, eth = by_name["OF1", "BTCUSDT"], by_name["OF3", "ETHUSDT"]
    assert btc["alert"] == "not alerted" and btc["published_at"] is None
    close = btc["entries"][3]["stops"]["close"]["result"]
    assert close["reason"] == "stop" and close["kind"] == "exit"
    assert eth["entries"][3]["stops"]["close"]["result"] == "unresolved"
    assert "raw files no longer held" not in btc["marks"]
    nowhere = days.Source(copy.run)
    again = days.write_now(copy.run, nowhere, SETTINGS)["signals"][0]
    assert "raw files no longer held" in again["marks"]


# ---- the repair -----------------------------------------------------------------------------


def lost_trades(stretch: repairs.Stretch, price: str) -> list[dict[str, Any]]:
    """Made-up public rows for exactly the lost numbers."""
    return [
        {"a": n, "p": price, "q": "1", "f": n, "l": n,
         "T": stretch.since + 1000 * (n - stretch.after), "m": True}
        for n in range(stretch.after + 1, stretch.before)
    ]  # fmt: skip


DAY_OF_HOLE = "2027-02-10"
FILE = f"ETHUSDT-aggTrades-{DAY_OF_HOLE}.zip"
SOON = START + 2 * DAY  # one day after the lost one
DEADLINE = START + 8 * DAY


def packed(rows: list[dict[str, Any]], name: str = FILE, header: bool = True) -> bytes:
    lines = [",".join(repairs.COLUMNS)] if header else []
    for row in rows:
        cells = [row[k] for k in ("a", "p", "q", "f", "l", "T")]
        lines.append(",".join(map(str, cells)) + "," + str(row["m"]).lower())
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as made:
        made.writestr(name.replace(".zip", ".csv"), "\n".join(lines) + "\n")
    return out.getvalue()


class Exchange:
    """Made-up public files by name; ``down``: the network does not answer."""

    def __init__(self, files: dict[str, bytes], now: int = SOON) -> None:
        self.files, self.now, self.asked, self.down = files, now, [], False  # type: ignore[var-annotated]
        self.sums = {
            name: f"{hashlib.sha256(raw).hexdigest()}  {name}\n".encode()
            for name, raw in files.items()
        }

    def get(self, url: str) -> bytes | None:
        self.asked.append(url)
        if self.down:
            raise CrowdedError("NETWORK_UNAVAILABLE: made up")
        name = url.rsplit("/", 1)[1]
        if name.endswith(".CHECKSUM"):
            return self.sums.get(name.removesuffix(".CHECKSUM"))
        return self.files.get(name)


def settle(copy: World, given: Exchange, way: str = repairs.ALWAYS) -> list[str]:
    plan = commands.Plan(SETTINGS, {"repairs": way}, "s" * 64)
    return commands.settle(
        copy.run, copy.root, plan, COMMIT, given.get, lambda: given.now
    )


def now_of(copy: World) -> dict[str, Any]:
    found = json.loads((copy.run / "check" / "now.json").read_text())
    assert isinstance(found, dict)
    return found


def the_hole(copy: World) -> tuple[repairs.Stretch, list[repairs.Key]]:
    ((stretch, keys),) = repairs.open_holes(copy.run)[0].items()
    return stretch, keys


def neighbours(stretch: repairs.Stretch) -> list[dict[str, Any]]:
    """The saved trades on both sides stand in the public file as well."""
    sides = ((stretch.after, stretch.since), (stretch.before, stretch.until))
    return [
        {"a": n, "p": "89850", "q": "1", "f": n, "l": n, "T": at, "m": True}
        for n, at in sides
    ]


def whole_file(copy: World, price: str = "89850", spike: str = "") -> bytes:
    stretch, _ = the_hole(copy)
    rows = lost_trades(stretch, price)
    if spike:
        rows[2]["p"] = spike
    first, last = neighbours(stretch)
    return packed([first, *rows, last])


def test_a_repair_that_finds_nothing_gives_the_trade_its_later_end(copy: World) -> None:
    stretch, keys = the_hole(copy)
    assert stretch.coin == "ETHUSDT" and stretch.since == HOLE
    assert stretch.before - stretch.after == 6 and len(keys) == 4
    before = {p: p.read_bytes() for p in (copy.run / "check").rglob("*") if p.is_file()}
    given = Exchange({FILE: whole_file(copy)})
    days.write_now(copy.run, days.Source(copy.root), SETTINGS)
    kept = json.loads((copy.run / "check" / "keep-raw.json").read_text())
    kept = kept["do_not_delete_the_raw_files_of"]
    assert [one["day"] for one in kept] == ["2027-02-09", "2027-02-10"]
    waiting = now_of(copy)["repairs_waiting"]
    assert [(w["coin"], w["since"], w["reason"]) for w in waiting] == [
        ("ETHUSDT", HOLE, None)
    ]
    assert settle(copy, given) == [
        f"ETHUSDT {stretch.after + 1} to {stretch.before - 1}: 4 trades replayed"
    ]
    url = f"{repairs.HOST}/data/futures/um/daily/aggTrades/ETHUSDT/{FILE}"
    assert given.asked == [url, f"{url}.CHECKSUM"]
    assert all(
        p.read_bytes() == raw
        for p, raw in before.items()
        if p.name not in ("now.json", "keep-raw.json")
    )
    body = now_of(copy)
    kept = json.loads((copy.run / "check" / "keep-raw.json").read_text())
    assert kept == {"do_not_delete_the_raw_files_of": []}
    assert body["repairs_waiting"] == []
    eth = next(s for s in body["signals"] if s["strategy"] == "OF3")
    end = eth["entries"][3]["stops"]["close"]["result"]
    facts = days.all_facts(copy.run)
    as_if = next(
        f for f in facts
        if f["kind"] == "exit_if_repaired" and f["delay"] == 120
        and f["stop_kind"] == "close" and f["limit"] == "plain"
    )  # fmt: skip
    assert end["result_1_5x"] == as_if["result_1_5x"] and end["reason"] == "time"
    assert "repaired from public trades" in eth["marks"]
    assert all(a["state"] == "running" for a in body["accounts"])
    for one in body["accounts"]:  # and only those that held it say so
        held = any(r["id"] == eth["id"] for r in one["rows"] if r["what"] == "entered")
        again = [{"id": eth["id"], "from": HOLE}] if held else []
        assert one["calculated_again_after_a_repair"] == again
    assert repairs.open_holes(copy.run)[0] == {}
    assert settle(copy, given) == [] and len(given.asked) == 2


def test_a_stop_in_the_lost_stretch_ends_the_trade_there(copy: World) -> None:
    stretch, _ = the_hole(copy)
    # a sell from 89,850: the close stop stands near 90,569
    settle(copy, Exchange({FILE: whole_file(copy, spike="90700")}))
    facts = days.all_facts(copy.run)
    done = [f for f in facts if f["kind"] == "repair" and f["delay"] == 120]
    ends = {f["stop_kind"]: f["end"] for f in done if f["limit"] == "plain"}
    assert set(ends) == {"close"} and ends["close"]["reason"] == "stop"
    assert ends["close"]["price"] == "90700"
    assert ends["close"]["at"] == stretch.since + 3000 and ends["close"]["repaired"]
    # the recorder's own book was there, and better than 3 bps
    assert not ends["close"]["exit_cost_assumed"]
    entry = next(
        f
        for f in facts
        if f["kind"] == "entry" and f["delay"] == 120 and f["coin"] == "ETHUSDT"
    )
    size, price = D(entry["stops"]["close"]["size"]), D(entry["price"])
    costs = D("0.0008") * size * (price + D(90700)) * D("1.5")
    assert D(ends["close"]["result_1_5x"]) == size * (price - D(90700)) - costs


def test_the_repair_uses_the_recorders_book_of_that_moment(copy: World) -> None:
    stretch, _ = the_hole(copy)
    files = repairs.raw_files(copy.run, days.Source(copy.root), stretch)
    assert list(files) == [START - DAY, START]
    source = days.Source(copy.root)
    events = copy.direct["ETHUSDT"].events
    moment = next(
        e.at for e in events
        if isinstance(e, repairs.Change) and START + HOUR < e.at < START + 9 * HOUR
    )  # fmt: skip

    def view(at: int) -> Any:
        trade = repairs.Trade(1, 1, 1, D(1), D(1), at, True)
        return repairs.book_before(copy.run, source, files, "ETHUSDT", trade)

    fresh = view(moment + 1000)
    assert isinstance(fresh, repairs.View) and fresh.at == moment
    assert fresh.band("bids") == D(180)  # 180 levels of 1 within 0.10%
    assert view(moment).at == moment - 200


def test_a_repair_waits_for_raw_files_that_are_gone(
    copy: World, tmp_path: Path
) -> None:
    root = tmp_path / "raw"
    shutil.copytree(copy.root, root)
    name = days.Source(root).files(DAY_OF_HOLE, ())[0][0]["file"]
    held = (root / name).read_bytes()
    (root / name).unlink()
    without = World(root, copy.run, copy.direct)
    given = Exchange({FILE: whole_file(copy)})
    (said,) = settle(without, given)
    assert "waits, RAW_FILES_GONE" in said and given.asked == []
    assert "RAW_FILES_GONE" in now_of(copy)["repairs_waiting"][0]["reason"]
    assert days.repair_folders(copy.run) == []
    # a file that the day's own check had named as lost never reached the copy
    folder = copy.run / "check" / DAY_OF_HOLE / "manifest.json"
    body = json.loads(folder.read_text())
    folder.write_text(json.dumps(body | {"raw_files_lost": [name]}))
    stretch, _ = the_hole(copy)
    assert repairs.raw_files(copy.run, days.Source(root), stretch)[START][1] == [name]
    folder.write_text(json.dumps(body, indent=1, sort_keys=True) + "\n")
    (root / name).write_bytes(held)
    assert "replayed" in settle(without, given)[0]


def test_a_repaired_end_holds_the_payments_until_then(copy: World) -> None:
    stretch, keys = the_hole(copy)
    facts = days.all_facts(copy.run)
    rows = lost_trades(stretch, "90700")
    key = next(k for k in keys if k[1] == 120 and k[3] == "plain")
    name, delay, stop, limit = key
    paid = [
        {
            "kind": "payment",
            "id": name,
            "delay": delay,
            "stop_kind": stop,
            "limit": limit,
            "at": when,
            "amount": amount,
        }
        for when, amount in ((rows[0]["T"], "-0.5"), (rows[0]["T"] + 1, "-9"))
    ]
    source = days.Source(copy.root)
    files = repairs.raw_files(copy.run, source, stretch)
    lost = repairs.joined(stretch, rows)
    folder = repairs.repair(
        copy.run, source, files, stretch, [key], [*facts, *paid], lost, rows, {}
    )
    (fact,) = days.rows_of(folder)
    assert fact["end"]["funding"] == "-0.5"


def test_trades_that_do_not_join_are_final_at_the_first_sound_file(
    copy: World,
) -> None:
    stretch, _ = the_hole(copy)
    rows = lost_trades(stretch, "89850")
    for wrong in (rows[1:], rows[:-1], rows[:2] + rows[3:], [*rows, rows[-1]], []):
        with pytest.raises(repairs.Impossible):
            repairs.joined(stretch, wrong)
    first, last = neighbours(stretch)
    given = Exchange({FILE: packed([first, *rows[:2], *rows[3:], last])})
    (said,) = settle(copy, given)
    assert said.endswith("no repair, the public trades do not join the saved ones")
    better = Exchange({FILE: whole_file_of(stretch, rows)})
    assert settle(copy, better) == [] and better.asked == []
    (folder,) = days.repair_folders(copy.run)
    manifest = json.loads((folder / "manifest.json").read_text())
    assert manifest["public_files_sha256"] == {
        FILE: hashlib.sha256(given.files[FILE]).hexdigest()
    }
    assert manifest["tried_at_ms"] == SOON
    ended = [
        a for a in now_of(copy)["accounts"] if a["state"] == "ended at the lost stretch"
    ]
    assert ended and all(a["since"] == HOLE for a in ended)
    eth = next(s for s in now_of(copy)["signals"] if s["strategy"] == "OF3")
    assert eth["entries"][3]["stops"]["close"]["result"] == "unresolved"
    assert now_of(copy)["repairs_waiting"] == []


def test_a_time_that_steps_back_does_not_make_a_repair_impossible() -> None:
    since, until = START + DAY - 2000, START + DAY + 4000
    stretch = repairs.Stretch("BTCUSDT", 10, 14, since, until)
    rows = lost_trades(stretch, "90000")
    for when, row in zip((since - 1, until + 1, until), rows, strict=True):
        row["T"] = when
    assert [t.at for t in repairs.joined(stretch, rows)] == [since, until, until]
    # number 12 came before midnight and 11 after it: each stands in the other file
    names = [f"BTCUSDT-aggTrades-2027-02-{day}.zip" for day in (10, 11)]
    rows[0]["T"], rows[1]["T"], rows[2]["T"] = START + DAY, START + DAY - 1, until
    files = {names[0]: packed([rows[1]], names[0])}
    files[names[1]] = packed([rows[0], rows[2]], names[1])
    got, _ = repairs.fetch(stretch, Exchange(files).get, lambda: SOON)
    assert [t.id for t in repairs.joined(stretch, got)] == [11, 12, 13]
    # so close to midnight the other file is asked for as well
    near = repairs.Stretch("BTCUSDT", 10, 14, START + DAY - 900, START + DAY - 1)
    assert repairs.fetch(near, Exchange(files).get, lambda: SOON)[0] == got
    far = repairs.Stretch("BTCUSDT", 10, 14, START + DAY - 5000, START + DAY - 1001)
    assert list(repairs.fetch(far, Exchange(files).get, lambda: SOON)[1]) == names[:1]


def test_a_look_that_the_power_cut_stops_nothing(copy: World) -> None:
    settle(copy, Exchange({}))
    path = copy.run / "check" / "repair-looks.jsonl"
    whole = path.read_text()
    path.write_bytes(whole.encode() + b'{"coin": "ETHUSDT", "af\xc3')
    given = Exchange({}, SOON + DAY)
    settle(copy, given)
    (waits,) = now_of(copy)["repairs_waiting"]
    assert waits["last_look_at"] == given.now
    assert path.read_bytes().startswith(whole.encode())
    assert len(path.read_bytes().splitlines()) == 3


def whole_file_of(stretch: repairs.Stretch, rows: list[dict[str, Any]]) -> bytes:
    first, last = neighbours(stretch)
    return packed([first, *rows, last])


def test_what_is_no_attempt_leaves_the_repair_open(copy: World) -> None:
    good = whole_file(copy)
    stretch, _ = the_hole(copy)
    rows = [*neighbours(stretch)[:1], *lost_trades(stretch, "89850")]
    other_sum = Exchange({FILE: good})
    other_sum.sums[FILE] = f"{'0' * 64}  {FILE}".encode()
    no_sum = Exchange({FILE: good})
    no_sum.sums = {}
    other_name = Exchange({FILE: good})
    other_name.sums[FILE] = other_name.sums[FILE].replace(b"ETHUSDT", b"BTCUSDT")
    down = Exchange({FILE: good}, DEADLINE + DAY)
    down.down = True
    broken = [
        packed([*rows, rows[-1]]),  # a number twice
        packed([*rows[:-1], rows[-1] | {"T": START + DAY}]),  # another day
        packed([*rows[:-1], rows[-1] | {"p": "0"}]),
        packed([*rows[:-1], rows[-1] | {"m": "?"}]),
        packed([rows[0] | {"a": "x"}, *rows[1:]], header=False),
        packed(rows, name="other.zip"),
        packed([]),
        b"no zip",
    ]
    for given, reason in (
        (Exchange({}, DEADLINE - 1), "is not published yet"),
        (other_sum, "checksum"),
        (no_sum, "checksum"),
        (other_name, "checksum"),
        (down, "could not be asked (CrowdedError)"),
        *((Exchange({FILE: raw}), "format check") for raw in broken),
    ):
        (said,) = settle(copy, given)
        assert "waits" in said and reason in said
        assert days.repair_folders(copy.run) == []
        (waits,) = now_of(copy)["repairs_waiting"]
        assert reason in waits["reason"] and waits["last_look_at"] == given.now
        assert "waiting for the repair" in {
            a["state"] for a in now_of(copy)["accounts"]
        }
    looks = (copy.run / "check" / "repair-looks.jsonl").read_text().splitlines()
    assert len(looks) == 5 + len(broken)
    # an old file without a header, on a look long after the deadline, still counts
    first, last = neighbours(stretch)
    found = packed([first, *lost_trades(stretch, "89850"), last], header=False)
    assert "replayed" in settle(copy, Exchange({FILE: found}, DEADLINE + 9 * DAY))[0]


def test_without_a_network_the_other_stretches_are_not_asked_for(
    copy: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    one, keys = the_hole(copy)
    two = repairs.Stretch("BTCUSDT", 1, 4, one.since, one.until)
    monkeypatch.setattr(repairs, "open_holes", lambda _: ({one: keys, two: []}, []))
    monkeypatch.setattr(repairs, "raw_files", lambda *_: {})
    given = Exchange({})
    given.down = True
    said = settle(copy, given)
    assert len(said) == 2 and len(given.asked) == 1
    assert all("could not be asked" in line for line in said)


def test_no_such_file_after_seven_whole_days_is_final(copy: World) -> None:
    (said,) = settle(copy, Exchange({}, DEADLINE))
    assert "no repair, the exchange does not offer" in said
    assert repairs.open_holes(copy.run)[0] == {}
    facts = days.all_facts(copy.run)
    assert {f["reason"] for f in facts if f["kind"] == "impossible"} == {
        f"the exchange does not offer {FILE}"
    }


def test_a_stretch_over_midnight_needs_both_files() -> None:
    since, until = START + DAY - 2000, START + DAY + 4000
    stretch = repairs.Stretch("BTCUSDT", 10, 16, since, until)
    names = [f"BTCUSDT-aggTrades-2027-02-{day}.zip" for day in (10, 11)]
    rows = lost_trades(stretch, "90000")  # the second of them at 00:00
    files = {names[0]: packed(rows[:1], names[0]), names[1]: packed(rows[1:], names[1])}
    got, sums = repairs.fetch(stretch, Exchange(files).get, lambda: SOON)
    assert got == rows and list(sums) == names
    assert len(repairs.joined(stretch, got)) == 5
    for name in names:
        one = {k: v for k, v in files.items() if k != name}
        with pytest.raises(repairs.NoAnswer, match="not published yet"):
            repairs.fetch(stretch, Exchange(one).get, lambda: DEADLINE - 1)
    second = {names[0]: files[names[0]]}
    with pytest.raises(repairs.NoAnswer):  # its own seven days
        repairs.fetch(stretch, Exchange(second).get, lambda: DEADLINE)
    with pytest.raises(repairs.Impossible):
        repairs.fetch(stretch, Exchange(second).get, lambda: DEADLINE + DAY)


def test_no_repairs_ends_the_accounts_and_asks_nobody(copy: World) -> None:
    given = Exchange({FILE: whole_file(copy)})
    (said,) = settle(copy, given, repairs.NEVER)
    assert said.endswith("no repairs") and given.asked == []
    ended = {a["state"] for a in now_of(copy)["accounts"]}
    assert ended == {"running", "ended at the lost stretch"}
    assert settle(copy, given, repairs.NEVER) == []
    with pytest.raises(ReadOnlyError, match="names no way"):
        settle(copy, given, "?")


def test_the_final_table_waits_for_the_last_repair(copy: World) -> None:
    good = whole_file(copy)
    shutil.rmtree(copy.run / "check")
    end = START + 6 * HOUR  # the owner's stop; ETH's trade with the hole runs on
    settings = days.Settings(START, end)
    source = days.Source(copy.root)
    plan = commands.Plan(settings, {"repairs": repairs.ALWAYS}, "s" * 64)

    def done(given: Exchange) -> list[str]:
        return commands.settle(
            copy.run, copy.root, plan, COMMIT, given.get, lambda: given.now
        )

    days.check_day(copy.run, source, settings, COMMIT, "s" * 64)
    assert done(Exchange({})) == []  # nothing open, but the record goes on
    days.check_day(copy.run, source, settings, COMMIT, "s" * 64)
    # the other limit of that trade runs until the next day
    days.check_day(copy.run, source, settings, COMMIT, "s" * 64)
    with pytest.raises(ReadOnlyError, match="RECORD_OVER"):
        days.check_day(copy.run, source, settings, COMMIT, "s" * 64)
    final = copy.run / "check" / "final-table"
    (said,) = done(Exchange({}))
    assert "waits" in said and not final.exists()
    assert "final" not in now_of(copy)["monthly_table"]
    said_last = done(Exchange({FILE: good}))[-1]
    assert "final table" in said_last
    table_now = now_of(copy)["monthly_table"]
    assert table_now["days_with_payment_interval_not_certain"] == 0
    assert table_now["final"] and table_now["until"] == START + 2 * DAY
    row = next(
        r for r in table_now["rows"]
        if (r["strategy"], r["view"], r["stop"], r["delay"])
        == ("OF3", "all hours", "close", 120)
    )  # fmt: skip
    assert sum(row[k]["trades"] for k in ("yes", "no")) == 1
    accounts = json.loads((final / "accounts.json").read_text())
    assert accounts == now_of(copy)["accounts"]
    assert done(Exchange({})) == []


def test_a_record_ends_only_when_its_last_minute_was_checked() -> None:
    carried = days.carried_from(made_up_world().run / "check" / "2027-02-09")
    clock = min(e.clock or 0 for e in carried.engines.values())
    assert days.is_done(carried) and clock < START
    assert days.is_over(carried, days.Settings(START - DAY, clock))
    assert not days.is_over(carried, days.Settings(START - DAY, clock + 1))


# ---- the commands ------------------------------------------------------------------------------


def yes(
    folder: Path, what: str, words: str = "", when: str = "2027-02-09T10:00:00Z"
) -> Path:
    """A made-up saved comment."""
    path = folder / f"{what}-{abs(hash((words, when)))}.json"
    url = "https://github.com/AnjanaKavinda/crypto-trading-ai-agent-platform/issues/516"
    body = f"{commands.MARKER.format(what)}\nSYNTHETIC, for a test. {words}"
    found = {"html_url": f"{url}#issuecomment-1", "created_at": when, "body": body}
    path.write_text(json.dumps(found))
    return path


def call(folder: Path, stage: str, now: str, **more: Any) -> None:
    parser = ArgumentParser()
    commands.add_command(parser.add_subparsers(dest="command"))
    line = ["order-flow-paper", "--stage", stage, "--folder", str(folder)]
    for name, value in more.items():
        line += [f"--{name.replace('_', '-')}", str(value)]
    args = parser.parse_args(line)
    moment = days.start_of(now[:10]) + (days.millis(now) - days.start_of(now[:10]))
    commands._stage(args, more.pop("commit", COMMIT), moment, lambda: args.raw)


def test_the_self_check_passes() -> None:
    assert "passed" in self_check()


def test_the_pinned_texts_are_the_approved_ones() -> None:
    commands.library.require(commands.library.TEXTS_FOLDER, commands.TEXTS)
    text = (commands.library.TEXTS_FOLDER / "order-flow-paper-v1.md").read_text("utf-8")
    assert "Third issue, a proposal" in text
    assert [int(r.split(".")[0]) for r in READINGS] == list(range(1, len(READINGS) + 1))


def test_protected_days_are_never_a_lead_in() -> None:
    def first(created: str) -> str:
        moment = days.millis(created)
        return days.name_of(commands.first_day(moment, moment))

    assert first("2027-02-09T10:00:00Z") == "2027-02-10"
    assert first("2027-01-02T10:00:00Z") == "2027-01-03"
    assert first("2027-01-03T10:00:00Z") == "2027-01-13"
    assert first("2027-01-11T23:59:59Z") == "2027-01-13"
    assert first("2027-01-12T00:00:00Z") == "2027-01-13"
    with pytest.raises(ReadOnlyError, match="NEEDS_A_NEW_YES"):
        commands.first_day(days.millis("2027-02-09T10:00:00Z"), START)
    assert commands.a_year_later(days.start_of("2028-02-29")) == days.start_of(
        "2029-02-28"
    )


@pytest.fixture(scope="module")
def whole(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """A raw copy whose days 9 and 10 February have a file for every hour."""
    return made_up_world().root


def test_the_band_check_takes_the_latest_allowed_whole_day(
    whole: Path, tmp_path: Path
) -> None:
    assert days.name_of(commands.band_day(whole)) == "2027-02-11"
    copy = tmp_path / "raw"
    shutil.copytree(whole, copy)
    manifest = copy / "manifests" / "2027-02-11.jsonl"
    lines = manifest.read_text().splitlines()
    manifest.write_text("\n".join(lines[1:]) + "\n")
    assert days.name_of(commands.band_day(copy)) == "2027-02-10"
    for name in ("2027-02-09", "2027-02-10"):
        old = copy / "manifests" / f"{name}.jsonl"
        text = old.read_text().replace(name, "2027-01-05")
        (copy / "manifests" / "2027-01-05.jsonl").write_text(text)
        old.unlink()
    with pytest.raises(ReadOnlyError, match="NO_DAY"):
        commands.band_day(copy)


def test_the_band_check_is_made_once_and_decides_of3(
    whole: Path, tmp_path: Path
) -> None:
    run = tmp_path / "run"
    given = yes(tmp_path, "band-check")
    with pytest.raises(ReadOnlyError, match="not the one for band-check"):
        call(
            run,
            "band-check",
            "2027-02-13T05:00:00Z",
            raw=whole,
            yes=yes(tmp_path, "day"),
        )
    call(run, "band-check", "2027-02-13T05:00:00Z", raw=whole, yes=given)
    body = json.loads((run / "band-check.json").read_text())
    assert body["day"] == "2027-02-11"
    for count in body["counts"].values():
        assert count["minute_ends"] == 1440
        assert count["bids"] == count["asks"] == 1440
    assert body["of3_starts"] is True
    assert not {"signal", "result"} & set(body)
    with pytest.raises(ReadOnlyError, match="CHECKED_BEFORE"):
        call(run, "band-check", "2027-02-13T05:00:00Z", raw=whole, yes=given)


@pytest.mark.parametrize(("known", "starts"), [(1296, True), (1295, False)])
def test_of3_needs_1296_on_every_side(
    known: int, starts: bool, whole: Path, tmp_path: Path, monkeypatch: Any
) -> None:
    good = {"minute_ends": 1440, "bids": 1440, "asks": 1440}
    counts = {"BTCUSDT": good, "ETHUSDT": good | {"asks": known}}
    monkeypatch.setattr(commands, "band_counts", lambda *_: counts)
    given = commands.read_yes(yes(tmp_path, "band-check"), "band-check")
    commands.band_check(tmp_path / "run", whole, given, COMMIT, 1)
    body = json.loads((tmp_path / "run" / "band-check.json").read_text())
    assert body["of3_starts"] is starts


def test_from_the_rehearsal_to_the_start(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: Any
) -> None:
    made = made_up_world()
    run = tmp_path / "run"
    shutil.copytree(made.run / "exchange", run / "exchange")
    trial = yes(tmp_path, "rehearsal")
    now = "2027-02-09T10:30:00Z"
    with pytest.raises(ReadOnlyError, match="NOT_READY: band-check.json"):
        call(run, "rehearsal", now, yes=trial)
    call(run, "band-check", now, raw=made.root, yes=yes(tmp_path, "band-check"))
    monkeypatch.setattr(commands, "REHEARSAL_DAYS", 2)  # 14 in the real one
    call(run, "rehearsal", now, yes=trial)
    record = json.loads((run / "start.json").read_text())
    assert (record["mode"], record["from"], record["until"]) == (
        "REHEARSAL", "2027-02-10", "2027-02-12",
    )  # fmt: skip
    with pytest.raises(ReadOnlyError, match="--fault"):
        call(run, "rehearsal", now, yes=trial)
    allow = yes(tmp_path, "freeze", "order-flow-paper-v1")
    with pytest.raises(ReadOnlyError, match="NEEDS_THE_REHEARSAL"):
        call(run, "freeze", now, yes=allow)
    first = commands.sha((run / "start.json").read_bytes())
    with pytest.raises(ReadOnlyError, match="WRONG_RECORD"):
        call(run, "day", now, raw=made.root, start_sha256="0" * 64)
    call(run, "day", now, raw=made.root, start_sha256=first)
    text = (run / "check" / "now.json").read_text()
    body = json.loads(text)
    assert body["signals"] == [] and body["counts"]["signals"] >= 2
    everything = text + "".join(
        p.read_text() for p in (run / "check").glob("*/rows.jsonl")
    )
    for word in ("buy", "sell", "stop", "price", "result", "entry"):
        assert f'"{word}' not in everything and f"-{word}-" not in everything
    assert not list((run / "check").glob("*/accounts.json"))
    call(run, "freeze", now, yes=allow)
    frozen = commands.sha((run / "freeze.json").read_bytes())
    words = f"{frozen} {commands.PUBLIC_WORDS} {repairs.ALWAYS}"
    early = yes(tmp_path, "start", words, "2027-02-09T10:29:00Z")
    with pytest.raises(ReadOnlyError, match="older than the freeze"):
        call(run, "start", now, yes=early, freeze_sha256=frozen)
    bare = yes(tmp_path, "start", frozen, "2027-02-09T11:00:00Z")
    with pytest.raises(ReadOnlyError, match="does not name daily public files"):
        call(run, "start", "2027-02-09T11:30:00Z", yes=bare, freeze_sha256=frozen)
    for said in ("", f"{repairs.ALWAYS} or {repairs.NEVER}"):
        wrong = f"{frozen} {commands.PUBLIC_WORDS} {said}"
        unclear = yes(tmp_path, "start", wrong, "2027-02-09T11:00:00Z")
        with pytest.raises(ReadOnlyError, match="exactly one of the two ways"):
            call(
                run, "start", "2027-02-09T11:30:00Z", yes=unclear, freeze_sha256=frozen
            )
    good = yes(tmp_path, "start", words, "2027-02-09T11:00:00Z")
    with pytest.raises(ReadOnlyError, match="OTHER_CODE"):
        start = commands.read_yes(good, "start")
        commands.begin(run, start, "1" * 40, frozen, at("2027-02-09") + 1)
    call(run, "start", "2027-02-09T11:30:00Z", yes=good, freeze_sha256=frozen)
    record = json.loads((run / "start.json").read_text())
    assert record["mode"] == "RECORD" and record["until"] == "2028-02-10"
    assert record["of3"] is True and record["repairs"] == repairs.ALWAYS
    assert (run / "rehearsal-1" / "check" / "now.json").exists()
    assert not (run / "check").exists()
    digest = commands.sha((run / "start.json").read_bytes())
    monkeypatch.setattr(commands, "http_get", Exchange({}).get)
    monkeypatch.setattr(commands, "_clock", lambda: SOON)
    call(run, "day", now, raw=made.root, start_sha256=digest)
    assert "checked: 2027-02-09, 2027-02-10, 2027-02-11" in capsys.readouterr().out
    direct = days.all_facts(made.run)
    mine = [f for f in days.all_facts(run) if f["at"] < START + 2 * DAY]
    assert [f for f in mine if f["kind"] != "alert"] == [
        f for f in direct if f["kind"] != "alert"
    ]
    word = yes(tmp_path, "stop", digest, "2027-02-11T10:00:00Z")
    call(run, "stop", "2027-02-11T10:01:00Z", yes=word, start_sha256=digest)
    stopped = json.loads((run / "stop.json").read_text())["at_ms"]
    assert stopped >= at("2027-02-12") - MINUTE  # that day was checked already
    settings = commands.plan_of(run, digest, COMMIT).settings
    assert settings.end == stopped


def test_the_freeze_refuses_other_rules(tmp_path: Path) -> None:
    allow = yes(tmp_path, "freeze", "order-flow-paper-v1")
    run = tmp_path / "run"
    (run / "check").mkdir(parents=True)
    shutil.copytree(
        made_up_world().run / "check" / "2027-02-11", run / "check" / "2027-02-11"
    )
    base = {"study": commands.STUDY, "rules_code_sha256": "other", "of3_starts": True}
    (run / "band-check.json").write_text(json.dumps(base))
    trial = base | {"mode": "REHEARSAL", "until": "2027-02-12"}
    (run / "start.json").write_text(json.dumps(trial))
    with pytest.raises(ReadOnlyError, match="RULES_CHANGED"):
        call(run, "freeze", "2027-02-09T10:30:00Z", yes=allow)


def test_a_new_rehearsal_after_a_fault_keeps_the_old_one(tmp_path: Path) -> None:
    run = tmp_path / "run"
    run.mkdir()
    band = {"study": commands.STUDY, "of3_starts": False}
    (run / "band-check.json").write_text(json.dumps(band))
    trial = yes(tmp_path, "rehearsal")
    call(run, "rehearsal", "2027-02-09T10:30:00Z", yes=trial)
    other = yes(tmp_path, "rehearsal", when="2027-02-12T00:00:00Z")
    body = json.loads(other.read_text())
    body["html_url"] = body["html_url"].replace("-1", "-2")
    other.write_text(json.dumps(body))
    with pytest.raises(ReadOnlyError, match="WRONG_APPROVAL"):
        call(run, "rehearsal", "2027-02-12T09:00:00Z", yes=other, fault="made up")
    call(run, "rehearsal", "2027-02-12T09:00:00Z", yes=trial, fault="a made-up fault")
    record = json.loads((run / "start.json").read_text())
    assert (record["from"], record["until"]) == ("2027-02-13", "2027-02-27")
    assert record["technical_fault_of_the_last_try"] == "a made-up fault"
    assert record["of3"] is False
    assert (run / "rehearsal-1" / "start.json").exists()


def test_a_stop_ends_signals_and_entries_and_then_the_record(
    tmp_path: Path,
) -> None:
    made = made_up_world()
    run = tmp_path / "run"
    shutil.copytree(made.run / "exchange", run / "exchange")
    for day in (START - DAY, START):  # both were asked too late; one is of the record
        path = run / "exchange" / f"{days.name_of(day)}.json"
        body = json.loads(path.read_text())
        body["funding_interval_asked_at"] = day + 2 * DAY + 1
        path.write_text(json.dumps(body))
    end = START + 4 * HOUR + 4 * MINUTE  # one minute after OF1's D
    settings = days.Settings(START, end)
    source = days.Source(made.root)
    for _ in range(2):
        days.check_day(run, source, settings, COMMIT, "s" * 64)
    facts = days.all_facts(run)
    assert [f["id"] for f in facts if f["kind"] == "signal"] == [
        "OF1-BTCUSDT-buy-20270210T0403Z"
    ]
    states = {f["delay"]: f["state"] for f in facts if f["kind"] == "entry"}
    assert states == {
        2: "entered",
        30: "no price",
        60: "after the end",
        120: "after the end",
    }
    last = run / "check" / "2027-02-10"
    assert days.is_done(days.carried_from(last))
    shown = json.loads((last / "month.json").read_text())
    assert shown["until"] == START + DAY and shown["part_month"]
    assert shown["days_with_payment_interval_not_certain"] == 1
    with pytest.raises(ReadOnlyError, match="RECORD_OVER"):
        days.check_day(run, source, settings, COMMIT, "s" * 64)


def test_a_record_on_a_protected_day_is_refused(tmp_path: Path) -> None:
    source = days.Source(tmp_path)
    for start in ("2027-01-05", "2027-01-11", "2027-01-12"):
        first = days.start_of(start)
        settings = days.Settings(first, first + DAY)
        with pytest.raises(ReadOnlyError, match="PROTECTED_DAY"):
            days.check_day(tmp_path, source, settings, COMMIT, "")
