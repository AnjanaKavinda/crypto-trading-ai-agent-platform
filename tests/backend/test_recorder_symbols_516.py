"""Focused tests for configurable recorder symbols (item (d), #516).

Every tick size, close, message and file here is SYNTHETIC: invented values,
not Binance's tick sizes or prices.
"""

from __future__ import annotations

import gzip
import json
import shutil
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

import pytest
from test_recorder_summaries_699 import COMMIT, DAY, write_day
from trading_platform_api import recorder_api
from trading_platform_api.recorder import measure as measure_module
from trading_platform_api.recorder import pull as pull_module
from trading_platform_api.recorder import summaries as sm
from trading_platform_api.recorder import symbols as sy
from trading_platform_api.recorder.runner import Recorder, connections
from trading_platform_api.recorder.storage import RecorderStore
from trading_platform_api.recorder.ticks import KlineSource, build_document
from trading_platform_api.research.futures_data import format_dataset

D = Decimal
DAY_MS = 86_400_000


def exchange_info(ticks: dict[str, str]) -> str:
    """A SYNTHETIC exchangeInfo response."""
    return json.dumps(
        {
            "symbols": [
                {
                    "symbol": s,
                    "filters": [{"filterType": "PRICE_FILTER", "tickSize": t}],
                }
                for s, t in ticks.items()
            ]
        }
    )


def write_klines(root: Path, symbol: str, closes: dict[str, str]) -> None:
    """SYNTHETIC 1d perpetual klines in the E11a format."""
    rows = []
    first, last = (
        int(datetime.fromisoformat(d).replace(tzinfo=UTC).timestamp() * 1000)
        for d in (min(closes), max(closes))
    )
    for at in range(first, last + DAY_MS, DAY_MS):  # contiguous days, close 3000
        day = datetime.fromtimestamp(at / 1000, UTC).date().isoformat()
        close = closes.get(day, "3000")
        rows.append([str(at), close, close, close, close, "1", str(at + DAY_MS - 1)])
    folder = root / "um-futures"
    folder.mkdir(parents=True, exist_ok=True)
    document = format_dataset(
        rows,
        symbol=symbol,
        dataset="klines",
        fetched_at=datetime(2026, 12, 14, tzinfo=UTC),
        interval="1d",
    )
    (folder / f"{symbol}_klines_1d.csv").write_text(document, "utf-8", newline="\n")


def ticks_file(path: Path, symbols: dict[str, tuple[str, str, str]]) -> Path:
    """A SYNTHETIC ticks file: symbol -> (tick, footprint, reference close)."""
    entries: dict[str, dict] = {
        "BTCUSDT": {"tick_size": "0.1", "footprint_row": "1", "book_row": "5"},
        "ETHUSDT": {"tick_size": "0.01", "footprint_row": "0.1", "book_row": "0.5"},
    }
    for symbol, (tick, footprint, close) in symbols.items():
        entries[symbol] = {
            "tick_size": tick,
            "footprint_row": footprint,
            "book_row": str(D(footprint) * 5),
            "reference": {
                "close": close,
                "date": "2022-06-18",
                "klines_sha256": "a" * 64,
            },
        }
    path.write_text(json.dumps({"symbols": entries}))
    return path


