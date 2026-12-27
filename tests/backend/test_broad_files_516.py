"""`broad-signal-study-v1`, step 0: the read-only file check. All data synthetic."""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime
from pathlib import Path

import pytest
from trading_platform_api.research import broad_files as bf
from trading_platform_api.research.__main__ import _parser
from trading_platform_api.research.futures_data import format_dataset, interval_ms
from trading_platform_api.research.read_only_report import ReadOnlyError

COMMIT = "c" * 40
PRICE = "31337.5"  # must never reach a report
FROM, TO = bf.ms("2024-12-30"), bf.ms("2025-01-03")


@pytest.fixture(autouse=True)
def short_windows(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(bf, "WARM_UP_FROM", FROM)
    monkeypatch.setattr(bf, "UNSEEN_END", TO)
    monkeypatch.setattr(bf, "LATEST_START", FROM + bf.HOUR_MS * 12)


def candle(at: int, step: int, taker: bool = True) -> list[str]:
    row = [str(at), PRICE, PRICE, PRICE, PRICE, "10", str(at + step - 1)]
    return row + ["4", "5"] if taker else row


def save(folder: Path, coin: str, dataset: str, interval: str, rows: list) -> Path:
    path = folder / f"{coin}_{dataset}_{interval}.csv"
    text = format_dataset(
        rows,
        symbol=coin,
        dataset=dataset,
        fetched_at=datetime(2026, 12, 1, tzinfo=UTC),
        interval=interval,
    )
    path.write_bytes(text.encode())
    return path


def candles(interval: str, *, without: tuple[int, ...] = (), taker: bool = True):
    step = interval_ms(interval)
    times = [at for at in range(FROM, TO, step) if at not in without]
    return [candle(at, step, taker) for at in times]


@pytest.fixture
def data(tmp_path: Path) -> Path:
    folder = tmp_path / "um-futures"
    folder.mkdir()
    for coin in (*bf.DESIGN_COINS, *bf.CHECK_COINS):
        for interval in bf.CANDLES:
            save(folder, coin, "klines", interval, candles(interval))
        rows = [[str(at), "0.0001"] for at in range(FROM, TO, 8 * bf.HOUR_MS)]
        save(folder, coin, "funding", "8h", rows)
    return tmp_path


def test_the_coins_are_seven_design_and_six_check_coins() -> None:
    assert bf.DESIGN_COINS == (
        "BTCUSDT",
        "ETHUSDT",
        "BNBUSDT",
        "SOLUSDT",
        "XRPUSDT",
        "DOGEUSDT",
        "ADAUSDT",
    )
    assert set(bf.CHECK_COINS) == {
        f"{name}USDT" for name in ("AVAX", "LINK", "LTC", "DOT", "TRX", "BCH")
    }


def test_the_approved_texts_are_the_pinned_ones() -> None:
    folder = Path(__file__).parents[2] / "docs/research/data"
    for name, (_, sha) in bf.TEXTS.items():
        assert hashlib.sha256((folder / name).read_bytes()).hexdigest() == sha


def test_whole_files_are_reported_with_dates_counts_and_no_price(data: Path) -> None:
    before = {p: p.read_bytes() for p in data.rglob("*.csv")}
    report = bf.check(data, COMMIT)
    assert report["missing_or_faulty"] == [] and report["part_1_files_ready"]
    file = report["coins"]["ETHUSDT"]["files"]["candles_15m"]
    assert (file["rows"], file["rows_before_2025"]) == (384, 192)
    assert (file["first"], file["last"]) == ("2024-12-30 00:00", "2025-01-02 23:45")
    assert file["taker_buy"] is True and file["notes"] == []
    raw = (data / "um-futures/ETHUSDT_klines_15m.csv").read_bytes()
    assert file["sha256"] == hashlib.sha256(raw).hexdigest()
    text = json.dumps(report) + bf.to_markdown(report, "d")
    assert PRICE not in text and "0.0001" not in text and str(data) not in text
    assert {p: p.read_bytes() for p in data.rglob("*.csv")} == before


def test_the_screen_hash_covers_only_the_rows_before_2025(data: Path) -> None:
    path = data / "um-futures/BTCUSDT_klines_1h.csv"
    held = bf.read_file(path, "BTCUSDT", "klines", "1h").facts
    # A reader that takes exactly these bytes sees no row from 2025 on.
    with path.open("rb") as handle:
        handle.readline()
        part = handle.read(held["bytes_before_2025"])
    assert hashlib.sha256(part).hexdigest() == held["sha256_rows_before_2025"]
    times = [int(line.split(b",")[0]) for line in part.splitlines()[1:]]
    assert max(times) == bf.SCREEN_END - bf.HOUR_MS and len(times) == 48

    # A refresh that only adds later rows changes the first hash, not the second.
    rows = candles("1h")[:-5]
    save(path.parent, "BTCUSDT", "klines", "1h", rows)
    later = bf.read_file(path, "BTCUSDT", "klines", "1h").facts
    assert later["sha256"] != held["sha256"]
    assert later["sha256_rows_before_2025"] == held["sha256_rows_before_2025"]
    # A changed row before 2025 changes it.
    rows[3][5] = "11"
    save(path.parent, "BTCUSDT", "klines", "1h", rows)
    changed = bf.read_file(path, "BTCUSDT", "klines", "1h").facts
    assert changed["sha256_rows_before_2025"] != held["sha256_rows_before_2025"]


def test_missing_and_double_files_are_named(data: Path) -> None:
    folder = data / "um-futures"
    (folder / "SOLUSDT_klines_15m.csv").unlink()
    (folder / "LTCUSDT_funding_8h.csv").unlink()
    (folder / "TRXUSDT_funding_4h.csv").write_text("x")
    report = bf.check(data, COMMIT)
    assert report["missing_or_faulty"] == [
        "design coin, SOLUSDT_klines_15m.csv: MISSING",
        "check coin, LTCUSDT_funding_<N>h.csv: MISSING",
        "check coin, TRXUSDT_funding_<N>h.csv: SEVERAL: 2 funding files",
    ]
    assert not report["part_1_files_ready"]
    assert "SOLUSDT_klines_15m.csv: MISSING" in bf.to_markdown(report, "d")


def test_gaps_are_counted_on_each_side_of_2025(data: Path) -> None:
    step = interval_ms("15m")
    settlement = FROM + 8 * bf.HOUR_MS
    gone = (settlement, settlement + step, TO - 3 * step)
    save(data / "um-futures", "LTCUSDT", "klines", "15m", candles("15m", without=gone))
    files = bf.check(data, COMMIT)["coins"]["LTCUSDT"]["files"]
    assert files["candles_15m"]["gaps_before_2025"] == {
        "count": 1,
        "missing_candles": 2,
        "longest_first": ["2024-12-30 08:00: 2 missing candles"],
    }
    assert files["candles_15m"]["gaps_from_2025"]["missing_candles"] == 1
    assert files["candles_15m"]["faults"] == []  # a gap is reported, not a fault
    assert files["funding"]["notes"] == [
        "1 settlements before 2025 without a 15m candle, the first 2024-12-30 08:00"
    ]


@pytest.mark.parametrize("kind", ["15m", "1h", "funding"])
def test_nothing_or_too_little_before_2025_is_a_fault(data: Path, kind: str) -> None:
    """A file that starts in 2025 is whole and useless: "present" is not enough."""
    folder = data / "um-futures"

    def ready(coin: str, first: int, missing: int = 0) -> tuple[bool, str]:
        step = 8 * bf.HOUR_MS if kind == "funding" else interval_ms(kind)
        times = [at for at in range(FROM, TO, step) if at >= first]
        del times[1 : 1 + missing]
        if kind == "funding":
            save(folder, coin, "funding", "8h", [[str(at), "0.0001"] for at in times])
        else:
            save(folder, coin, "klines", kind, [candle(at, step) for at in times])
        report = bf.check(data, COMMIT)
        return report["part_1_files_ready"], " ".join(report["missing_or_faulty"])

    ok, why = ready("SOLUSDT", bf.SCREEN_END)
    assert not ok and "NOTHING_BEFORE_2025" in why
    ok, why = ready("SOLUSDT", FROM + 16 * bf.HOUR_MS)
    assert not ok and "TOO_FEW_BEFORE_2025" in why and "the first at" in why
    ok, why = ready("SOLUSDT", FROM, missing=2)
    assert not ok and "over 1% are missing" in why
    assert ready("SOLUSDT", FROM + 8 * bf.HOUR_MS) == (True, "")
    # A check coin is not read before 2025: no fault.
    assert ready("LTCUSDT", bf.SCREEN_END) == (True, "")


def test_a_missing_settlement_is_a_gap_and_an_extra_one_is_not(data: Path) -> None:
    hours = [0, 4, 8, 24, 32, 40, 48, 56, 64, 72, 80, 88]
    rows = [[str(FROM + h * bf.HOUR_MS), "0.0001"] for h in hours]
    save(data / "um-futures", "ADAUSDT", "funding", "8h", rows)
    funding = bf.read_coin(data / "um-futures", "ADAUSDT")["funding"]
    assert funding.facts["gaps_before_2025"]["longest_first"] == [
        "2024-12-30 08:00: 16 hours between two settlements"
    ]


@pytest.mark.parametrize(
    ("column", "value"),
    [(1, "0"), (2, "1"), (4, "NaN"), (5, "-1"), (7, "11"), (0, "x"), (6, "9" * 14)],
)
def test_an_unusable_row_is_a_fault(data: Path, column: int, value: str) -> None:
    rows = candles("1h")
    rows[5][column] = value
    path = save(data / "um-futures", "XRPUSDT", "klines", "1h", rows)
    held = bf.read_file(path, "XRPUSDT", "klines", "1h")
    assert "BAD_ROWS: 1" in held.faults


def test_other_faults(data: Path) -> None:
    folder = data / "um-futures"

    def faults(coin: str = "BTCUSDT") -> str:
        path = folder / "BTCUSDT_klines_1h.csv"
        return " ".join(bf.read_file(path, coin, "klines", "1h").faults)

    assert "WRONG_HEADER" in faults("ETHUSDT")
    rows = candles("1h")
    save(folder, "BTCUSDT", "klines", "1h", [*rows[:9], rows[7], *rows[9:]])
    assert "OUT_OF_ORDER: 1 rows" in faults()
    save(folder, "BTCUSDT", "klines", "1h", rows[:40])
    assert "TOO_SHORT: ends 2024-12-31 15:00, before 2025" in faults()
    path = save(folder, "BTCUSDT", "klines", "1h", rows)
    path.write_bytes(path.read_bytes().replace(b",10,", b",12,", 1))
    assert "CHANGED" in faults()


def test_what_is_only_noted(data: Path) -> None:
    rows = candles("1h", taker=False)[2:-1]
    rows[3][5] = "0"
    rows[4][6] = str(int(rows[4][6]) - 60_000)
    path = save(data / "um-futures", "BNBUSDT", "klines", "1h", rows)
    held = bf.read_file(path, "BNBUSDT", "klines", "1h")
    assert held.faults == [] and held.facts["taker_buy"] is False
    assert held.notes == [
        "ends 2025-01-02 22:00, before the end of the unseen window",
        "starts 2024-12-30 02:00, after 2020-06-01",
        "1 candles without volume",
        "1 candles closed early by the exchange",
        "no taker-buy column",
    ]


def test_the_command(
    data: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(bf, "low_priority", lambda: "unchanged")
    monkeypatch.setattr(
        "trading_platform_api.research.provenance.code_commit", lambda _: COMMIT
    )
    out = data / "out"
    args = _parser().parse_args(["broad-files", "--data", str(data), "--out", str(out)])
    assert bf.run_command(args) == 0
    digest = hashlib.sha256((out / "broad-signal-files.json").read_bytes()).hexdigest()
    assert digest in (out / "broad-signal-files.md").read_text()
    (data / "um-futures/DOTUSDT_klines_1h.csv").unlink()
    assert bf.run_command(args) == 1
    capsys.readouterr()
    args.data = data / "nowhere"
    assert bf.run_command(args) == 2
    said = capsys.readouterr()
    assert "NO_FOLDER" in said.err and str(data) not in said.err + said.out
    with pytest.raises(ReadOnlyError):
        bf.check(args.data, COMMIT)
