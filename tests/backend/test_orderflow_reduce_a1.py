"""Focused tests for the Track A reducer (futures-orderflow-a-v1, part 1).

Every trade, price, file and checksum here is SYNTHETIC: invented values,
not Binance data.
"""

from __future__ import annotations

import gzip
import hashlib
import json
import zipfile
from collections import namedtuple
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

import pytest
from trading_platform_api.recorder.storage import RecorderStore
from trading_platform_api.research import orderflow_reduce as of

D = Decimal
DAY = "2022-06-02"
S = int(datetime(2022, 6, 2, tzinfo=UTC).timestamp() * 1000)
usage = namedtuple("usage", "total used free")


def t(
    agg: int, price: str, qty: str, ms: int, maker: bool = False, n: int = 1
) -> of.Trade:
    return of.Trade(agg, D(price), D(qty), agg * 10, agg * 10 + n - 1, S + ms, maker)


def csv_line(trade: of.Trade) -> str:
    return (
        f"{trade.agg_id},{trade.price},{trade.quantity},{trade.first_id},"
        f"{trade.last_id},{trade.time_ms},{str(trade.buyer_maker).lower()}"
    )


def lines(reducer: of.DayReducer) -> list[dict]:
    return list(reducer.lines())


def test_decimal_rows_follow_the_per_day_rule() -> None:
    assert of.decimal_row(D("2600")) == D("0.5")  # 0.02 % = 0.52
    assert of.decimal_row(D("1.5")) == D("0.0002")  # 0.0003
    assert of.decimal_row(D("0.0047")) == D("5E-7")  # 0.00000094
    assert of.decimal_row(D("37")) == D("0.005")  # 0.0074
    assert of.decimal_row(D("5000")) == D("1")  # exactly 0.02 %
    assert of.row_for("BTCUSDT", None) == D("1") and of.row_for("ETHUSDT", D("9")) == D(
        "0.1"
    )
    with pytest.raises(of.ReduceError):
        of.row_for("SOLUSDT", None)


def test_csv_header_is_skipped_only_when_present() -> None:
    body = ["1,0.3977,30163.8,10,15,1654128003092,true"]
    assert [x.agg_id for x in of.csv_trades(body)] == [1]
    header = [
        "agg_trade_id,price,quantity,first_trade_id,last_trade_id,transact_time,is_buyer_maker",
        *body,
    ]
    trades = list(of.csv_trades(header))
    assert len(trades) == 1 and trades[0].buyer_maker and trades[0].side == "sell"
    with pytest.raises(of.ReduceError, match="7 columns"):
        list(of.csv_trades(["1,2,3"]))


def test_rows_values_buckets_and_trade_counts() -> None:
    trades = [
        t(1, "100.03", "100", 1_000, n=3),  # buy, value 10003 -> bucket 1 (10-50k)
        t(
            2, "100.07", "99.93", 2_000, maker=True
        ),  # sell, value 9999.9951, below the 10k edge
        t(3, "100", "100", 3_000),  # buy, value exactly 10,000 -> upper bucket
    ]
    minute = lines(of.reduce_day(trades, "SOLUSDT", DAY, D("0.05")))[0]
    assert minute["status"] == "OK"
    rows = {r[0]: r for r in minute["rows"]}
    assert rows["100"] == ["100", "200", "0", "20003", "0", 4, 0]  # 100.03 rounds down
    assert rows["100.05"] == ["100.05", "0", "99.93", "0", "9999.9951", 0, 1]
    assert minute["buy"]["trades"] == 4 and minute["buy"]["quote"] == "20003"
    assert minute["buy"]["buckets"] == ["0", "20003", "0", "0", "0"]
    assert minute["sell"]["buckets"] == ["9999.9951", "0", "0", "0", "0"]  # below 10k
    assert of.bucket(D("9999.99")) == 0 and of.bucket(D("1000000")) == 4


def sweep_run(
    start_ms: int,
    prices: list[str],
    qty: str = "200",
    maker: bool = False,
    first: int = 1,
) -> list[of.Trade]:
    return [
        t(first + i, p, qty, start_ms + i * 100, maker) for i, p in enumerate(prices)
    ]