@pytest.fixture
def ticks(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    path = ticks_file(tmp_path / "ticks.json", {"SOLUSDT": ("0.01", "0.52", "2600")})
    monkeypatch.setattr(sy, "TICKS_PATH", path)
    return path


def test_footprint_row_is_the_largest_tick_multiple_within_0_02_percent() -> None:
    assert sy.footprint_row(D("0.01"), D("2600")) == D("0.52")
    assert sy.footprint_row(D("0.1"), D("15700")) == D("3.1")
    with pytest.raises(sy.SymbolError, match="NO_ROW_WITHIN_0.02%"):
        sy.footprint_row(D("0.001"), D("1.5"))  # tick wider than 0.02 % of 1.5


def test_ticks_file_is_validated_and_btc_eth_rows_are_fixed(tmp_path: Path) -> None:
    good = json.loads(
        ticks_file(
            tmp_path / "a.json", {"SOLUSDT": ("0.01", "0.52", "2600")}
        ).read_text()
    )
    rows = sy.parse_ticks(good)
    assert rows["BTCUSDT"] == sy.Rows(D("1"), D("5")) and rows["SOLUSDT"] == sy.Rows(
        D("0.52"), D("2.60")
    )
    for symbol, field, value in (
        ("BTCUSDT", "footprint_row", "2"),
        ("SOLUSDT", "footprint_row", "0.51"),  # not the largest multiple
        ("SOLUSDT", "book_row", "2.5"),  # not 5 x footprint
    ):
        bad = json.loads(json.dumps(good))
        bad["symbols"][symbol][field] = value
        with pytest.raises(sy.SymbolError):
            sy.parse_ticks(bad)


def test_setting_defaults_to_today_and_refuses_unknown_symbols(ticks: Path) -> None:
    assert sy.configured({}, path=ticks) == {"spot": sy.DEFAULT, "usdm": sy.DEFAULT}
    chosen = sy.configured({sy.SYMBOLS_ENV: "btcusdt,ETHUSDT,SOLUSDT"}, path=ticks)
    assert chosen == {"spot": sy.DEFAULT, "usdm": ("BTCUSDT", "ETHUSDT", "SOLUSDT")}
    for raw in ("DOGEUSDT", "SOL/USDT", "BTC"):
        with pytest.raises(sy.SymbolError):
            sy.configured({sy.SYMBOLS_ENV: raw}, path=ticks)
    assert sy.allowed(ticks) == ("BTCUSDT", "ETHUSDT", "SOLUSDT")
    urls = [c.url for c in connections(chosen["usdm"], chosen["spot"])]
    assert "solusdt@aggTrade" not in urls[0] and "solusdt@forceOrder" in urls[1]
    recorder = Recorder(
        RecorderStore(ticks.parent / "rec"),
        None,
        symbols=chosen["usdm"],
        spot_symbols=chosen["spot"],
    )  # type: ignore[arg-type]
    assert ("usdm", "SOLUSDT") in recorder.books and (
        "spot",
        "SOLUSDT",
    ) not in recorder.books


def test_ticks_command_computes_rows_from_validated_klines(tmp_path: Path) -> None:
    root = tmp_path / "futures"
    # the lowest close outside 2021-2023 (2020-12-31, 2024-01-01) is ignored
    write_klines(
        root,
        "SOLUSDT",
        {
            "2020-12-31": "100",
            "2021-01-01": "3000",
            "2022-06-18": "2600.37",
            "2023-12-31": "2800",
            "2024-01-01": "100",
        },
    )
    now = datetime(2026, 12, 14, 13, tzinfo=UTC)
    info = exchange_info({"BTCUSDT": "0.10", "ETHUSDT": "0.01", "SOLUSDT": "0.010"})
    document = build_document(info, now, {"SOLUSDT": KlineSource(root)}, now)
    sol = document["symbols"]["SOLUSDT"]
    assert (
        sol["tick_size"] == "0.01"
        and sol["footprint_row"] == "0.52"
        and sol["book_row"] == "2.6"
    )
    reference = sol["reference"]
    assert reference["close"] == "2600.37" and reference["date"] == "2022-06-18"
    assert (
        reference["window"]["first"] == "2021-01-01"
        and len(reference["klines_sha256"]) == 64
    )
    assert document["symbols"]["BTCUSDT"]["footprint_row"] == "1"  # fixed
    assert (
        document["computed_on"] == "2026-12-14"
        and len(document["exchange_info"]["sha256"]) == 64
    )
    since = build_document(
        info, now, {"SOLUSDT": KlineSource(root, since_listing=True)}, now
    )
    assert since["symbols"]["SOLUSDT"]["reference"]["close"] == "100"  # every row
    assert since["symbols"]["SOLUSDT"]["footprint_row"] == "0.02"
    with pytest.raises(sy.SymbolError, match="not in exchangeInfo"):
        build_document(
            exchange_info({"BTCUSDT": "0.1", "ETHUSDT": "0.01"}),
            now,
            {"SOLUSDT": KlineSource(root)},
            now,
        )
    tiny = exchange_info({"BTCUSDT": "0.1", "ETHUSDT": "0.01", "SOLUSDT": "1"})
    with pytest.raises(sy.SymbolError, match="NO_ROW_WITHIN"):
        build_document(tiny, now, {"SOLUSDT": KlineSource(root)}, now)


def test_summaries_cover_the_configured_symbols(tmp_path: Path, ticks: Path) -> None:
    write_day(tmp_path)
    chosen = {"spot": sy.DEFAULT, "usdm": ("BTCUSDT", "ETHUSDT", "SOLUSDT")}
    manifest = sm.build_day(tmp_path, DAY, COMMIT, chosen)
    names = {f["file"] for f in manifest["files"]}
    assert len(names) == 13 and "usdm-SOLUSDT-footprint.jsonl.gz" in names
    assert (
        "usdm-SOLUSDT-liquidations.jsonl.gz" in names
        and "spot-SOLUSDT-book.jsonl.gz" not in names
    )
    assert manifest["symbols"] == {
        "spot": ["BTCUSDT", "ETHUSDT"],
        "usdm": ["BTCUSDT", "ETHUSDT", "SOLUSDT"],
    }
    assert manifest["parameters"]["footprint_row"]["SOLUSDT"] == "0.52"
    assert sm.verify_day(tmp_path, DAY) is None
    folder = tmp_path / "summaries" / DAY
    (folder / "usdm-SOLUSDT-book.jsonl.gz").unlink()
    assert (
        sm.read_verified_manifest(folder, DAY)[1]
        == "SUMMARY_FILE_MISSING usdm-SOLUSDT-book.jsonl.gz"
    )


def test_api_and_pull_accept_only_the_allow_list(tmp_path: Path, ticks: Path) -> None:
    recorder_api._check("usdm", "SOLUSDT")
    with pytest.raises(recorder_api.StrategySignalApiError) as unknown:
        recorder_api._check("usdm", "DOGEUSDT")
    assert unknown.value.code == "RECORDER_SYMBOL_UNKNOWN"
    server = tmp_path / "server" / DAY
    server.mkdir(parents=True)
    (server / "manifest.json").write_text(
        json.dumps({"files": [{"file": "usdm-DOGEUSDT-book.jsonl.gz"}]})
    )

    class Folder:
        def list_days(self) -> list[str]:
            return [DAY]

        def fetch(self, day: str, name: str, target: Path) -> None:
            shutil.copyfile(server / name, target)

    result = pull_module.pull(Folder(), tmp_path / "pc")[0]
    assert result["status"] == "REJECTED" and "usdm-DOGEUSDT" in result["detail"]


def test_measure_reports_per_symbol_cost(tmp_path: Path) -> None:
    write_day(tmp_path)
    sm.build_day(tmp_path, DAY, COMMIT, {"spot": sy.DEFAULT, "usdm": sy.DEFAULT})
    stats = tmp_path / "stats.csv"
    stats.write_text(
        "2026-12-01T00:00Z,3.5%,120.5MiB / 1.9GiB\n2026-12-01T00:10Z,4.5%,130MiB / 1.9GiB\nbad line\n"
    )
    report = measure_module.measure(
        tmp_path, DAY, stats_log=stats, archive_free_gb=D("100")
    )
    btc = report["per_symbol"]["usdm:BTCUSDT"]
    assert btc["messages"] > 0 and btc["summary_bytes"] > 0
    raw = sum(
        v.get("raw_bytes", 0)
        for k, v in report["per_symbol"].items()
        if k.startswith("usdm:")
    )
    assert abs(raw - report["raw_bytes_day"]) <= len(
        report["per_symbol"]
    )  # rounding only
    assert report["server"]["raw_bytes_at_retention"] == 14 * report["raw_bytes_day"]
    assert report["process"] == {
        "samples": 2,
        "cpu_percent_mean": "4.00",
        "cpu_percent_max": "4.5",
        "memory_max_mib": "130.0",
    }
    assert (
        report["archive"]["days_until_floor"] == (80 * 10**9) // report["raw_bytes_day"]
    )
    with gzip.open(next((tmp_path / "data" / "usdm").rglob("*.gz")), "rt") as handle:
        assert handle.readline()  # the raw files are only read
