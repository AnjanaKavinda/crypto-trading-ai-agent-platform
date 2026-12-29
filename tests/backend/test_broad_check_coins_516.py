"""`all-weather-plan-v2`, step 5, layer 1: the one read on the six check coins.
ALL DATA SYNTHETIC."""

from __future__ import annotations

import csv
import gzip
import hashlib
import io
import json
from dataclasses import replace
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
import test_broad_hand_516 as second
from trading_platform_api.research import __main__ as main
from trading_platform_api.research import broad_approved as library
from trading_platform_api.research import broad_check_coins as bc
from trading_platform_api.research import broad_data as bd
from trading_platform_api.research import broad_files as bf
from trading_platform_api.research import broad_hand as bh
from trading_platform_api.research import broad_hand_study as hs
from trading_platform_api.research import broad_trades as tr
from trading_platform_api.research import provenance, trial_ledger
from trading_platform_api.research.read_only_report import ReadOnlyError

D = Decimal


@pytest.fixture(scope="module")
def m() -> bc.CheckMarket:
    return bc.synthetic_market()


@pytest.fixture(scope="module")
def ran(m: bc.CheckMarket) -> tuple[bc.CheckStudy, dict[str, Any]]:
    return bc.run(m, bc.SYNTHETIC_MINIMUMS)


def lines_of(data: bytes) -> list[dict[str, str]]:
    return list(csv.DictReader(io.StringIO(gzip.decompress(data).decode())))


# ---- the book ------------------------------------------------------------------------------


def test_the_book_is_the_chosen_one(m: bc.CheckMarket) -> None:
    members = bc.the_members(m)
    assert [one.name for one in members] == ["U1 4h", "B3 4h", "C1 4h"]
    assert {one.column for one in members} == {tr.hold(48)}
    # As the table chose it: the pinned texts, the form and the address of the result.
    assert bc.FORM == "no new trades while BTC is falling"
    assert bc.CHOICE[0] == "issuecomment-8144827853"
    assert m.limits.coins == tuple(
        f"{c}USDT" for c in ("AVAX", "LINK", "LTC", "DOT", "TRX", "BCH")
    )
    assert bf.stamp(m.limits.start)[:10] == "2020-07-01"
    assert bf.stamp(m.limits.end)[:10] == "2025-01-01"