def test_sweeps_greedy_runs_with_five_trades_move_and_value() -> None:
    up = ["100", "100.01", "100.02", "100.04", "100.06"]  # +0.06 %, 5 trades
    # SOL threshold 50k: 5 x 200 x ~100 = ~100k
    good = of.reduce_day(sweep_run(59_700, up), "SOLUSDT", DAY, D("0.01"))
    assert good.sweeps == 1
    minutes = lines(good)
    assert (
        minutes[0]["buy"]["sweeps"] == 1 and minutes[1]["buy"]["sweeps"] == 0
    )  # first trade's minute
    cases = {
        "four trades": sweep_run(0, up[:4]),
        "move < 0.05 %": sweep_run(0, ["100", "100", "100.01", "100.02", "100.04"]),
        "better price ends run": sweep_run(
            0, ["100", "100.01", "99.99", "100.04", "100.06"]
        ),
        "over 1,000 ms": [t(i + 1, p, "200", i * 300) for i, p in enumerate(up)],
        "value below threshold": sweep_run(0, up, qty="10"),
    }
    for name, trades in cases.items():
        assert of.reduce_day(trades, "SOLUSDT", DAY, D("0.01")).sweeps == 0, name
    sells = sweep_run(0, ["100", "99.99", "99.98", "99.96", "99.94"], maker=True)
    assert (
        lines(of.reduce_day(sells, "SOLUSDT", DAY, D("0.01")))[0]["sell"]["sweeps"] == 1
    )
    assert (
        of.reduce_day(sweep_run(0, up), "BTCUSDT", DAY, D("1")).sweeps == 0
    )  # 250k for BTC


def test_an_id_jump_marks_gap_minutes() -> None:
    trades = [
        t(1, "100", "1", 1_000),
        t(2, "100", "1", 61_000),
        t(5, "100", "1", 181_000),
    ]
    minutes = lines(of.reduce_day(trades, "SOLUSDT", DAY, D("0.01")))
    assert [m["status"] for m in minutes[:4]] == ["OK", "GAP", "GAP", "GAP"]
    assert minutes[1]["reason"] == "TRADE_ID_GAP" and minutes[4]["status"] == "OK"
    assert (
        lines(of.reduce_day([], "SOLUSDT", DAY, D("0.01")))[0]["reason"]
        == "NO_TRADE_RECORDED"
    )
    with pytest.raises(of.ReduceError, match="outside the day"):
        of.reduce_day([t(1, "100", "1", 86_400_000)], "SOLUSDT", DAY, D("0.01"))


def message(trade: of.Trade, symbol: str = "SOLUSDT") -> str:
    data = {
        "e": "aggTrade",
        "E": trade.time_ms,
        "s": symbol,
        "a": trade.agg_id,
        "p": str(trade.price),
    }
    data |= {
        "q": str(trade.quantity),
        "f": trade.first_id,
        "l": trade.last_id,
        "T": trade.time_ms,
        "m": trade.buyer_maker,
    }
    return json.dumps({"stream": f"{symbol.lower()}@aggTrade", "data": data})


