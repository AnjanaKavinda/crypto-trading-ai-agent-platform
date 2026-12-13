"""Focused tests for the daily refresh of the desk Futures data (#675).

Every file and price here is SYNTHETIC (invented, labelled), and the fetch is
a fake: no network is used.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from trading_platform_api.research import daily_check
from trading_platform_api.research.candles import CandleDataError
from trading_platform_api.research.desk_futures import (
    desk_futures_results,
    stored_range,
)
from trading_platform_api.research.futures_data import format_dataset

START = datetime(2026, 11, 1, tzinfo=UTC)
NOW = datetime(2026, 12, 13, 5, 10, tzinfo=UTC)
STEP = {"1h": timedelta(hours=1), "4h": timedelta(hours=4), "1d": timedelta(days=1)}
FETCHED = datetime(2026, 12, 13, 5, 0, tzinfo=UTC)


def _ms(moment: datetime) -> int:
    return int(moment.timestamp() * 1000)


def documents(symbol: str, interval: str, end: datetime) -> dict[str, str]:
    """SYNTHETIC klines, premium, mark (opens START..end) and 8h funding."""
    step = STEP[interval]
    opens, at = [], START
    while at + step <= end:
        opens.append(at)
        at += step
    candles = [
        [str(_ms(o)), "100", "101", "99", "100.5", "1", str(_ms(o + step) - 1)]
        for o in opens
    ]
    last_close = opens[-1] + step
    funding, at = [], START
    while at < last_close:
        funding.append([str(_ms(at)), "0.0001"])
        at += timedelta(hours=8)

    def doc(dataset: str, rows: list[list[str]]) -> str:
        return format_dataset(
            rows, symbol=symbol, dataset=dataset, fetched_at=FETCHED, interval=interval
        )

    return {
        "klines": doc("klines", candles),
        "premium": doc("premium", candles),
        "mark": doc("mark", candles),
        "funding": doc("funding", funding),
    }


def store(folder: Path, symbol: str, end: datetime) -> None:
    """The desk files as a manual fetch left them (SYNTHETIC, ending at ``end``)."""
    folder.mkdir(parents=True, exist_ok=True)
    for interval in ("1d", "4h", "1h"):  # the 1h funding is the longest, as on the desk
        for dataset, text in documents(symbol, interval, end).items():
            stated = text.split(" interval=", 1)[1].split()[0]
            (folder / f"{symbol}_{dataset}_{stated}.csv").write_text(
                text, encoding="utf-8", newline="\n"
            )


class FakeFetch:
    def __init__(self, fail: dict[tuple[str, str], Exception] | None = None, end=NOW):
        self.calls: list[dict] = []
        self.fail = fail or {}
        self.end = end

    def __call__(self, **kwargs):
        self.calls.append(kwargs)
        key = (kwargs["symbol"], kwargs["interval"])
        if key in self.fail:
            raise self.fail[key]
        end = self.end(key) if callable(self.end) else self.end
        return documents(kwargs["symbol"], kwargs["interval"], end)


def snapshot(folder: Path) -> dict[str, bytes]:
    return {path.name: path.read_bytes() for path in sorted(folder.iterdir())}


def test_each_symbol_and_interval_is_refreshed_from_its_stored_start(tmp_path):
    folder = tmp_path / "um-futures"
    for symbol in ("BTCUSDT", "DOGEUSDT"):
        store(folder, symbol, datetime(2026, 12, 10, tzinfo=UTC))
    fetch = FakeFetch()
    results = desk_futures_results(tmp_path, NOW, fetch, ("BTCUSDT", "DOGEUSDT"))
    assert [(name, ready) for name, ready, _, _ in results] == [
        ("desk Futures data BTCUSDT (1h/4h/1d)", True),
        ("desk Futures data DOGEUSDT (1h/4h/1d)", True),
    ]
    assert [(c["symbol"], c["interval"]) for c in fetch.calls] == [
        (s, i) for s in ("BTCUSDT", "DOGEUSDT") for i in ("1h", "4h", "1d")
    ]
    assert all(
        c["start"] == START and c["perp_only"] and c["include_mark"] and c["now"] == NOW
        for c in fetch.calls
    )
    # Every file now reaches the latest closed candle; funding is the 1h one.
    assert stored_range(folder / "BTCUSDT_klines_1h.csv")[1] == _ms(
        datetime(2026, 12, 13, 4, tzinfo=UTC)
    )
    assert stored_range(folder / "BTCUSDT_klines_1d.csv")[1] == _ms(
        datetime(2026, 12, 12, tzinfo=UTC)
    )
    assert stored_range(folder / "BTCUSDT_funding_8h.csv")[1] == _ms(
        datetime(2026, 12, 13, tzinfo=UTC)
    )
    detail, evidence = results[0][2], results[0][3]
    assert detail == (
        "refreshed; last 1h candle 2026-12-13T04:00:00Z, "
        "last funding 2026-12-13T00:00:00Z"
    )
    assert evidence is not None and len(evidence["written"]) == 10


def test_a_failure_stays_with_its_symbol_and_writes_nothing_for_it(tmp_path):
    folder = tmp_path / "um-futures"
    for symbol in ("BTCUSDT", "ETHUSDT"):
        store(folder, symbol, datetime(2026, 12, 10, tzinfo=UTC))
    before = snapshot(folder)
    fetch = FakeFetch(fail={("ETHUSDT", "4h"): CandleDataError("ETHUSDT: gap")})
    results = desk_futures_results(tmp_path, NOW, fetch, ("ETHUSDT", "BTCUSDT"))
    eth, btc = results
    assert (
        eth[1] is False and "files unchanged (CandleDataError: ETHUSDT: gap)" in eth[2]
    )
    assert btc[1] is True
    after = snapshot(folder)
    eth_files = [name for name in before if name.startswith("ETHUSDT")]
    assert eth_files and all(after[name] == before[name] for name in eth_files), (
        "ETHUSDT's 1h fetch succeeded, but nothing of it was written"
    )
    assert after["BTCUSDT_klines_1h.csv"] != before["BTCUSDT_klines_1h.csv"]


def test_no_file_is_ever_shortened(tmp_path):
    folder = tmp_path / "um-futures"
    store(folder, "SOLUSDT", datetime(2026, 12, 12, tzinfo=UTC))
    before = snapshot(folder)
    # A fetch ending earlier than the stored files (e.g. a wrong clock).
    results = desk_futures_results(
        tmp_path, NOW, FakeFetch(end=datetime(2026, 12, 5, tzinfo=UTC)), ("SOLUSDT",)
    )
    assert results[0][1] is False and "no file is shortened" in results[0][2]
    assert snapshot(folder) == before
    # A later fetch whose 1h funding is shorter than stored keeps the stored file.
    store(folder, "XRPUSDT", datetime(2026, 12, 10, tzinfo=UTC))
    longer = folder / "XRPUSDT_funding_8h.csv"
    longer.write_text(
        documents("XRPUSDT", "1h", datetime(2026, 12, 13, 12, tzinfo=UTC))["funding"],
        encoding="utf-8",
        newline="\n",
    )
    kept = longer.read_bytes()
    [xrp] = desk_futures_results(tmp_path, NOW, FakeFetch(), ("XRPUSDT",))
    assert xrp[1] is True and xrp[3] is not None
    assert xrp[3]["kept"] == ["XRPUSDT_funding_8h.csv"]
    assert longer.read_bytes() == kept


def test_missing_folder_or_stored_file_fails_closed(tmp_path):
    [problem] = desk_futures_results(tmp_path, NOW, FakeFetch(), ("BTCUSDT",))
    assert problem[1] is False and "no desk Futures data folder" in problem[2]
    folder = tmp_path / "um-futures"
    store(folder, "BTCUSDT", datetime(2026, 12, 10, tzinfo=UTC))
    (folder / "BTCUSDT_klines_4h.csv").unlink()
    fetch = FakeFetch()
    [btc] = desk_futures_results(tmp_path, NOW, fetch, ("BTCUSDT",))
    assert btc[1] is False and "no stored BTCUSDT_klines_4h.csv" in btc[2]
    assert stored_range(folder / "BTCUSDT_klines_1h.csv")[1] < _ms(
        datetime(2026, 12, 10, tzinfo=UTC)
    ), "nothing written"


def test_the_daily_check_reports_one_line_per_symbol(tmp_path, monkeypatch):
    folder = tmp_path / "um-futures"
    store(folder, "BTCUSDT", datetime(2026, 12, 10, tzinfo=UTC))
    monkeypatch.setattr(
        daily_check,
        "desk_futures_results",
        lambda root, now, fetch: desk_futures_results(root, now, fetch, ("BTCUSDT",)),
    )
    monkeypatch.setattr(daily_check, "_forward_checks", lambda *a: [])
    monkeypatch.setattr(
        daily_check,
        "_paxg_forward_check",
        lambda *a: daily_check.CheckResult("p", True, ""),
    )
    monkeypatch.setattr(daily_check, "signal_engine_checks", lambda *a: [])
    monkeypatch.setattr(
        daily_check,
        "signal_outcome_check",
        lambda *a: daily_check.CheckResult("o", True, ""),
    )
    results = daily_check.run_daily_check(
        transport=lambda *a: (503, b"{}"),
        now=lambda: NOW,
        sleep=lambda _: None,
        futures_fetch=FakeFetch(),
        desk_futures=tmp_path,
    )
    [desk] = [item for item in results if item.name.startswith("desk Futures")]
    assert desk.ready and desk.evidence is not None
    assert desk.evidence["last_1h_candle_open"] == "2026-12-13T04:00:00Z"


@pytest.mark.parametrize("size", [10, 6000])
def test_stored_range_reads_both_ends(tmp_path, size):
    rows = "".join(f"{1000 + i},x\n" for i in range(size))
    path = tmp_path / "f.csv"
    path.write_text(f"# provenance\nfunding_time_ms,funding_rate\n{rows}")
    assert stored_range(path) == (1000, 1000 + size - 1)


def test_a_failed_write_leaves_every_stored_file_as_it_was(tmp_path, monkeypatch):
    """Codex #693: a write that fails part-way (e.g. a full disk) changes nothing."""
    folder = tmp_path / "um-futures"
    store(folder, "LINKUSDT", datetime(2026, 12, 10, tzinfo=UTC))
    before = snapshot(folder)
    real = Path.write_text
    calls = {"n": 0}

    def full_disk(self, *args, **kwargs):
        calls["n"] += 1
        if calls["n"] == 4:
            raise OSError(28, "No space left on device")
        return real(self, *args, **kwargs)

    monkeypatch.setattr(Path, "write_text", full_disk)
    [link] = desk_futures_results(tmp_path, NOW, FakeFetch(), ("LINKUSDT",))
    assert link[1] is False and "files unchanged (OSError" in link[2]
    assert snapshot(folder) == before, "no stored file replaced, no temporary left"
