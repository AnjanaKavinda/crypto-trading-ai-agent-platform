"""``l2-free-pilot-v1`` (#516): BTC and ETH of 2025 and 2026 first, the stop at the
vendor's block, the two finished days, and the tool that makes the one read.

Every price, size, trade, count and file here is SYNTHETIC. No network, no real data.
"""

from __future__ import annotations

import hashlib
import json
import shutil
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import httpx
import pytest
import test_l2_stage1_516 as t
from trading_platform_api.research import l2_pilot0 as stage0
from trading_platform_api.research import l2_pilot1 as l1
from trading_platform_api.research import l2_read as rd
from trading_platform_api.research.read_only_report import ReadOnlyError

BTC, ETH = l1.FIRST_COINS
YES = t.CHOICE.run_approval
GOOD_TIME = datetime(2027, 1, 20, tzinfo=UTC)
FIRST_DAYS = (
    "2026-10-01 2026-07-01 2026-04-01 2026-01-01"
    " 2025-10-01 2025-07-01 2025-04-01 2025-01-01"
).split()


class World(t.World):
    """A SYNTHETIC vendor that has every day, and notes every request."""

    def __init__(self, tmp_path: Path) -> None:
        super().__init__(tmp_path)
        self.asked: list[tuple[str, str]] = []
        self.answers: dict[str, httpx.Response] = {}

    def __call__(self, request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        _, kind, year, month, day, file = url.rsplit("/", 5)
        name = f"{file.split('.')[0]}-{year}-{month}-{day}"
        self.asked.append((request.method, name))
        for part, answer in self.answers.items():
            if part in f"{request.method} {name}":
                return answer
        body = self.bodies[(kind, file.split(".")[0])]
        if request.method == "HEAD":
            return httpx.Response(200, headers={"content-length": str(len(body))})
        return httpx.Response(200, stream=httpx.ByteStream(body))

    def got(self) -> list[str]:
        """Each downloaded coin-day once, in order."""
        return list(dict.fromkeys(n for method, n in self.asked if method == "GET"))


@pytest.fixture
def world(tmp_path: Path, monkeypatch: Any) -> World:
    for name, value in (
        ("ANY_DAY", Decimal(0)),
        ("GOOD_DAY", Decimal(0)),
        ("KNOWN", {}),
        ("MAX_FAR", Decimal(1)),
        ("BEST_USED", 0),
        ("MAX_DAYS", Decimal(10**9)),
        ("check_space", lambda root, floor: None),
        ("check_code", lambda checkout, commit: commit),
        ("check_texts", lambda repo: None),
        ("low_priority", lambda: "unchanged"),
    ):
        monkeypatch.setattr(l1, name, value)
    return World(tmp_path / "vendor")


def a_run(world: World, root: Path, **change: Any) -> tuple[l1.Run, list[str]]:
    run, said = t.a_run(world, root)
    now = change.pop("now", GOOD_TIME)
    run.vendor.now = lambda: now
    return replace(run, **({"download_again": YES} | change)), said


SIXTEEN = l1.Choice(l1.FIRST_16, YES, None)
FORTY_EIGHT = l1.Choice(l1.FIRST_48, YES, YES)


# ---- the order and the requests ---------------------------------------------------------


def test_the_three_fixed_plans() -> None:
    assert [d.isoformat() for d in l1.fixed_days("16-days")] == FIRST_DAYS
    more = l1.fixed_days("48-days")
    assert more[:8] == l1.fixed_days("16-days") and len(more) == 24
    assert [d.isoformat() for d in (more[8], more[9], more[-1])] == [
        "2026-12-01",
        "2026-11-01",
        "2025-02-01",
    ]
    whole = l1.fixed_days("88-days")
    assert whole[:24] == more and len(whole) == len(set(whole)) == 44
    assert [whole[24], whole[-1]] == [date(2024, 10, 1), date(2020, 1, 1)]
    assert {d.month for d in whole[24:]} == {1, 4, 7, 10}


def test_the_first_run_asks_for_its_16_days_alone_and_shows_no_count(
    world: World, tmp_path: Path
) -> None:
    run, said = a_run(world, tmp_path / "data")
    assert l1.run_stage1(run, SIXTEEN) == {"coin_days": 16, "missing": []}
    order = [f"{coin}-{day}" for day in FIRST_DAYS for coin in (BTC, ETH)]
    assert world.got() == order
    assert {name for _, name in world.asked} == set(order)
    assert sum(method == "HEAD" for method, _ in world.asked) == 32
    text = "\n".join(said).lower()
    for word in ("event", "detector", "reliable", "fragile", "refill", "wall"):
        assert word not in text

    # The extension on the same commit asks for its new days alone.
    world.asked.clear()
    found = l1.run_stage1(a_run(world, tmp_path / "data")[0], FORTY_EIGHT)
    assert found == {"coin_days": 48, "missing": []}
    assert len(world.got()) == 32 and not {n for _, n in world.asked} & set(order)
    assert world.got()[:3] == [
        f"{BTC}-2026-12-01",
        f"{ETH}-2026-12-01",
        f"{BTC}-2026-11-01",
    ]


def test_a_late_day_never_leaves_the_plan_and_an_old_one_may(
    world: World, tmp_path: Path
) -> None:
    world.answers = {
        f"{BTC}-2025-01-01": httpx.Response(404),
        f"{BTC}-2020-01-01": httpx.Response(404),
    }
    run, _ = a_run(world, tmp_path / "data")
    found = l1.run_stage1(run, SIXTEEN)
    assert found is not None and found["missing"] == [(BTC, date(2025, 1, 1))]
    run = replace(run, plan=l1.ALL_88)
    order = l1.order_of(l1.load_listing(run), l1.ALL_88)
    assert len(order) == 87 and (BTC, date(2020, 1, 1)) not in order
    assert (ETH, date(2020, 1, 1)) in order


@pytest.mark.parametrize("status", [400, 401, 402, 403, 407, 408, 425, 451])
def test_another_error_answer_is_not_a_missing_file(
    world: World, tmp_path: Path, status: int
) -> None:
    where = f"GET {BTC}-2026-07-01"
    world.answers = {where: httpx.Response(status)}
    run, _ = a_run(world, tmp_path)
    with pytest.raises(ReadOnlyError, match=f"HTTP {status}.*the day stays open"):
        l1.run_stage1(run, SIXTEEN)
    assert not run.done((BTC, date(2026, 7, 1))) and len(world.got()) == 3
    world.answers = {}
    assert l1.run_stage1(run, SIXTEEN) == {"coin_days": 16, "missing": []}


@pytest.mark.parametrize("status", [404, 410])
def test_no_such_file_is_a_missing_day(
    world: World, tmp_path: Path, status: int
) -> None:
    world.answers = {f"GET {BTC}-2026-07-01": httpx.Response(status)}
    run, _ = a_run(world, tmp_path)
    missing = [(BTC, date(2026, 7, 1))]
    assert l1.run_stage1(run, SIXTEEN) == {"coin_days": 16, "missing": missing}


# ---- the vendor's block -----------------------------------------------------------------


LATER = datetime(2027, 1, 23, 8, 30, tzinfo=UTC)


@pytest.mark.parametrize(
    ("header", "words"),
    [
        (str(int((LATER - GOOD_TIME).total_seconds())), "until 2027-01-23 08:30 UTC"),
        ("Sat, 23 Jan 2027 08:30:00 GMT", "until 2027-01-23 08:30 UTC"),
        ("601", "until 2027-01-20 00:10 UTC"),
        ("", "gives no date"),
        ("soon", "gives no date"),
    ],
)
@pytest.mark.parametrize("method", ["HEAD", "GET"])
def test_a_block_ends_the_run_at_once_and_names_the_date(
    world: World, tmp_path: Path, capsys: Any, method: str, header: str, words: str
) -> None:
    where = f"{method} {ETH}-2026-07-01"
    world.answers = {where: httpx.Response(429, headers={"retry-after": header})}
    vendor = a_run(world, tmp_path / "data")[0].vendor
    given = command(tmp_path)
    assert l1.run_command(given, vendor) == 5
    out, _ = capsys.readouterr()
    assert words in out and "asks nothing more" in out
    # A named long wait is asked for once. Without a date, the usual few tries.
    tries = sum(f"{m} {n}" == where for m, n in world.asked)
    assert tries == (1 if words.startswith("until") else 14)
    assert world.asked[-1] == (method, f"{ETH}-2026-07-01")
    done = list((tmp_path / "data").glob("stage1/*/timing/*.json"))
    assert len(done) == (3 if method == "GET" else 0)

    world.answers = {}
    world.asked.clear()
    assert l1.run_command(given, vendor) == 0
    assert len(world.got()) == 16 - len(done)
    assert "No count is shown" in capsys.readouterr().out
    assert not (tmp_path / "out").exists()


def test_a_short_wait_is_still_waited_out() -> None:
    answers = iter([httpx.Response(429, headers={"retry-after": "600"})])
    slept: list[float] = []
    vendor = stage0.Vendor(
        httpx.MockTransport(lambda _: next(answers, httpx.Response(404))), slept.append
    )
    assert vendor.size("https://example.test/a", "a") == (404, None)
    assert 600.0 in slept


# ---- the dates --------------------------------------------------------------------------


def command(tmp_path: Path, **change: Any) -> SimpleNamespace:
    given = {"plan": l1.FIRST_16, "owner_choice": None, "download_again": YES}
    return t.command(tmp_path, **(given | change))


def test_no_request_before_the_block_ends(world: World, tmp_path: Path) -> None:
    early = l1.BLOCK_ENDS - timedelta(seconds=1)
    for choice in (SIXTEEN, FORTY_EIGHT, l1.Choice("all", YES, YES)):
        run, _ = a_run(world, tmp_path / "data", now=early)
        with pytest.raises(ReadOnlyError, match="TOO_EARLY"):
            l1.run_stage1(run, choice)
    assert world.asked == []
    run, _ = a_run(world, tmp_path / "data", now=early, vendor_permission=YES)
    assert l1.run_stage1(run, SIXTEEN) is not None
    run, _ = a_run(world, tmp_path / "other", now=l1.BLOCK_ENDS)
    assert l1.run_stage1(run, SIXTEEN) is not None


def test_the_last_date_is_for_the_first_16_only(world: World, tmp_path: Path) -> None:
    late, root = datetime(2027, 3, 2, tzinfo=UTC), tmp_path / "data"
    for choice in (SIXTEEN, FORTY_EIGHT):
        run, _ = a_run(world, root, now=late)
        with pytest.raises(ReadOnlyError, match="for the first 16 only: an extension"):
            l1.run_stage1(run, choice)
    assert world.asked == []
    run, _ = a_run(world, root, now=late - timedelta(seconds=1))
    assert l1.run_stage1(run, SIXTEEN) is not None
    run, _ = a_run(world, root, now=late)
    assert l1.run_stage1(run, FORTY_EIGHT) == {"coin_days": 48, "missing": []}


def test_the_last_date_is_looked_at_before_every_coin_day(
    world: World, tmp_path: Path
) -> None:
    run, _ = a_run(world, tmp_path)
    run.vendor.now = lambda: datetime(2027, 3, 1 + (len(world.got()) >= 5), tzinfo=UTC)
    with pytest.raises(ReadOnlyError, match="LAST_DATE_PASSED"):
        l1.run_stage1(run, SIXTEEN)
    assert len(world.got()) == 5


def test_every_other_plan_and_every_option_needs_an_address(
    world: World, tmp_path: Path, capsys: Any
) -> None:
    vendor = a_run(world, tmp_path / "data")[0].vendor
    for change in (
        {"plan": "48-days"},
        {"plan": "88-days"},
        {"run_approval": None},
        {"download_again": "yes"},
        {"vendor_permission": "yes"},
    ):
        assert l1.run_command(command(tmp_path, **change), vendor) == 2
        assert "NOT_APPROVED" in capsys.readouterr().err
    assert world.asked == []


@pytest.mark.parametrize("plan", ["all", "quarterly"])
def test_the_earlier_plans_are_refused_also_with_a_yes(
    world: World, tmp_path: Path, capsys: Any, plan: str
) -> None:
    vendor = a_run(world, tmp_path / "data")[0].vendor
    given = command(tmp_path, plan=plan, owner_choice=YES)
    assert l1.run_command(given, vendor) == 2
    assert f"PLAN_CLOSED: '{plan}'" in capsys.readouterr().err
    assert world.asked == [] and not (tmp_path / "out").exists()


# ---- the two finished days --------------------------------------------------------------


def raw_files(world: World, tmp_path: Path) -> Path:
    """What the first run downloaded, and its lines in the manifest. SYNTHETIC."""
    folder = tmp_path / "raw"
    folder.mkdir()
    for coin in (BTC, ETH):
        for kind in stage0.KINDS:
            body = world.bodies[(kind, coin)]
            name = stage0.file_name(kind, coin, l1.TIMED_DAY)
            (folder / name).write_bytes(body)
            l1.append_manifest(
                tmp_path / "data",
                coin,
                {
                    "stage": 1,
                    "day": l1.TIMED_DAY.isoformat(),
                    "kind": kind,
                    "file": name,
                    "bytes": len(body),
                    "sha256": hashlib.sha256(body).hexdigest(),
                },
            )
    return folder


def test_kept_raw_files_are_processed_again_and_not_downloaded(
    world: World, tmp_path: Path
) -> None:
    folder = raw_files(world, tmp_path)
    before = rd.tree(folder)
    run, said = a_run(world, tmp_path / "data", raw_files=folder, download_again=None)
    assert l1.run_stage1(run, SIXTEEN) is not None
    assert len(world.got()) == 14 and not any("2026-10-01" in n for n in world.got())
    assert rd.tree(folder) == before and sum("no download" in s for s in said) == 2
    kept = run.read((BTC, l1.TIMED_DAY), "timing")
    assert kept["raw_files"].startswith("kept") and "second_pass_seconds" in kept
    # The same results as from a download.
    other, _ = a_run(world, tmp_path / "other")
    l1.run_stage1(other, SIXTEEN)
    for part in ("counts", "mids"):
        for coin in (BTC, ETH):
            item = (coin, l1.TIMED_DAY)
            assert (
                run.path(item, part).read_bytes() == other.path(item, part).read_bytes()
            )


@pytest.mark.parametrize("fault", ["no folder", "gone", "changed", "no manifest"])
def test_gone_raw_files_stop_the_run_before_any_request(
    world: World, tmp_path: Path, fault: str
) -> None:
    folder = raw_files(world, tmp_path)
    file = folder / stage0.file_name(stage0.TRADES, ETH, l1.TIMED_DAY)
    if fault == "gone":
        file.unlink()
    elif fault == "changed":
        file.write_bytes(file.read_bytes() + b"x")
    elif fault == "no manifest":
        (tmp_path / "data" / "manifest" / f"{ETH}.jsonl").unlink()
    given = None if fault == "no folder" else folder
    run, _ = a_run(world, tmp_path / "data", raw_files=given, download_again=None)
    named = "BTCUSDT-2026-10-01, ETHUSDT" if fault == "no folder" else "GONE: ETHUSDT"
    with pytest.raises(ReadOnlyError, match=f"{named}.*--download-again"):
        l1.run_stage1(run, SIXTEEN)
    assert world.asked == []
    # With the owner's yes, only what is gone is downloaded again.
    assert l1.run_stage1(replace(run, download_again=YES), SIXTEEN) is not None
    assert len(world.got()) == (16 if fault == "no folder" else 15)


# ---- the one read -----------------------------------------------------------------------


@pytest.fixture(scope="module")
def form(tmp_path_factory: Any) -> dict[str, Any]:
    return rd.synthetic_counts(tmp_path_factory.mktemp("form"))


def a_read(tmp_path: Path, which: str = rd.FIRST, **change: Any) -> rd.Read:
    given: dict[str, Any] = {
        "data": tmp_path / "data",
        "out": tmp_path / "out",
        "marks": tmp_path / "home",
        "commit": "1" * 40,
        "run_commit": t.COMMIT,
        "approval": YES,
        "now": lambda: datetime(2027, 3, 5, tzinfo=UTC),
    }
    return rd.Read(which, **(given | change))


def output(tmp_path: Path) -> Path:
    return tmp_path / "data" / "stage1" / t.COMMIT


def made(tmp_path: Path, form: Any, which: str = rd.FIRST, **years: Any) -> Path:
    coins = {"btc": BTC, "eth": ETH}
    given = {(coins[k[:3]], int(k[3:])): v for k, v in years.items()}
    rd.synthetic_output(output(tmp_path), form, which, given)
    return output(tmp_path)


def report_of(tmp_path: Path, which: str = rd.FIRST) -> dict[str, Any]:
    text = (tmp_path / "out" / f"{rd.read_name(which)}.json").read_text("utf-8")
    found: dict[str, Any] = json.loads(text)
    return found


def test_the_read_of_a_real_runs_output_opens_no_mid(
    world: World, tmp_path: Path
) -> None:
    run, _ = a_run(world, tmp_path / "data")
    l1.run_stage1(run, SIXTEEN)
    shutil.rmtree(run.folder / "mids")  # so that opening one would fail
    before = rd.tree(tmp_path / "data")
    text = rd.read_once(a_read(tmp_path))
    assert rd.tree(tmp_path / "data") == before
    report = report_of(tmp_path)
    assert report["decision"]["result"] == rd.THIN  # one used order a day
    assert report["coin_days_done"] == 16 and set(report["coins"]) == {BTC, ETH}
    assert "Result: Thin" in text and "NOT_JUDGED" in text and "mids_sha256" not in text
    b = report["coins"][BTC]["2026"]["detectors"]["B"]
    assert b["label"] == rd.NOT_JUDGED and rd.FEW_EVENTS in b["words"]
    copies = report["read"]["copies_sha256"]
    assert len(copies) == 33 and not any("mids" in name for name in copies)
    for name, sha in copies.items():
        path = tmp_path / "out" / rd.read_name(rd.FIRST) / name
        assert hashlib.sha256(path.read_bytes()).hexdigest() == sha
    assert str(tmp_path) not in text and report["run_approval"] == YES


# Four days a coin-year: 250 orders and 25 events a day are just enough.
@pytest.mark.parametrize(
    ("years", "wanted", "short"),
    [
        ({}, rd.OPEN, []),
        ({"btc2026": (25, 250, True)}, rd.OPEN, []),
        ({"btc2026": (25, 249, True)}, rd.THIN, [rd.FEW_ORDERS]),
        ({"btc2025": (24, 250, True)}, rd.THIN, [rd.FEW_EVENTS]),
        ({"eth2025": (0, 5000, True)}, rd.THIN, [rd.FEW_EVENTS]),
        ({"eth2025": (24, 5000, False)}, rd.THIN, [rd.FEW_EVENTS]),
        ({"eth2026": (25, 250, False)}, rd.CLOSED, []),
        (
            {"btc2025": (0, 0, True), "eth2026": (25, 250, False)},
            rd.CLOSED,
            [rd.FEW_ORDERS, rd.FEW_EVENTS],
        ),
    ],
)
def test_the_rule(
    tmp_path: Path, form: Any, years: Any, wanted: str, short: list[str]
) -> None:
    made(tmp_path, form, **years)
    rd.read_once(a_read(tmp_path))
    decision = report_of(tmp_path)["decision"]
    assert decision["result"] == wanted
    assert [w for row in decision["coin_years"] for w in row["short_of"]] == short
    for row in decision["coin_years"]:
        assert (row["label"] == rd.NOT_JUDGED) is bool(row["short_of"])


def test_other_detectors_decide_nothing(tmp_path: Path, form: Any) -> None:
    folder = made(tmp_path, form)
    item = (BTC, date(2026, 1, 1))
    path = rd.Output(folder).path(item, "counts")
    counts = json.loads(path.read_text("utf-8"))
    for detector in "AC":
        counts["events"][detector]["main"] = {"ask": 5000, "bid": 0}
    rewrite(folder, item, counts)
    rd.read_once(a_read(tmp_path))
    report = report_of(tmp_path)
    assert report["coins"][BTC]["2026"]["detectors"]["A"]["label"] == "FRAGILE"
    assert report["decision"]["result"] == rd.OPEN


def rewrite(folder: Path, item: Any, counts: Any) -> None:
    data = rd.as_bytes(counts)
    paths = rd.Output(folder)
    timing = json.loads(paths.path(item, "timing").read_text("utf-8"))
    timing["counts_sha256"] = hashlib.sha256(data).hexdigest()
    paths.path(item, "counts").write_bytes(data)
    paths.path(item, "timing").write_bytes(rd.as_bytes(timing))


def test_a_flag_is_shown_beside_an_open_result(tmp_path: Path, form: Any) -> None:
    folder, item = made(tmp_path, form), (ETH, date(2025, 4, 1))
    counts = json.loads(rd.Output(folder).path(item, "counts").read_text("utf-8"))
    counts["trade_check"]["far_100ms"] = counts["trade_check"]["rows"]
    rewrite(folder, item, counts)
    text = rd.read_once(a_read(tmp_path))
    assert report_of(tmp_path)["decision"]["open_flags"] == 1
    assert "Result: Open" in text and "there is no positive decision" in text


def test_an_unfinished_run_does_not_use_up_the_read(tmp_path: Path, form: Any) -> None:
    folder = made(tmp_path, form)
    gone = rd.Output(folder).path((ETH, date(2025, 1, 1)), "timing")
    kept = gone.read_bytes()
    gone.unlink()
    soon = a_read(tmp_path, now=lambda: datetime(2027, 3, 1, 23, 59, tzinfo=UTC))
    with pytest.raises(ReadOnlyError, match="NOT_COMPLETE: 15 of 16"):
        rd.read_once(soon)
    with pytest.raises(ReadOnlyError, match="NO_RUN"):
        rd.read_once(a_read(tmp_path, run_commit="2" * 40))
    assert not (tmp_path / "home").exists() and not (tmp_path / "out").exists()
    gone.write_bytes(kept)
    rd.read_once(soon)


@pytest.mark.parametrize("fault", ["not there", "finished late", "not offered"])
def test_insufficient_evidence_opens_no_count(
    tmp_path: Path, form: Any, fault: str
) -> None:
    folder = made(tmp_path, form)
    shutil.rmtree(folder / "counts")  # so that opening one would fail
    path = rd.Output(folder).path((BTC, date(2025, 7, 1)), "timing")
    timing = json.loads(path.read_text("utf-8"))
    if fault == "not there":
        path.unlink()
    elif fault == "finished late":
        path.write_bytes(
            rd.as_bytes(timing | {"finished_utc": "2027-03-02T00:00:00+00:00"})
        )
    else:
        path.write_bytes(
            rd.as_bytes({"missing": 404, "finished_utc": timing["finished_utc"]})
        )
    text = rd.read_once(a_read(tmp_path))
    assert "Result: Insufficient evidence" in text and "No count was opened" in text
    assert ("BTCUSDT-2025-07-01" in text) is (fault == "not offered")
    with pytest.raises(ReadOnlyError, match="READ_BEFORE"):
        rd.read_once(a_read(tmp_path))


@pytest.mark.parametrize("fault", ["out is a file", "own folder is a file"])
def test_a_bad_output_folder_does_not_use_up_the_read(
    tmp_path: Path, form: Any, fault: str
) -> None:
    made(tmp_path, form)
    bad = tmp_path / "bad"
    if fault == "own folder is a file":
        bad.mkdir()
        bad = bad / rd.read_name(rd.FIRST)
    bad.write_text("in the way")
    with pytest.raises(ReadOnlyError, match="OUT_NOT_WRITABLE.*not used up"):
        rd.read_once(a_read(tmp_path, out=tmp_path / "bad"))
    assert not (tmp_path / "home").exists()
    rd.read_once(a_read(tmp_path))
    assert not list((tmp_path / "out").rglob("*.tmp"))


def test_a_read_that_broke_off_is_not_repeated(tmp_path: Path, form: Any) -> None:
    folder = made(tmp_path, form)
    path = rd.Output(folder).path((BTC, date(2025, 7, 1)), "counts")
    path.write_bytes(path.read_bytes() + b" ")
    with pytest.raises(ReadOnlyError, match="RESULT_CHANGED: BTCUSDT-2025-07-01"):
        rd.read_once(a_read(tmp_path))
    assert not (tmp_path / "out" / f"{rd.read_name(rd.FIRST)}.json").exists()
    made(tmp_path, form)
    for change in ({}, {"out": tmp_path / "elsewhere"}, {"commit": "3" * 40}):
        with pytest.raises(ReadOnlyError, match="READ_BEFORE"):
            rd.read_once(a_read(tmp_path, **change))


def test_the_second_read_only_after_thin_and_with_the_first_reports_hash(
    tmp_path: Path, form: Any
) -> None:
    thin = {"btc2026": (10, 5000, True)}
    made(tmp_path, form, **thin)
    with pytest.raises(ReadOnlyError, match="NO_SECOND_READ"):
        rd.read_once(a_read(tmp_path, rd.SECOND, first_sha256="0" * 64))
    rd.read_once(a_read(tmp_path))
    file = tmp_path / "out" / f"{rd.read_name(rd.FIRST)}.json"
    sha = hashlib.sha256(file.read_bytes()).hexdigest()
    second = a_read(tmp_path, rd.SECOND, first_sha256=sha)
    with pytest.raises(ReadOnlyError, match="WRONG_FIRST_REPORT"):
        rd.read_once(replace(second, first_sha256="0" * 64))
    with pytest.raises(ReadOnlyError, match="NOT_COMPLETE: 16 of 48"):
        rd.read_once(second)
    with pytest.raises(ReadOnlyError, match="OTHER_CODE"):
        rd.read_once(replace(second, run_commit="2" * 40))
    made(tmp_path, form, rd.SECOND, **thin)
    # 12 days a coin-year now, finished after the first 16's last date: it may.
    for item in rd.items_of(rd.SECOND)[16:]:
        path = rd.Output(output(tmp_path)).path(item, "timing")
        timing = json.loads(path.read_text("utf-8"))
        timing["finished_utc"] = "2027-03-10T00:00:00+00:00"
        path.write_bytes(rd.as_bytes(timing))
    rd.read_once(second)
    found = report_of(tmp_path, rd.SECOND)
    assert found["decision"]["result"] == rd.OPEN and found["coin_days_done"] == 48
    assert found["read"]["first_report_sha256"] == sha
    with pytest.raises(ReadOnlyError, match="READ_BEFORE: the second"):
        rd.read_once(second)


def test_no_second_read_after_closed_and_none_on_changed_days(
    tmp_path: Path, form: Any
) -> None:
    def first_then_second(name: str, before: Any, after: Any) -> None:
        root = tmp_path / name
        made(root, form, **before)
        rd.read_once(a_read(root))
        made(root, form, rd.SECOND, **after)
        file = root / "out" / f"{rd.read_name(rd.FIRST)}.json"
        sha = hashlib.sha256(file.read_bytes()).hexdigest()
        rd.read_once(a_read(root, rd.SECOND, first_sha256=sha))

    closed = {"eth2026": (50, 5000, False)}
    with pytest.raises(ReadOnlyError, match="NO_SECOND_READ"):
        first_then_second("closed", closed, closed)
    with pytest.raises(ReadOnlyError, match="RESULT_CHANGED since the first read"):
        first_then_second("changed", {"eth2026": (1, 5000, True)}, {})


# ---- the read's command -----------------------------------------------------------------


def read_command(tmp_path: Path, **change: Any) -> SimpleNamespace:
    given: dict[str, Any] = {
        "checkout": tmp_path / "checkout",
        "commit": t.COMMIT,
        "run_commit": None,
        "read_approval": YES,
        "second": None,
        "data": tmp_path / "data",
        "env_file": tmp_path / ".env",
        "out": tmp_path / "out",
        "self_check": False,
    }
    return SimpleNamespace(**(given | change))


def test_the_read_command(
    tmp_path: Path, form: Any, monkeypatch: Any, capsys: Any
) -> None:
    monkeypatch.setattr(rd, "check_code", lambda checkout, commit: commit)
    monkeypatch.setattr(rd, "check_texts", lambda repo: None)
    monkeypatch.setattr(rd, "register", lambda: tmp_path / "home")
    made(tmp_path, form)
    before = rd.tree(tmp_path)
    assert (
        rd.run_command(read_command(tmp_path, self_check=True, read_approval=None)) == 0
    )
    out, _ = capsys.readouterr()
    assert out.count("SYNTHETIC, ") == 9 and "Nothing real was opened" in out
    for change, words in (
        ({"read_approval": None}, "NOT_APPROVED"),
        ({"out": tmp_path / "data" / "x"}, "WRONG_OUT"),
        ({"out": tmp_path / "checkout" / "x"}, "WRONG_OUT"),
        ({"run_commit": "abc"}, "--run-commit"),
    ):
        assert rd.run_command(read_command(tmp_path, **change)) == 2
        assert words in capsys.readouterr().err
    assert rd.tree(tmp_path) == before
    assert rd.run_command(read_command(tmp_path)) == 0
    out, err = capsys.readouterr()
    assert out.startswith("# l2-free-pilot-v1: the first read") and err == ""
    assert str(tmp_path) not in out
    assert rd.run_command(read_command(tmp_path)) == 2


def test_a_failed_self_check_leaves_the_read_unused(
    tmp_path: Path, form: Any, monkeypatch: Any
) -> None:
    monkeypatch.setattr(rd, "check_code", lambda checkout, commit: commit)
    monkeypatch.setattr(rd, "check_texts", lambda repo: None)
    monkeypatch.setattr(rd, "register", lambda: tmp_path / "home")
    monkeypatch.setattr(rd, "MIN_EVENTS", 0)  # a rule that was changed by mistake
    made(tmp_path, form)
    assert rd.run_command(read_command(tmp_path)) == 2
    assert not (tmp_path / "home").exists()


def test_the_mark_is_in_the_home_folder(monkeypatch: Any, tmp_path: Path) -> None:
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    assert rd.register() == tmp_path / ".l2-free-pilot-v1-reads"