def test_recorder_messages_and_csv_give_identical_output(tmp_path: Path) -> None:
    trades = [
        *sweep_run(59_700, ["100", "100.01", "100.02", "100.04", "100.06"]),
        t(20, "100.5", "3", 120_000, True),
    ]
    from_csv = lines(
        of.reduce_day(
            of.csv_trades([csv_line(x) for x in trades]), "SOLUSDT", DAY, D("0.01")
        )
    )
    store = RecorderStore(tmp_path, clock=lambda: datetime(2022, 6, 3, tzinfo=UTC))
    for trade in trades:
        store.write("usdm", "usdm-market", message(trade), trade.time_ms + 5)
    store.write("usdm", "usdm-market", message(t(9, "1", "1", 200), "ETHUSDT"), S + 205)
    store.close_all()
    live = of.recorder_day(
        tmp_path, "SOLUSDT", DAY, {"date": "2022-06-01", "close": "50"}
    )
    assert (
        lines(live) == from_csv
    )  # row 0.01 from a close of 50, as passed to the CSV run
    # a recorder restart marks its whole hole GAP for the live source
    gap = {
        "recorded_at": "2022-06-02T00:03:05.000Z",
        "market": "usdm",
        "symbol": None,
        "conn": None,
        "kind": "STARTED",
        "since": "2022-06-02T00:01:30.000Z",
    }
    (tmp_path / "gaps.jsonl").write_text(json.dumps(gap) + "\n")
    restarted = lines(
        of.recorder_day(tmp_path, "SOLUSDT", DAY, {"date": "2022-06-01", "close": "50"})
    )
    assert [m["status"] for m in restarted[:4]] == ["OK", "GAP", "GAP", "GAP"]
    assert (
        of.recorder_previous_close(tmp_path, "SOLUSDT", "2022-06-03")["close"]
        == "100.5"
    )


def archive(
    tmp: Path, trades: list[of.Trade], header: bool = True, corrupt: bool = False
):
    """A SYNTHETIC archive day zip and its .CHECKSUM, served by a fake fetch."""
    body = (
        "\n".join(
            (
                [
                    of.HEADER
                    + ",price,quantity,first_trade_id,last_trade_id,transact_time,is_buyer_maker"
                ]
                if header
                else []
            )
            + [csv_line(x) for x in trades]
        )
        + "\n"
    )
    source = tmp / "server.zip"
    with zipfile.ZipFile(source, "w") as handle:
        handle.writestr(f"SOLUSDT-aggTrades-{DAY}.csv", body)
    digest = hashlib.sha256(source.read_bytes()).hexdigest()
    calls: list[str] = []

    def fetch(url: str, target: Path) -> None:
        calls.append(url)
        if url.endswith(".CHECKSUM"):
            target.write_text(
                f"{'0' * 64 if corrupt else digest}  SOLUSDT-aggTrades-{DAY}.zip\n"
            )
        else:
            target.write_bytes(source.read_bytes())

    return fetch, calls, digest


def test_archive_day_verifies_reduces_records_and_deletes_the_zip(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        of.shutil, "disk_usage", lambda _: usage(10**12, 0, 100 * 10**9)
    )
    root = tmp_path / "data"
    fetch, calls, digest = archive(
        tmp_path, sweep_run(0, ["100", "100.01", "100.02", "100.04", "100.06"])
    )
    close = {"date": "2022-06-01", "close": "50", "klines_sha256": "a" * 64}
    done = of.archive_day(root, "SOLUSDT", DAY, close, fetch=fetch)
    assert (
        done["status"] == "REDUCED"
        and done["row"] == "0.01"
        and done["source"]["zip_sha256"] == digest
    )
    assert (
        done["sweeps"] == 1 and done["first_agg_id"] == 1 and done["last_agg_id"] == 5
    )
    assert list((root / "tmp").iterdir()) == []  # only the current day is ever held
    with gzip.open(root / done["output"], "rt") as handle:
        assert len(handle.read().splitlines()) == 1440
    assert (
        of.archive_day(root, "SOLUSDT", DAY, close, fetch=fetch)["status"]
        == "ALREADY_REDUCED"
    )
    assert len(calls) == 2  # not fetched again
    report = of.storage_report(root)
    assert report["per_symbol"]["SOLUSDT"]["days"] == 1
    assert report["per_symbol"]["SOLUSDT"]["bytes_per_coin_day"] == done["output_bytes"]
    bad, _, _ = archive(tmp_path, [t(1, "100", "1", 0)], header=False, corrupt=True)
    with pytest.raises(of.ReduceError, match="does not match its .CHECKSUM"):
        of.archive_day(root, "SOLUSDT", "2022-06-03", close, fetch=bad)
    assert list((root / "tmp").iterdir()) == [] and (
        "SOLUSDT",
        "2022-06-03",
    ) not in of.reduced(root)