def test_a_second_program_gives_the_same_book(
    m: bc.CheckMarket, ran: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The plain program of the hand view's own test, and BTC's 28 days by hand."""
    monkeypatch.setattr(second, "MINIMUMS", bc.SYNTHETIC_MINIMUMS)
    days = m.tape("BTCUSDT", "1d")
    close = {days.time(i) + bd.DAY_MS: days.candle(i).close for i in range(len(days))}

    def falling(now: int) -> bool:
        day = now - now % bd.DAY_MS
        before = close.get(day - 28 * bd.DAY_MS)
        return before is not None and close[day] / before - 1 < D("-0.1")

    members = [
        replace(one, said=tr.Said([e for e in one.said.enters if not falling(e[0])]))
        for one in bc.the_members(m)
    ]
    trades, why = second.Plain(m).group(members)
    study, beside = ran
    row = study.rows[0]
    assert (row.name, row.view, row.kind) == (bc.THE_BOOK, hs.HAND, "chosen")
    made = lines_of(bc.tables(study)["check-coins-trades.csv.gz"])
    mine = [t for t in made if (t["row"], t["view"]) == (bc.THE_BOOK, hs.HAND)]
    assert len(mine) == len(trades) > 100
    for one, other in zip(mine, trades, strict=True):
        name, coin, side, now = other["key"]
        assert (one["member"], one["coin"], int(one["side"])) == (name, coin, side)
        assert one["signal_time"] == bf.stamp(now)
        assert (one["exit_time"], one["exit"]) == (bf.stamp(other["out"]), other["why"])
        net = sum(other["days"].values())
        assert D(one["after_costs_1_5x"]) == pytest.approx(net, abs=D("1e-6"))
    total = sum(sum(t["days"].values()) for t in trades)
    assert row.total == pytest.approx(total, abs=D("1e-6"))
    for y in (2022, 2023):
        booked = sum(
            value
            for t in trades
            for day, value in t["days"].items()
            if bf.stamp(day * bd.DAY_MS)[:4] == str(y)
        )
        assert row.years[y] == pytest.approx(booked, abs=D("1e-6"))
    reasons: dict[str, int] = {}
    for what in why.values():
        reasons[what] = reasons.get(what, 0) + 1
    assert row.figures["skipped"] == reasons and bh.OVER_RISK in reasons
    good = sum(
        sum(sum(t["days"].values()) for t in trades if t["key"][1] == coin) > 0
        for coin in bf.CHECK_COINS
    )
    assert beside["conditions"][1]["found"] == str(good)


def test_what_stands_beside_the_book(ran: Any) -> None:
    study, _ = ran
    names = [(r.name, r.view) for r in study.rows]
    rows = [bc.THE_BOOK, *(f"{name} alone" for name in bc.MEMBERS)]
    assert names == [(name, view) for name in rows for view in (hs.HAND, hs.ALL_HOURS)]
    trades = lines_of(bc.tables(study)["check-coins-trades.csv.gz"])
    for r in study.rows:
        own = [t for t in trades if (t["row"], t["view"]) == (r.name, r.view)]
        assert len(own) == r.figures["trades"] and r.form == bc.FORM
        by = {one["by"]: one for one in r.by}
        assert set(by) >= {"buys", "sells", "BTC sideways", "BTC up", "year 2024"}
        assert {f"coin {coin}" for coin in bf.CHECK_COINS} <= set(by)
        for label, column, wanted in (
            ("buys", "side", "1"),
            ("sells", "side", "-1"),
            ("coin DOTUSDT", "coin", "DOTUSDT"),
            ("member B3 4h", "member", "B3 4h"),
        ):
            part = [D(t["after_costs_1_5x"]) for t in own if t[column] == wanted]
            if label in by:
                assert by[label]["trades"] == len(part)
                value = D(by[label]["after_costs_1_5x"])
                assert value == pytest.approx(sum(part), abs=D("0.001"))
        assert "BTCUSDT" not in {t["coin"] for t in own}
        assert "down" not in {t["btc"] for t in own}


def test_the_recount_finds_a_broken_list(m: bc.CheckMarket, ran: Any) -> None:
    made = bc.tables(ran[0])
    assert bc.recount(m, made)["trades"] == ran[0].rows[0].figures["trades"]
    for name, column, value, what in (
        ("trades", "after_costs_1_5x", "9", "a trade's result"),
        ("trades", "coin", "ETHUSDT", "another coin"),
        ("trades", "risk", "21", "over 2%"),
        ("signals", "what", bh.LEFT_OUT, "wrongly left out"),
    ):
        key = f"check-coins-{name}.csv.gz"
        lines = lines_of(made[key])
        assert lines[0][column] != value
        lines[0][column] = value
        broken = made | {key: gzip.compress(hs._csv(lines))}
        with pytest.raises(ReadOnlyError, match=f"SELF_CHECK_FAILED: .*{what}"):
            bc.recount(m, broken)


# ---- the verdict -----------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("total", "coins", "years", "score", "passed"),
    [
        ("0.0001", 4, 3, "1.0", True),
        ("0", 6, 4, "9", False),
        ("5", 3, 4, "9", False),
        ("5", 6, 2, "9", False),
        ("5", 6, 4, "0.99999", False),  # shown as 1.0000, and still under
        ("5", 6, 4, None, False),
    ],
)
def test_the_verdict(
    total: str, coins: int, years: int, score: str | None, passed: bool
) -> None:
    by_coin = {c: D("0.0001") * (k < coins) for k, c in enumerate(bf.CHECK_COINS)}
    # 2020 is shown and not judged.
    by_year = {2020: D(-9)} | {y: D(k < years) for k, y in enumerate(hs.YEARS)}
    said, conditions = bc.verdict(
        D(total), by_coin, by_year, None if score is None else D(score)
    )
    assert said == ("PASSED" if passed else "NOT_SHOWN")
    assert len(conditions) == 4 and all(one["met"] for one in conditions) is passed


# ---- the guards --------------------------------------------------------------------------------


def test_btc_only_tells_the_market_type(m: bc.CheckMarket) -> None:
    assert len(m.tape("BTCUSDT", "1d")) == 240 and "BTCUSDT" not in m.coins
    for frame in ("15m", "1h", "4h"):
        with pytest.raises(KeyError):
            m.tape("BTCUSDT", frame)


def test_no_other_coin_and_no_row_from_2025(m: bc.CheckMarket) -> None:
    btc = bd.CoinData({"1d": m.tape("BTCUSDT", "1d")}, ())
    fewer = dict(list(m.coins.items())[:5])
    for coins in (fewer, {**m.coins, "ETHUSDT": m.coins["LTCUSDT"]}):
        with pytest.raises(ReadOnlyError, match="NOT_THE_CHECK"):
            bc.check_market(coins, btc, True, {})
    with pytest.raises(ReadOnlyError, match="NOT_THE_CHECK"):
        bc.run(second.random_market(2), second.MINIMUMS)
    with pytest.raises(ReadOnlyError, match="FROM_2025"):
        bd.Tape("LTCUSDT", "15m", bc.CHECK).add(bf.SCREEN_END, (1, 1, 1, 1, 1, -1))
    with pytest.raises(ReadOnlyError, match="CHECK_COIN"):
        bd.Tape("LTCUSDT", "15m")  # the screen still refuses them


# ---- the command: once ----------------------------------------------------------------------------


class Desk:
    """The command on synthetic files that go on after 2024."""

    def __init__(self, folder: Path, capsys: pytest.CaptureFixture[str]) -> None:
        self.folder, self.capsys = folder, capsys
        (folder / "um-futures").mkdir(parents=True)
        coins: dict[str, Any] = {}
        for coin, (quarters, hours, funding) in bc.synthetic_rows(
            120, "2024-09-03"
        ).items():
            files = {}
            for kind, name, rows in (
                ("candles_15m", "klines_15m", quarters),
                ("candles_1h", "klines_1h", hours),
                ("funding", "funding_8h", [[str(at), str(r)] for at, r in funding]),
            ):
                part = b"columns\n" + "".join(",".join(r) + "\n" for r in rows).encode()
                path = folder / "um-futures" / f"{coin}_{name}.csv"
                # What follows the last row of 2024 is not even text.
                path.write_bytes(b"# made at some time\n" + part + b"\xff\xfe 2025")
                files[kind] = {
                    "name": path.name,
                    "faults": [],
                    "bytes_before_2025": len(part),
                    "sha256_rows_before_2025": hashlib.sha256(part).hexdigest(),
                }
            coins[coin] = {"files": files}
        self.files = folder / "files.json"
        self.files.write_text(json.dumps({"study": bf.STUDY, "coins": coins}))
        self.rules = folder / "rules.json"
        minimums = {"minimum_order_usdt": "5"} | dict.fromkeys(
            ("quantity_step", "minimum_quantity"), "0.0001"
        )
        self.rules.write_text(
            json.dumps(
                {
                    "read_on": "2026-12-27",
                    "coins": dict.fromkeys(bf.CHECK_COINS, minimums),
                }
            )
        )

    def go(self, stage: str, *more: str, out: str = "out") -> tuple[int, str]:
        def sha(path: Path) -> str:
            return hashlib.sha256(path.read_bytes()).hexdigest()

        given = ["--data", self.folder, "--files", self.files, "--rules", self.rules]
        given += ["--files-sha256", sha(self.files), "--rules-sha256", sha(self.rules)]
        given += ["--texts", Path(__file__).parents[2] / library.TEXTS_FOLDER]
        given += ["--out", self.folder / out, *more]
        code = main.main(["check-coins-read", "--stage", stage, *map(str, given)])
        said = self.capsys.readouterr()
        return code, said.out + said.err

    def freeze(self) -> str:
        code, said = self.go("freeze")
        assert code == 0, said
        assert not any(word in said for word in ("Verdict", "PASSED", "NOT_SHOWN"))
        sha = hashlib.sha256((self.folder / "out" / bc.FREEZE).read_bytes()).hexdigest()
        assert sha in said
        return sha


def ledger_before_the_reads(monkeypatch: pytest.MonkeyPatch) -> None:
    """The shipped ledger holds the rows of both reads (issuecomment-8172553861), and a
    recorded read refuses another. Here: as it stood before them."""
    rows, sha = trial_ledger.load()
    before = rows[: [row.study_id for row in rows].index(bc.STUDY)]
    monkeypatch.setattr(trial_ledger, "load", lambda: (before, sha))


@pytest.fixture
def desk(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> Desk:
    monkeypatch.setattr(provenance, "code_commit", lambda git: "a" * 40)
    monkeypatch.setattr(bc, "low_priority", lambda: "")
    monkeypatch.setattr(bc, "self_check", lambda: "self-check: left out in this test")
    monkeypatch.setattr(bc, "register", lambda: tmp_path / "home")
    monkeypatch.setattr(bf, "LATEST_START", bf.SCREEN_END)
    ledger_before_the_reads(monkeypatch)
    return Desk(tmp_path / "data", capsys)


def test_freeze_then_one_read_and_never_a_second(desk: Desk) -> None:
    assert "NEEDS_THE_FREEZE" in desk.go("read")[1]
    assert "NO_FREEZE" in desk.go("read", "--freeze-sha256", "0" * 64)[1]
    sha = desk.freeze()
    assert not bc._entry().exists()
    assert "WRONG_FREEZE" in desk.go("read", "--freeze-sha256", "0" * 64)[1]
    code, said = desk.go("read", "--freeze-sha256", sha)
    assert code == 0 and "Verdict: " in said, said
    out = desk.folder / "out"
    report = json.loads((out / f"{bc.REPORT}.json").read_bytes())
    text = (out / f"{bc.REPORT}.md").read_text("utf-8")
    assert f"**Verdict: {report['verdict']}**" in text and "SYNTHETIC" not in text
    assert report["frozen"]["files_sha256"].keys() == {
        path.name for path in (desk.folder / "um-futures").iterdir()
    }
    for one in (*bc.KNOWN, *bc.READINGS):
        assert one in text
    for name, digest in report["tables"].items():
        assert hashlib.sha256((out / name).read_bytes()).hexdigest() == digest
    assert len(report["tables"]) == 5 and str(desk.folder) not in json.dumps(report)
    entry = json.loads(bc._entry().read_bytes())
    digest = hashlib.sha256((out / f"{bc.REPORT}.json").read_bytes()).hexdigest()
    assert (entry["state"], entry["result_sha256"]) == ("read", digest)
    # Neither another output folder nor a new freeze record opens a second one.
    for again in (("read", "--freeze-sha256", sha), ("freeze",)):
        code, said = desk.go(*again, out="elsewhere")
        assert code == 2 and "READ_BEFORE" in said
    assert not (desk.folder / "elsewhere").exists()


def test_a_crash_uses_up_the_read(desk: Desk, monkeypatch: pytest.MonkeyPatch) -> None:
    sha = desk.freeze()

    def crash(*given: Any) -> Any:
        # The register speaks before the first data file is opened.
        assert json.loads(bc._entry().read_bytes())["state"] == "opened"
        raise MemoryError("a secret path")

    with monkeypatch.context() as patch:
        patch.setattr(bc, "load", crash)
        with pytest.raises(MemoryError):
            desk.go("read", "--freeze-sha256", sha)
    kept = bc._entry().read_text()
    assert json.loads(kept)["state"] == "broke off" and "secret" not in kept
    code, said = desk.go("read", "--freeze-sha256", sha)
    assert code == 2 and "READ_BEFORE" in said
    # Cut off from outside, or a file that cannot be understood: the same.
    for state in ('{"state": "opened"}', "{"):
        bc._entry().write_text(state)
        assert "READ_BEFORE" in desk.go("read", "--freeze-sha256", sha)[1]


def test_a_failed_self_check_opens_nothing(
    desk: Desk, monkeypatch: pytest.MonkeyPatch
) -> None:
    sha = desk.freeze()
    opened: list[Any] = []
    monkeypatch.setattr(bc, "load", lambda *given: opened.append(given))

    def failed() -> str:
        raise ReadOnlyError("SELF_CHECK_FAILED: made up")

    monkeypatch.setattr(bc, "self_check", failed)
    for stage in (("freeze",), ("read", "--freeze-sha256", sha)):
        code, said = desk.go(*stage)
        assert code == 2 and "SELF_CHECK_FAILED" in said
    assert not opened and not bc._entry().exists()


def test_what_differs_from_the_freeze_is_refused_before_the_read(
    desk: Desk, monkeypatch: pytest.MonkeyPatch
) -> None:
    sha = desk.freeze()
    with monkeypatch.context() as patch:
        patch.setattr(provenance, "code_commit", lambda git: "b" * 40)
        said = desk.go("read", "--freeze-sha256", sha)[1]
        assert "NOT_AS_FROZEN: code_commit" in said
    path = desk.folder / "um-futures/DOTUSDT_klines_15m.csv"
    raw = path.read_bytes()
    path.write_bytes(raw.replace(b"some", b"another", 1))  # may change
    desk.freeze()
    path.write_bytes(raw[:-9])
    assert "CHANGED: DOTUSDT_klines_15m.csv" in desk.go("freeze")[1]
    assert not bc._entry().exists()


def test_the_ledger_refuses_it_too(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(bc, "register", lambda: tmp_path)
    with pytest.raises(ReadOnlyError, match="in the trial ledger"):
        bc.refuse_a_second()  # the shipped ledger, without any mark
    ledger_before_the_reads(monkeypatch)
    bc.refuse_a_second()
    rows, sha = trial_ledger.load()
    row = replace(rows[-1], study_id=bc.STUDY, candidate=bc.KEY)
    monkeypatch.setattr(trial_ledger, "load", lambda: ([*rows, row], sha))
    with pytest.raises(ReadOnlyError, match="in the trial ledger"):
        bc.refuse_a_second()


def test_the_self_check_passes() -> None:
    assert "passed" in bc.self_check()
