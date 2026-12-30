"""``order-flow-paper-v1``: the comparison, the repair and the commands.

SYNTHETIC data only."""

from __future__ import annotations

import json
import shutil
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
    assert days.table_until(day("2028-02-11"), SETTINGS, True) == day("2028-02-12")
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
        {"a": n, "f": n, "l": n, "p": price, "q": "1", "m": True,
         "T": stretch.since + 1000 * (n - stretch.after)}
        for n in range(stretch.after + 1, stretch.before)
    ]  # fmt: skip


def plan(approved: bool = True) -> commands.Plan:
    record = {"approval": "a yes", "repairs_approved": approved}
    return commands.Plan(SETTINGS, record, "s" * 64)


def exchange(rows: list[dict[str, Any]], asked: list[str]) -> Any:
    def get(url: str) -> bytes:
        asked.append(url)
        number = int(url.split("fromId=")[1].split("&")[0])
        limit = int(url.split("limit=")[1])
        return json.dumps([r for r in rows if r["a"] >= number][:limit]).encode()

    return get


def test_a_repair_that_finds_nothing_gives_the_trade_its_later_end(copy: World) -> None:
    ((stretch, keys),) = repairs.open_holes(copy.run)[0].items()
    assert stretch.coin == "ETHUSDT" and stretch.since == HOLE
    assert stretch.before - stretch.after == 6 and len(keys) == 4
    asked: list[str] = []
    before = {p: p.read_bytes() for p in (copy.run / "check").rglob("*") if p.is_file()}
    get = exchange(lost_trades(stretch, "89850"), asked)
    said = commands.repair_all(copy.run, copy.root, plan(), COMMIT, None, get)
    assert said == [
        f"ETHUSDT {stretch.after + 1} to {stretch.before - 1}: 4 trades replayed"
    ]
    assert asked == [
        repairs.URL.format(coin="ETHUSDT", number=stretch.after + 1, limit=5)
    ]
    assert all(p.read_bytes() == raw for p, raw in before.items())
    body = json.loads((copy.run / "check" / "now.json").read_text())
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
    assert repairs.open_holes(copy.run)[0] == {}
    assert commands.repair_all(copy.run, copy.root, plan(), COMMIT, None, get) == []


def test_a_stop_in_the_lost_stretch_ends_the_trade_there(copy: World) -> None:
    ((stretch, _),) = repairs.open_holes(copy.run)[0].items()
    rows = lost_trades(stretch, "89850")
    rows[2]["p"] = "90700"  # a sell from 89,850: the close stop stands near 90,569
    get = exchange(rows, [])
    commands.repair_all(copy.run, copy.root, plan(), COMMIT, None, get)
    facts = days.all_facts(copy.run)
    done = [f for f in facts if f["kind"] == "repair" and f["delay"] == 120]
    ends = {f["stop_kind"]: f["end"] for f in done if f["limit"] == "plain"}
    assert set(ends) == {"close"} and ends["close"]["reason"] == "stop"
    assert ends["close"]["price"] == "90700"
    assert ends["close"]["at"] == rows[2]["T"] and ends["close"]["repaired"]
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
    ((stretch, _),) = repairs.open_holes(copy.run)[0].items()
    trade = repairs.joined(stretch, lost_trades(stretch, "89850"))[0]
    source = days.Source(copy.root)
    events = copy.direct["ETHUSDT"].events
    moment = next(
        e.at for e in events
        if isinstance(e, repairs.Change) and START + HOUR < e.at < START + 9 * HOUR
    )  # fmt: skip
    fresh = repairs.Trade(1, 1, 1, D(1), D(1), moment + 1000, True)
    view = repairs.book_before(copy.run, source, "ETHUSDT", fresh)
    assert isinstance(view, repairs.View) and view.at == moment
    assert view.band("bids") == D(180)  # 180 levels of 1 within 0.10%
    exact = repairs.Trade(1, 1, 1, D(1), D(1), moment, True)
    earlier = repairs.book_before(copy.run, source, "ETHUSDT", exact)
    assert isinstance(earlier, repairs.View) and earlier.at == moment - 200
    nowhere = days.Source(copy.run)
    assert isinstance(repairs.book_before(copy.run, nowhere, "ETHUSDT", trade), str)


def test_a_repaired_end_holds_the_payments_until_then(copy: World) -> None:
    ((stretch, keys),) = repairs.open_holes(copy.run)[0].items()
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
    folder = repairs.repair(copy.run, source, stretch, [key], [*facts, *paid], rows, {})
    (fact,) = days.rows_of(folder)
    assert fact["end"]["funding"] == "-0.5"


