"""l2-free-pilot-v1, stage 0 (#516): the terms gate, the probe and the projection.

Every book, trade and size here is SYNTHETIC and the vendor is a function: nothing
reaches Tardis.dev and no figure is real.
"""

from __future__ import annotations

import base64
import gzip
import hashlib
import json
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import httpx
import pytest
from trading_platform_api.research import l2_pilot0 as l2
from trading_platform_api.research import read_only_report as ro

COMMIT = "d" * 40
REPO = Path(__file__).resolve().parents[2]
TERMS = f"{l2.ISSUE}#issuecomment-1234567890"
FIRST, LAST = date(2020, 1, 1), date(2026, 12, 1)
MS = 1000  # microseconds


def start(day: date) -> int:
    return int(datetime(day.year, day.month, day.day, tzinfo=UTC).timestamp()) * 10**6


def book_rows(day: date, coin: str = "BTCUSDT") -> list[str]:
    """SYNTHETIC: one early update, a snapshot, updates 100 ms apart, then a
    second snapshot after a reconnect."""
    at = start(day)

    def row(ms: int, snapshot: str, side: str, price: str, amount: str) -> str:
        t = at + ms * MS
        return f"binance-futures,{coin},{t},{t + MS},{snapshot},{side},{price},{amount}"

    return [
        row(0, "false", "bid", "9000", "1"),
        *(row(10, "true", "bid", str(9999 - 10 * n), "1") for n in range(4)),
        *(row(10, "true", "ask", str(10001 + 10 * n), "1") for n in range(3)),
        *(row(100 + 100 * n, "false", "ask", "10001", str(n % 2)) for n in range(10)),
        row(5000, "true", "bid", "9999", "1"),
        row(5000, "true", "ask", "10001", "1"),
        row(5100, "false", "bid", "9999", "0"),
    ]


def trade_rows(day: date, coin: str = "BTCUSDT") -> list[str]:
    at = start(day)
    return [
        f"binance-futures,{coin},{at + n * MS},{at + n * MS},{n},{side},10000,1"
        for n, side in enumerate(("buy", "sell", "sell"))
    ]


def packed(kind: str, rows: list[str], header: str | None = None) -> bytes:
    text = "\n".join([header or l2.COLUMNS[kind], *rows]) + "\n"
    return gzip.compress(text.encode(), mtime=0)