def test_floor_and_sealed_period_refuse_before_any_download(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = tmp_path / "data"
    root.mkdir()
    fetch, calls, _ = archive(tmp_path, [t(1, "100", "1", 0)])
    monkeypatch.setattr(of.shutil, "disk_usage", lambda _: usage(10**12, 0, 19 * 10**9))
    with pytest.raises(
        of.ReduceError, match="FREE_SPACE_FLOOR: 19000000000 bytes free"
    ):
        of.archive_day(root, "BTCUSDT", DAY, None, fetch=fetch)
    monkeypatch.setattr(
        of.shutil, "disk_usage", lambda _: usage(10**12, 0, 100 * 10**9)
    )
    with pytest.raises(of.ReduceError, match="sealed period"):
        of.archive_day(root, "BTCUSDT", "2024-01-01", None, fetch=fetch)
    record = tmp_path / "graduation.json"
    record.write_text(json.dumps({"study": of.STUDY_ID, "graduates": True}))
    with pytest.raises(of.ReduceError, match="does not match the posted sha256"):
        of.archive_day(
            root,
            "BTCUSDT",
            "2024-01-01",
            None,
            fetch=fetch,
            graduation=record,
            graduation_sha256="0" * 64,
        )
    assert calls == []
    with pytest.raises(of.ReduceError, match="not a study coin"):
        of.archive_day(root, "XAUUSDT", DAY, None, fetch=fetch)


def test_data_dir_comes_from_the_setting(tmp_path: Path) -> None:
    env = tmp_path / ".env"
    with pytest.raises(of.ReduceError, match="ORDERFLOW_A_DATA_DIR"):
        of.data_dir(env_file=env, environ={})
    env.write_text("ORDERFLOW_A_DATA_DIR=D:/orderflow-a\n")
    assert of.data_dir(env_file=env, environ={}) == Path("D:/orderflow-a")


def test_a_fresh_data_folder_is_created_before_the_floor_check(
    tmp_path: Path,
) -> None:
    # The real shutil.disk_usage (not patched): it fails on a missing folder.
    root = tmp_path / "fresh" / "orderflow-a"
    fetch, _, _ = archive(
        tmp_path, sweep_run(0, ["100", "100.01", "100.02", "100.04", "100.06"])
    )
    close = {"date": "2022-06-01", "close": "50", "klines_sha256": "a" * 64}
    done = of.archive_day(root, "SOLUSDT", DAY, close, fetch=fetch, floor=0)
    assert done["status"] == "REDUCED"
    assert (root / "tmp").is_dir() and (root / "footprints").is_dir()
    blocker = tmp_path / "a-file"
    blocker.write_text("SYNTHETIC: not a folder")
    with pytest.raises(of.ReduceError, match="DATA_FOLDER_UNAVAILABLE: .*a-file"):
        of.archive_day(blocker / "data", "SOLUSDT", DAY, close, fetch=fetch, floor=0)


def test_transient_network_errors_are_retried_then_the_day_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import httpx

    monkeypatch.setattr(
        of.shutil, "disk_usage", lambda _: usage(10**12, 0, 100 * 10**9)
    )
    root = tmp_path / "data"
    good, _, _ = archive(
        tmp_path, sweep_run(0, ["100", "100.01", "100.02", "100.04", "100.06"])
    )
    close = {"date": "2022-06-01", "close": "50", "klines_sha256": "a" * 64}
    waits: list[float] = []
    failures = [
        httpx.ConnectError("[Errno 11001] getaddrinfo failed"),  # SYNTHETIC
        httpx.ReadTimeout("timed out"),
    ]

    def flaky(url: str, target: Path) -> None:
        if not url.endswith(".CHECKSUM") and failures:
            target.write_bytes(b"partial")  # a partial download, removed
            raise failures.pop(0)
        good(url, target)

    done = of.archive_day(root, "SOLUSDT", DAY, close, fetch=flaky, sleep=waits.append)
    assert done["status"] == "REDUCED" and waits == [10.0, 60.0]
    assert list((root / "tmp").iterdir()) == []

    def down(url: str, target: Path) -> None:
        target.write_bytes(b"partial")
        request = httpx.Request("GET", url)
        raise httpx.HTTPStatusError(
            "503", request=request, response=httpx.Response(503, request=request)
        )

    waits.clear()
    with pytest.raises(of.ReduceError, match="NETWORK_UNAVAILABLE: .* 4 times"):
        of.archive_day(
            root, "SOLUSDT", "2022-06-03", close, fetch=down, sleep=waits.append
        )
    assert waits == [10.0, 60.0, 300.0]
    assert list((root / "tmp").iterdir()) == []
    assert ("SOLUSDT", "2022-06-03") not in of.reduced(root)

    def missing(url: str, target: Path) -> None:  # a 404 is not retried
        request = httpx.Request("GET", url)
        raise httpx.HTTPStatusError(
            "404", request=request, response=httpx.Response(404, request=request)
        )

    waits.clear()
    with pytest.raises(httpx.HTTPStatusError):
        of.archive_day(
            root, "SOLUSDT", "2022-06-04", close, fetch=missing, sleep=waits.append
        )
    assert waits == []


def test_the_command_prints_a_refused_line_not_a_traceback(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture
) -> None:
    import argparse

    from trading_platform_api.research.__main__ import run_orderflow_reduce_command

    def offline(*_args: object, **_kwargs: object) -> dict:
        raise of.ReduceError("NETWORK_UNAVAILABLE: SYNTHETIC")

    monkeypatch.setattr(of, "archive_day", offline)
    from trading_platform_api.research import provenance

    monkeypatch.setattr(provenance, "code_commit", lambda _git: "c" * 40)
    args = argparse.Namespace(
        data_dir=tmp_path / "data",
        symbols="BTCUSDT",
        start="2022-06-02",
        end="2022-06-03",
        klines_root=tmp_path / "klines",
        graduation_record=None,
        graduation_sha256=None,
    )
    assert run_orderflow_reduce_command(args) == 1
    err = capsys.readouterr().err
    assert "REFUSED BTCUSDT 2022-06-02: NETWORK_UNAVAILABLE" in err
    assert "Traceback" not in err


def test_consistency_gate_requires_identical_output_for_the_fixed_sample(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert of.GATE_DAYS == ("2021-01-15", "2022-06-15", "2023-12-15")  # fixed rule
    monkeypatch.setattr(
        of.shutil, "disk_usage", lambda _: usage(10**12, 0, 100 * 10**9)
    )
    root = tmp_path / "data"
    fetch, _, _ = archive(
        tmp_path, sweep_run(0, ["100", "100.01", "100.02", "100.04", "100.06"])
    )
    close = {"date": "2022-06-01", "close": "50", "klines_sha256": "a" * 64}
    done = of.archive_day(
        root, "SOLUSDT", DAY, close, fetch=fetch, code_commit="4019ed5" + "0" * 33
    )
    assert done["code_commit"] == "4019ed5" + "0" * 33  # recorded per manifest line
    footprint = (root / done["output"]).read_bytes()

    report = of.consistency_gate(root, fetch=fetch, symbols=["SOLUSDT"], days=[DAY])
    assert report["status"] == "CONSISTENT"
    assert report["checked"][0]["current_sha256"] == done["output_sha256"]
    assert (root / done["output"]).read_bytes() == footprint  # untouched
    assert not (root / "tmp" / "gate").exists()

    # A changed reducer (SYNTHETIC: a different sweep threshold) is refused.
    monkeypatch.setattr(of, "LARGE_OTHERS", D(10**12))  # the sweep no longer counts
    with pytest.raises(
        of.ReduceError,
        match="CONSISTENCY_GATE_FAILED: .*SOLUSDT 2022-06-02 OUTPUT_SHA256_MISMATCH"
        "; SOLUSDT 2022-06-03 NOT_REDUCED",
    ):
        of.consistency_gate(
            root, fetch=fetch, symbols=["SOLUSDT"], days=[DAY, "2022-06-03"]
        )
    assert (root / done["output"]).read_bytes() == footprint