def test_public_trades_must_join_on_both_sides(copy: World) -> None:
    ((stretch, _),) = repairs.open_holes(copy.run)[0].items()
    rows = lost_trades(stretch, "89850")
    late = [*rows[:-1], rows[-1] | {"T": stretch.until + 1}]
    for wrong in (rows[1:], rows[:-1], rows[:2] + rows[3:], late, []):
        with pytest.raises(ReadOnlyError, match="REPAIR_NOT_POSSIBLE"):
            get = exchange(wrong, [])
            commands.repair_all(copy.run, copy.root, plan(), COMMIT, None, get)
    assert days.repair_folders(copy.run) == []


def test_a_repair_needs_a_yes_and_impossible_ends_the_accounts(
    copy: World, tmp_path: Path
) -> None:
    ((stretch, _),) = repairs.open_holes(copy.run)[0].items()
    get = exchange(lost_trades(stretch, "89850"), asked := [])
    with pytest.raises(ReadOnlyError, match="NEEDS_A_YES"):
        commands.repair_all(copy.run, copy.root, plan(False), COMMIT, None, get)
    other = yes(tmp_path, "repair", "ETHUSDT 1")
    if f"ETHUSDT {stretch.after + 1}" != "ETHUSDT 1":
        with pytest.raises(ReadOnlyError, match="does not name"):
            commands.repair_all(copy.run, copy.root, plan(False), COMMIT, other, get)
    assert asked == []
    signal = next(
        f["id"] for f in days.all_facts(copy.run) if f["kind"] == "unresolved"
    )
    repairs.impossible(copy.run, signal, {"approval": "a yes"})
    body = days.write_now(copy.run, days.Source(copy.root), SETTINGS)
    ended = [a for a in body["accounts"] if a["state"] == "ended at the lost stretch"]
    assert ended and all(a["since"] == HOLE for a in ended)
    eth = next(s for s in body["signals"] if s["strategy"] == "OF3")
    assert eth["entries"][3]["stops"]["close"]["result"] == "unresolved"
    assert repairs.open_holes(copy.run)[0] == {}
    with pytest.raises(ReadOnlyError, match="NOTHING_UNRESOLVED"):
        repairs.impossible(copy.run, signal, {})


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
    monkeypatch.setattr(commands, "NOTE", ("made up",))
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
    monkeypatch.setattr(commands, "NOTE", ())
    words = f"{frozen} {commands.PUBLIC_WORDS}"
    early = yes(tmp_path, "start", words, "2027-02-09T10:29:00Z")
    with pytest.raises(ReadOnlyError, match="older than the freeze"):
        call(run, "start", now, yes=early, freeze_sha256=frozen)
    bare = yes(tmp_path, "start", frozen, "2027-02-09T11:00:00Z")
    with pytest.raises(ReadOnlyError, match="does not name daily public files"):
        call(run, "start", "2027-02-09T11:30:00Z", yes=bare, freeze_sha256=frozen)
    good = yes(tmp_path, "start", words, "2027-02-09T11:00:00Z")
    with pytest.raises(ReadOnlyError, match="OTHER_CODE"):
        start = commands.read_yes(good, "start")
        commands.begin(run, start, "1" * 40, frozen, at("2027-02-09") + 1)
    call(run, "start", "2027-02-09T11:30:00Z", yes=good, freeze_sha256=frozen)
    record = json.loads((run / "start.json").read_text())
    assert record["mode"] == "RECORD" and record["until"] == "2028-02-10"
    assert record["of3"] is True and record["repairs_approved"] is False
    assert (run / "rehearsal-1" / "check" / "now.json").exists()
    assert not (run / "check").exists()
    digest = commands.sha((run / "start.json").read_bytes())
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


def test_the_freeze_refuses_without_the_note_and_with_other_rules(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    allow = yes(tmp_path, "freeze", "order-flow-paper-v1")
    with pytest.raises(
        ReadOnlyError, match="NEEDS_THE_READINGS_NOTE: readings 6, 7, 10"
    ):
        call(tmp_path / "run", "freeze", "2027-02-09T10:30:00Z", yes=allow)
    run = tmp_path / "run"
    (run / "check").mkdir(parents=True)
    shutil.copytree(
        made_up_world().run / "check" / "2027-02-11", run / "check" / "2027-02-11"
    )
    base = {"study": commands.STUDY, "rules_code_sha256": "other", "of3_starts": True}
    (run / "band-check.json").write_text(json.dumps(base))
    trial = base | {"mode": "REHEARSAL", "until": "2027-02-12"}
    (run / "start.json").write_text(json.dumps(trial))
    monkeypatch.setattr(commands, "NOTE", ("made up",))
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
    with pytest.raises(ReadOnlyError, match="RECORD_OVER"):
        days.check_day(run, source, settings, COMMIT, "s" * 64)


def test_a_record_on_a_protected_day_is_refused(tmp_path: Path) -> None:
    source = days.Source(tmp_path)
    for start in ("2027-01-05", "2027-01-11", "2027-01-12"):
        first = days.start_of(start)
        settings = days.Settings(first, first + DAY)
        with pytest.raises(ReadOnlyError, match="PROTECTED_DAY"):
            days.check_day(tmp_path, source, settings, COMMIT, "")