class World:
    """The SYNTHETIC vendor: probe files are real gzip, every other size is said."""

    def __init__(self, other: int = 10**8) -> None:
        self.asked: list[tuple[str, str]] = []
        self.files: dict[str, bytes] = {}
        self.status: dict[str, int] = {}
        self.other = other
        self.md5: str | None = None
        for day in (FIRST, LAST):
            self.files[l2.file_url(l2.BOOK, "BTCUSDT", day)] = packed(
                l2.BOOK, book_rows(day)
            )
            self.files[l2.file_url(l2.TRADES, "BTCUSDT", day)] = packed(
                l2.TRADES, trade_rows(day)
            )

    def __call__(self, request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        self.asked.append((request.method, url))
        if url in self.status:
            return httpx.Response(self.status[url])
        body = self.files.get(url)
        if request.method == "HEAD":
            size = self.other if body is None else len(body)
            if "XAUUSDT" in url and "/2026/" not in url:
                return httpx.Response(404)
            return httpx.Response(200, headers={"content-length": str(size)})
        if body is None:
            return httpx.Response(404)
        md5 = self.md5 or hashlib.md5(body, usedforsecurity=False).hexdigest()
        # Sent as an encoded body on purpose: the .gz itself must be kept.
        return httpx.Response(
            200,
            headers={"x-md5": md5, "content-encoding": "gzip"},
            stream=httpx.ByteStream(body),
        )

    def vendor(self) -> l2.Vendor:
        clock = iter(range(10**6))
        return l2.Vendor(
            httpx.MockTransport(self), lambda _: None, lambda: float(next(clock))
        )


@pytest.fixture(autouse=True)
def space(monkeypatch: Any) -> None:
    monkeypatch.setattr(l2, "check_space", lambda root: None)


# ---- the text and the gate ------------------------------------------------------------


def test_the_approved_text_and_its_numbers_are_pinned(monkeypatch: Any) -> None:
    l2.check_text(REPO)
    text = (REPO / l2.PREREG_PATH).read_text("utf-8")
    assert "exceeds **10† days** of wall time or **500† GB** of download" in text
    assert "January, April, July and October only" in text
    assert (len(l2.DAYS), l2.DAYS[0], l2.DAYS[-1]) == (84, FIRST, LAST)
    assert (l2.MAX_WALL_DAYS, l2.MAX_BYTES) == (10, 500 * 10**9)
    assert (l2.NEAR_BOOK_PERCENT, l2.GAP_FLAG_US) == (Decimal("0.25"), 250_000)
    monkeypatch.setattr(l2, "PREREG_SHA256", "0" * 64)
    with pytest.raises(ro.ReadOnlyError, match="PROTOCOL_CHANGED"):
        l2.check_text(REPO)


@pytest.mark.parametrize("given", [None, "", "yes", l2.ISSUE, f"{TERMS} "])
def test_nothing_is_requested_before_the_terms_line_is_posted(
    given: str | None, tmp_path: Path, monkeypatch: Any, capsys: Any
) -> None:
    monkeypatch.setattr(ro.provenance, "code_commit", lambda git: COMMIT)
    world = World()
    args = SimpleNamespace(
        terms_comment=given, data=tmp_path / "d", env_file=tmp_path / "e", out=tmp_path
    )
    assert l2.run_command(args, world.vendor()) == 2
    assert world.asked == [] and not (tmp_path / "d").exists()
    assert "TERMS_NOT_CONFIRMED" in capsys.readouterr().err


# ---- the whole stage ------------------------------------------------------------------


def test_stage_0_measures_two_days_and_projects_the_rest(
    tmp_path: Path, monkeypatch: Any, capsys: Any
) -> None:
    monkeypatch.setattr(ro.provenance, "code_commit", lambda git: COMMIT)
    # CI tests the installed package, which lies outside the repository.
    monkeypatch.setattr(l2, "run_git", lambda folder: lambda arguments: str(REPO))
    world = World()
    args = SimpleNamespace(
        terms_comment=TERMS,
        data=tmp_path / "data",
        env_file=tmp_path / ".env",
        out=tmp_path / "out",
    )
    # The SYNTHETIC files are tiny and "slow", so the projected time is enormous.
    assert l2.run_command(args, world.vendor()) == 1
    downloads = [url for method, url in world.asked if method == "GET"]
    assert sorted(downloads) == sorted(world.files)  # two BTCUSDT days, nothing else
    assert len(world.asked) - len(downloads) == 7 * 84 * 2
    report = json.loads((tmp_path / "out" / f"{l2.REPORT}.json").read_text())
    assert report["reasons"] == ["the projection is over 10 days: the owner chooses"]
    book, trades = report["probe"][0][l2.BOOK], report["probe"][0][l2.TRADES]
    assert book["rows"] == 21 and book["rows_before_first_snapshot"] == 1
    opening, second = book["snapshots"]
    assert (opening["bid_levels"], opening["ask_levels"]) == (4, 3)
    # Mid 10,000: bids reach 9,969 (0.31 %), asks 10,021 (0.21 %).
    assert opening["reach_percent_of_mid"] == {"bid": "0.3100", "ask": "0.2100"}
    assert not opening["covers_near_book"] and second["bid_levels"] == 1
    assert book["update_gap_ms"]["median"] == "100.000"
    assert book["update_gap_ms"]["largest"] == "4100.000"
    assert not book["median_gap_over_250_ms"] and book["md5_checked"]
    assert trades["sides"] == {"buy": 1, "sell": 2}
    gold = report["projection"]["all_days"]["per_coin"]["XAUUSDT"]
    assert (gold["first"], gold["days"], gold["bytes"]) == (
        "2026-01-01",
        12,
        24 * 10**8,
    )
    assert report["projection"]["january_april_july_october"]["coin_days"] == 6 * 28 + 4

    data = tmp_path / "data"
    assert not (data / "tmp" / "stage0").exists() and not list(data.rglob("*.gz"))
    manifest = (data / "manifest" / "BTCUSDT.jsonl").read_text().splitlines()
    assert len(manifest) == 4 and all(
        len(json.loads(m)["sha256"]) == 64 for m in manifest
    )
    shown = capsys.readouterr().out
    text = (tmp_path / "out" / f"{l2.REPORT}.md").read_text()
    assert TERMS in text and COMMIT in text and "Stop: back to the owner" in text
    assert str(tmp_path) not in text + shown
    for price in ("9999", "10001", "10000"):  # no price is reported
        assert price not in text

    world.asked.clear()  # a finished day is not downloaded again
    assert l2.run_command(args, world.vendor()) == 1 and world.asked == []


# ---- the limits -----------------------------------------------------------------------


def sizes_of(size: int | None) -> dict[str, Any]:
    return {
        coin: {kind: {d.isoformat(): size for d in l2.DAYS} for kind in l2.KINDS}
        for coin in l2.COINS
    }


def probe(seconds: float, reading: float, size: int = 10**9) -> dict[str, Any]:
    file = {
        "file": "x",
        "bytes": size,
        "download_seconds": seconds,
        "processing_seconds": reading,
        "format_differs": [],
    }
    return {"day": FIRST.isoformat(), l2.BOOK: dict(file), l2.TRADES: dict(file)}


def verdict(size: int, seconds: float, reading: float) -> list[str]:
    sizes = sizes_of(size)
    for kind in l2.KINDS:
        sizes["BTCUSDT"][kind][FIRST.isoformat()] = 10**9
    probes = [probe(seconds, reading), probe(0, 0)]
    stop, reasons = l2.outcome(sizes, l2.project(sizes, probes), probes)
    assert stop == bool(reasons)
    return [reason.split(":")[0] for reason in reasons]


def test_the_two_limits_stop_the_pilot() -> None:
    # 588 coin-days x 2 files: 1,176 files.
    assert verdict(400 * 10**6, 10, 10) == []  # 471 GB
    assert verdict(430 * 10**6, 10, 10) == ["the projection is over 500 GB"]
    # 471 GB at 100 s and 5 x 20 s a GB is 1.1 days; at 1,000 and 5 x 200, 10.9.
    assert verdict(400 * 10**6, 100, 20) == []
    assert verdict(400 * 10**6, 1000, 200) == ["the projection is over 10 days"]


def test_a_file_without_a_stated_size_is_taken_as_the_larger_probe_file() -> None:
    probes = [probe(1, 1, 10**9), probe(1, 1, 2 * 10**9)]
    plan = l2.project(sizes_of(None), probes)["all_days"]
    assert plan["bytes"] == 588 * 2 * 2 * 10**9
    assert plan["files_without_a_stated_size"] == 1176


def test_a_size_other_than_stated_goes_back_to_the_owner() -> None:
    probes = [probe(1, 1), probe(1, 1)]
    sizes = sizes_of(5)
    reasons = l2.outcome(sizes, l2.project(sizes, probes), probes)[1]
    assert reasons and all("not the size the vendor states" in r for r in reasons)


# ---- one file -------------------------------------------------------------------------


def read(tmp_path: Path, kind: str, rows: list[str], header: str | None = None) -> Any:
    path = tmp_path / "x.csv.gz"
    path.write_bytes(packed(kind, rows, header))
    return l2.read_file(path, kind, "BTCUSDT", FIRST)["format_differs"]


def test_a_format_that_differs_is_named(tmp_path: Path) -> None:
    good = book_rows(FIRST)
    assert read(tmp_path, l2.BOOK, good) == []
    assert read(tmp_path, l2.BOOK, good, "exchange,symbol")[0].startswith("columns")
    assert "documented fields" in read(tmp_path, l2.BOOK, [*good, "a,b"])[0]
    assert "no snapshot row" in read(tmp_path, l2.BOOK, good[:1])
    assert "symbol" in read(tmp_path, l2.BOOK, book_rows(FIRST, "ETHUSDT"))[0]
    assert "microseconds" in read(tmp_path, l2.TRADES, trade_rows(LAST))[0]
    empty = tmp_path / "empty.csv.gz"
    empty.write_bytes(gzip.compress(b""))
    found = l2.read_file(empty, l2.BOOK, "BTCUSDT", FIRST)
    assert found["format_differs"] == ["columns: the file is empty"]


def test_a_wrong_checksum_is_downloaded_once_more_then_refused(tmp_path: Path) -> None:
    world = World()
    world.md5 = "0" * 32
    with pytest.raises(ro.ReadOnlyError, match="CHECKSUM_FAILED"):
        l2.probe_day(tmp_path, world.vendor(), FIRST, COMMIT)
    assert len(world.asked) == 2 and not list(tmp_path.rglob("*.gz"))


def test_the_vendors_md5_is_read_from_a_redirect_in_either_spelling() -> None:
    digest = hashlib.md5(b"x", usedforsecurity=False)
    first = httpx.Response(302, headers={"x-md5": digest.hexdigest().upper()})
    last = httpx.Response(200, headers={"etag": '"abc-12"'}, history=[first])
    assert l2.stated_md5(last) == digest.hexdigest()
    encoded = base64.b64encode(digest.digest()).decode()
    assert l2.stated_md5(httpx.Response(200, headers={"x-md5": encoded})) == (
        digest.hexdigest()
    )
    assert l2.stated_md5(httpx.Response(200, headers={"etag": '"abc-12"'})) is None


def test_a_failing_vendor_stops_with_the_files_name_only() -> None:
    world = World()
    url = l2.file_url(l2.BOOK, "BTCUSDT", FIRST)
    world.status[url] = 503
    with pytest.raises(ro.ReadOnlyError) as caught:
        world.vendor().size(url, l2.file_name(l2.BOOK, "BTCUSDT", FIRST))
    assert "HTTP 503" in str(caught.value) and "https" not in str(caught.value)
    assert len(world.asked) == 4


def test_peak_memory_is_in_bytes() -> None:
    peak = l2.peak_memory()
    assert peak is not None and 10**7 < peak < 10**11
