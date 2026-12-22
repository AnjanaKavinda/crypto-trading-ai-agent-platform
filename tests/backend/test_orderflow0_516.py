"""futures-orderflow-full-v1 step 0: validation rules, sources, book, report (#516).

Every file, book, trade, key and recorder day here is SYNTHETIC and every HTTP
call is mocked: nothing reaches Binance or the vendor, and no figure is real.
"""

from __future__ import annotations

import gzip
import hashlib
import io
import json
import logging
import mmap
import os
import traceback
import zipfile
from collections.abc import Callable, Iterator
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

import httpx
import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from trading_platform_api.research import orderflow0 as step0
from trading_platform_api.research import orderflow0_book as book
from trading_platform_api.research import orderflow0_jobs as jobs
from trading_platform_api.research import orderflow0_rules as rules
from trading_platform_api.research import orderflow0_sources as sources

KEY = "synthetic-vendor-key-0123456789"
REPO = Path(__file__).resolve().parents[2]
COIN = "BTCUSDT"
DAY = date(2025, 7, 1)  # a sample day in source B's calibration window
START = jobs.day_start_ms(DAY)
S = 10**8
COMMIT = "0" * 40


# ---- rules ---------------------------------------------------------------------------


def test_the_committed_rules_are_the_approved_ones(monkeypatch: Any) -> None:
    monkeypatch.chdir(REPO)
    rules.check_rules()


def test_a_changed_threshold_or_text_is_refused(
    monkeypatch: Any, tmp_path: Path
) -> None:
    path = REPO / rules.PREREG_PATH
    changed = tmp_path / "text.md"
    changed.write_bytes(path.read_bytes().replace(b"99.5%", b"99.0%"))
    with pytest.raises(rules.Step0Error, match="PREREG_CHANGED"):
        rules.check_rules(changed)
    crlf = tmp_path / "crlf.md"
    crlf.write_bytes(path.read_bytes().replace(b"\n", b"\r\n"))
    rules.check_rules(crlf)  # a Windows checkout is the same text
    monkeypatch.setitem(rules.T, "valid_days_pass_min", Decimal("0.9"))
    with pytest.raises(rules.Step0Error, match="THRESHOLDS_CHANGED"):
        rules.check_rules(path)
    monkeypatch.undo()
    monkeypatch.setitem(rules.THRESHOLDS, "valid_days_pass_min", "0.90")
    with pytest.raises(rules.Step0Error, match="THRESHOLDS_CHANGED"):
        rules.check_rules(path)


@pytest.mark.parametrize(
    ("label", "count", "total", "expected"),
    [
        (rules.valid_days_label, 95, 100, "PASS"),
        (rules.valid_days_label, 949, 1000, "LIMITED"),
        (rules.valid_days_label, 80, 100, "LIMITED"),
        (rules.valid_days_label, 799, 1000, "FAIL"),
        (rules.b_volume_label, 99, 100, "PASS"),
        (rules.b_volume_label, 989, 1000, "LIMITED"),
        (rules.b_volume_label, 951, 1000, "LIMITED"),
        (rules.b_volume_label, 95, 100, "FAIL"),  # "above 95%"
        (rules.bbo_label, 99, 100, "PASS"),
        (rules.bbo_label, 989, 1000, "LIMITED"),
        (rules.bbo_label, 95, 100, "LIMITED"),
        (rules.bbo_label, 949, 1000, "FAIL"),
        (rules.bbo_label, 0, 0, "FAIL"),
    ],
)
def test_labels_at_their_boundaries(
    label: Callable[[int, int], str], count: int, total: int, expected: str
) -> None:
    assert label(count, total) == expected


def test_size_agreement_at_its_boundaries() -> None:
    assert rules.difference(102, 100) == 200 and rules.difference(98, 100) == 200
    assert rules.difference(102 * S + 1, 100 * S) == 201  # rounded up: not within
    assert rules.difference(0, 0) == 0 and rules.difference(1, 0) == rules.CAP
    assert rules.sizes_agree({200: 95, 1001: 5})  # median 2%, exactly 95% within 10%
    assert not rules.sizes_agree({201: 95, 1001: 5})
    assert not rules.sizes_agree({200: 94, 1001: 6})
    assert rules.sizes_agree({200: 60, 1000: 40})
    assert not rules.sizes_agree({})


def test_windows_and_sample_days() -> None:
    assert [len(rules.window_days(s, COIN)) for s in "AB"] == [974, 518]
    assert len(rules.window_days("A", "XAUUSDT")) == 330
    samples = rules.sample_days(COIN)
    assert len(samples) == 34 and {d.day for d in samples} == {1, 15}
    assert set(samples) <= set(rules.window_days("A", COIN))
    assert rules.ANOMALY_DAYS[-1] == date(2025, 5, 19)
    assert len(rules.ANOMALY_DAYS) == 30
    # Why section 11 c) cannot be run on them: before source B begins.
    assert max(rules.ANOMALY_DAYS) < rules.VENDOR_START


def test_exact_numbers() -> None:
    assert rules.scaled("0.1") == S // 10 and rules.scaled("-5.00000000") == -5 * S
    assert rules.scaled("1e-05") == 1000
    for bad in ("", "abc", "1.123456789", "NaN"):
        with pytest.raises(rules.Step0Error):
            rules.scaled(bad)


# ---- the book rebuilder -----------------------------------------------------------------


def msg(
    at: int,
    levels: str = "",
    ids: tuple[int, int, int] | None = None,
    snapshot: int | None = None,
    checkpoint: bool = False,
) -> book.Message:
    """``levels``: "b100:1 a101:2"; ``ids``: (first, final, previous)."""
    parsed = []
    for part in levels.split():
        price, size = part[1:].split(":")
        side = "bid" if part[0] == "b" else "ask"
        parsed.append((side, int(price), int(size)))
    first, final, previous = ids or (None, None, None)
    received = at * 10**6 + (0 if checkpoint else 7)
    return book.Message(
        snapshot is not None,
        at,
        received,
        not checkpoint,
        first,
        final,
        previous,
        snapshot,
        tuple(parsed),
    )


def rebuild(
    *feed: book.Message, start: int = 0
) -> tuple[book.Rebuilder, dict[int, tuple[dict[int, int], dict[int, int]] | None]]:
    seen: dict[int, tuple[dict[int, int], dict[int, int]] | None] = {}

    def second(index: int, bids: Any, asks: Any) -> None:
        assert index not in seen
        seen[index] = None if bids is None else (dict(bids), dict(asks))

    builder = book.Rebuilder(start, second)
    for message in feed:
        builder.feed(message)
    builder.finish()
    assert len(seen) == book.SECONDS
    return builder, seen


def test_a_sequence_gap_ends_validity_and_the_next_snapshot_restores_it() -> None:
    builder, seen = rebuild(
        msg(500, "b100:1 a101:1", snapshot=10),
        msg(1500, "b100:2", ids=(9, 12, 8)),  # the first update may straddle it
        msg(2500, "a101:0 a102:3", ids=(13, 14, 12)),
        msg(5500, "b100:9", ids=(17, 18, 16)),  # 14 -> 16: an update was missed
        msg(6500, "b100:9", ids=(19, 20, 18)),
        msg(8500, "b90:5 a95:5", snapshot=30),
        msg(9500, "", ids=(31, 31, 30)),  # no level changed
        msg(10500, "b91:1", ids=(32, 32, 31)),
    )
    assert seen[0] is None  # nothing before the first snapshot
    assert seen[1] == ({100: 1}, {101: 1})
    assert seen[2] == ({100: 2}, {101: 1})
    # Seconds 3-5 follow the last good message but the next one shows a miss.
    assert [seen[s] for s in (3, 4, 5, 6, 7, 8)] == [None] * 6
    assert seen[9] == ({90: 5}, {95: 5}) and seen[10] == ({90: 5}, {95: 5})
    assert seen[11] is None  # no later message proves it
    (gap,) = builder.gaps
    assert (gap.start_ms, gap.end_ms, gap.cause) == (2500, 8500, "re_snapshot")


def test_a_checkpoint_continues_the_book_and_stale_updates_change_nothing() -> None:
    hour = book.HOUR_MS
    builder, seen = rebuild(
        msg(500, "b100:1 a101:1", snapshot=10),
        msg(hour - 900, "b100:2", ids=(11, 12, 10)),
        msg(hour, "b100:2 b50:7 a101:1", snapshot=12, checkpoint=True),
        msg(hour + 100, "b100:9", ids=(11, 12, 10)),  # already in the book
        msg(hour + 1500, "b100:3", ids=(13, 13, 12)),
        msg(hour + 2500, "", ids=(14, 14, 13)),
    )
    assert builder.gaps == [] and builder.stale == 1
    assert seen[3600] == ({100: 2, 50: 7}, {101: 1})
    assert seen[3602] == ({100: 3, 50: 7}, {101: 1})


def test_gap_causes_and_an_empty_snapshot() -> None:
    builder, seen = rebuild(
        msg(500, "b100:1 a101:1", snapshot=10),
        msg(1500, "", ids=(99, 99, 98)),
        msg(book.HOUR_MS, "", snapshot=100, checkpoint=True),
    )
    assert [gap.cause for gap in builder.gaps] == ["unexplained"]
    assert seen[3601] is None  # an empty snapshot clears the book
    listed = datetime(2026, 4, 3, tzinfo=UTC)
    moment = int(listed.timestamp()) * 1000
    assert book.cause(moment, moment + 1, True) == "vendor_listed"
    outage_end = book.OUTAGES[0][1]  # 2026-04-01 hour 09 is the last listed hour
    assert outage_end == int(datetime(2026, 4, 1, 10, tzinfo=UTC).timestamp()) * 1000
    assert book.cause(outage_end, outage_end + 1, True) == "re_snapshot"


def test_a_missing_hour_loses_the_book() -> None:
    seen = {}
    builder = book.Rebuilder(0, lambda s, b, a: seen.__setitem__(s, b))
    builder.feed(msg(500, "b100:1 a101:1", snapshot=10))
    builder.feed(msg(1500, "", ids=(11, 11, 10)))
    builder.lose("MISSING_HOUR", book.HOUR_MS)
    builder.feed(msg(2 * book.HOUR_MS + 500, "b1:1", ids=(12, 12, 11)))
    builder.finish()
    assert seen[1] and not seen[2] and not seen[7201]
    assert [gap.reason for gap in builder.gaps] == ["MISSING_HOUR"]


def test_band_sums_on_a_hand_built_book() -> None:
    # Mid 100.00: the 1% band is 99..101, the 2% band 98..102, and so on.
    bids = {9990: 1, 9900: 2, 9899: 4, 9800: 8, 9500: 16, 9499: 32}
    asks = {10010: 1, 10100: 3, 10101: 5, 10500: 7, 10501: 9}
    assert jobs.band_sums(bids, asks) == {
        -1: 3,
        -2: 15,
        -3: 15,
        -4: 15,
        -5: 31,
        1: 4,
        2: 9,
        3: 9,
        4: 9,
        5: 16,
    }


# ---- files ---------------------------------------------------------------------------


def zipped(text: str) -> bytes:
    raw = io.BytesIO()
    with zipfile.ZipFile(raw, "w") as archive:
        archive.writestr("synthetic.csv", text)
    return raw.getvalue()


def depth_csv(
    stamps: list[int],
    sizes: Callable[[int, int], Any] = lambda s, band: 10 * band,
    price: Callable[[int, float], str] = lambda s, band: "100.5",
    start: int = START,
) -> str:
    """``price``: the implied price (notional / depth) of a band (Clarification 1)."""
    lines = ["timestamp,percentage,depth,notional"]
    for second in stamps:
        moment = datetime.fromtimestamp(start // 1000 + second, UTC)
        for band in (-5, -4, -3, -2, -1, -0.2, 0.2, 1, 2, 3, 4, 5):
            size = 1 if abs(band) < 1 else sizes(second, abs(int(band)))
            notional = Decimal(str(size)) * Decimal(price(second, band))
            lines.append(f"{moment:%Y-%m-%d %H:%M:%S},{band:.2f},{size},{notional}")
    return "\n".join(lines) + "\n"


def agg_csv(skip: tuple[int, ...] = (), price: str = "100.5") -> str:
    """Two trades a minute: 2 bought, 1 sold."""
    lines = [
        "agg_trade_id,price,quantity,first_trade_id,last_trade_id,transact_time,"
        "is_buyer_maker"
    ]
    for minute in range(1440):
        at = START + minute * 60_000
        size = "1.9" if minute in skip else "2"
        n = 2 * minute
        lines.append(f"{n + 1},{price},{size},{n + 9001},{n + 9001},{at},false")
        lines.append(f"{n + 2},{price},1,{n + 9002},{n + 9002},{at + 5},true")
    return "\n".join(lines) + "\n"


def kline_csv() -> str:
    lines = [
        "open_time,open,high,low,close,volume,close_time,quote_volume,count,"
        "taker_buy_volume,taker_buy_quote_volume,ignore"
    ]
    for minute in range(1440):
        at = START + minute * 60_000
        lines.append(f"{at},100,101,100,100,3,{at + 59_999},300,2,2,200,0")
    return "\n".join(lines) + "\n"


BOOK_TYPES = {
    "received_time": pa.int64(),
    "event_time": pa.int64(),
    "transaction_time": pa.int64(),
    "symbol": pa.string(),
    "event_type": pa.string(),
    "first_update_id": pa.int64(),
    "final_update_id": pa.int64(),
    "prev_final_update_id": pa.int64(),
    "last_update_id": pa.int64(),
    "side": pa.string(),
    "price": pa.string(),
    "quantity": pa.string(),
    "order_count": pa.int64(),
}


def parquet(rows: list[tuple[Any, ...]], types: dict[str, Any]) -> bytes:
    columns = list(zip(*rows, strict=True)) if rows else [[] for _ in types]
    table = pa.table(
        {n: pa.array(list(c), t) for (n, t), c in zip(types.items(), columns)}
    )
    raw = io.BytesIO()
    pq.write_table(table, raw, compression="zstd")
    return raw.getvalue()


# Summed outward from a mid of 100.5 (in units of the synthetic bookDepth file):
# 10 a band a side, so the bands hold 10, 20, 30, 40, 50.
BIDS = {f"{100.5 * (1 - b / 100) + 0.1:.2f}": "10" for b in range(1, 6)}
ASKS = {f"{100.5 * (1 + b / 100) - 0.1:.2f}": "10" for b in range(1, 6)}


def book_hour(
    hour: int, start: int = START, coin: str = COIN, **change: Any
) -> list[tuple[Any, ...]]:
    """A checkpoint, then an update every 10 minutes and one at the hour's end."""
    at, base = start + hour * book.HOUR_MS, hour * 100 + 1000
    bids, asks = change.get("bids", BIDS), change.get("asks", ASKS)
    rows: list[tuple[Any, ...]] = []
    for side, levels in (("bid", bids), ("ask", asks)):
        for price, size in levels.items():
            rows.append(
                (at * 10**6, at, None, coin, "snapshot", None, base, None, base)
                + (side, price, size, None)
            )
    moments = [at + 600_000 * i + 1 for i in range(6)] + [at + book.HOUR_MS - 1]
    previous = base
    for number, moment in enumerate(moments):
        final = base + 100 if number == 6 else base + number + 1
        rows.append(
            (moment * 10**6 + 3, moment, moment, coin, "update", previous + 1, final)
            + (previous, None, "bid", "1", "1", None)
        )
        previous = final
    return rows


TRADE_TYPES = {
    "received_time": pa.int64(),
    "event_time": pa.int64(),
    "symbol": pa.string(),
    "trade_id": pa.int64(),
    "price": pa.string(),
    "quantity": pa.string(),
    "trade_time": pa.int64(),
    "is_buyer_maker": pa.bool_(),
    "order_type": pa.string(),
}


def trade_hour(hour: int, start: int = START) -> list[tuple[Any, ...]]:
    rows: list[tuple[Any, ...]] = []
    for minute in range(hour * 60, hour * 60 + 60):
        at = start + minute * 60_000
        for n, (size, maker) in enumerate((("2", False), ("1", True))):
            rows.append(
                (at * 10**6, at, COIN, 9001 + 2 * minute + n, "100.5", size, at + n)
                + (maker, "MARKET")
            )
        rows.append((at * 10**6, at, COIN, 1, "0", "0", at, False, "NA"))
    return rows


class OneShot(httpx.SyncByteStream):
    def __init__(self, data: bytes) -> None:
        self.data = data

    def __iter__(self) -> Iterator[bytes]:
        yield self.data


class Fake:
    """Mocked Binance archive and vendor. ``files`` overrides any file by name."""

    def __init__(self) -> None:
        self.requests: list[httpx.Request] = []
        self.files: dict[str, bytes | int | list[bytes | int]] = {}
        self.make: dict[str, bytes] = {}

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if request.url.host == "api.cryptohftdata.com":
            if request.url.path.endswith("/symbols"):
                return httpx.Response(200, json={"symbols": [COIN]})
            return self.answer(request.url.params["file"])
        if request.url.host == "data.binance.vision":
            return self.answer(request.url.path.rsplit("/", 1)[-1])
        kind = request.url.params["prefix"].split("/")[4]
        keys = "".join(
            f"<Contents><Key>x/{COIN}-{kind}-{d}.zip{end}</Key></Contents>"
            for d in ("2023-01-01", "2026-11-30")
            for end in ("", ".CHECKSUM")
        )
        body = f"<ListBucketResult><IsTruncated>false</IsTruncated>{keys}"
        return httpx.Response(200, text=body + "</ListBucketResult>")

    def answer(self, name: str) -> httpx.Response:
        content = self.files.get(name)
        if isinstance(content, list):
            content = content.pop(0) if len(content) > 1 else content[0]
        if content is None:
            content = self.default(name)
        if isinstance(content, int):
            return httpx.Response(content, headers={"retry-after": "7"})
        return httpx.Response(200, stream=OneShot(content))

    def default(self, name: str) -> bytes | int:
        if name.endswith(".CHECKSUM"):
            data = self.files.get(name[: -len(".CHECKSUM")])
            if isinstance(data, list):
                data = data[-1]
            data = self.default(name[: -len(".CHECKSUM")]) if data is None else data
            if isinstance(data, int):
                return data
            return f"{hashlib.sha256(data).hexdigest()}  {name}\n".encode()
        if name not in self.make:
            if "bookDepth" in name:
                made = zipped(depth_csv(list(range(30, 86_400, 3600))))
            elif "aggTrades" in name:
                made = zipped(agg_csv())
            elif "-1m-" in name:
                made = zipped(kline_csv())
            elif name.endswith("_orderbook.parquet"):
                made = parquet(book_hour(int(name.split("/")[2])), BOOK_TYPES)
            else:
                made = parquet(trade_hour(int(name.split("/")[2])), TRADE_TYPES)
            self.make[name] = made
        return self.make[name]


def context(fake: Fake, root: Path, key: str = KEY, **extra: Any) -> jobs.Context:
    http = sources.Http(httpx.MockTransport(fake), lambda _: None)
    vendor = sources.Vendor(http, key)
    return jobs.Context(root, http, COMMIT, vendor, floor=0, **extra)


def one(
    fake: Fake, root: Path, source: str, day: date = DAY, **extra: Any
) -> dict[str, Any]:
    root.mkdir(parents=True, exist_ok=True)
    ((_, _result),) = list(
        jobs.run_days(context(fake, root, **extra), source, COIN, [day])
    )
    return json.loads(jobs.result_path(root, source, COIN, day).read_text("utf-8"))


def raw_left(root: Path) -> list[Path]:
    names = {p.suffix for p in root.rglob("*") if p.is_file()}
    assert names <= {".json", ".jsonl", ".md"}
    return [p for p in (root / "tmp").rglob("*") if p.is_file()]


def manifest(root: Path) -> list[dict[str, Any]]:
    path = root / "manifest" / f"{COIN}.jsonl"
    return [json.loads(line) for line in path.read_text("utf-8").splitlines()]


# ---- source A --------------------------------------------------------------------------


def test_a_clean_day_of_source_a(tmp_path: Path) -> None:
    result = one(Fake(), tmp_path, "A")
    assert result["valid"] and result["backward_files"] == 0
    assert result["depth"]["snapshots"] == result["depth"]["sane"] == 24
    assert result["depth"]["cumulative"] == 24
    assert result["depth"]["spacing"] == {"3600": 23}
    totals = result["agg_kline"].pop("day_totals")
    assert totals["passes"] and totals["agg_volume"] == totals["kline_volume"] > 0
    assert totals["agg_taker_buy"] == totals["kline_taker_buy"] > 0
    assert result["agg_kline"] == {
        "minutes": 1440,
        "volume_agrees": 1440,
        "price_inside": 1440,
        "passes": True,
    }
    lines = manifest(tmp_path)
    assert [line["type"] for line in lines] == ["bookDepth", "aggTrades", "klines"]
    assert all(line["status"] == "OK" and line["sha256"] for line in lines)
    assert [line["rows"] for line in lines] == [24 * 12, 2880, 1440]
    assert raw_left(tmp_path) == []


def test_checksum_mismatch_then_redownload_then_missing(tmp_path: Path) -> None:
    name = sources.archive_name("bookDepth", COIN, DAY)
    good = zipped(depth_csv([30]))
    fake = Fake()
    fake.files[name] = [b"damaged", good]
    result = one(fake, tmp_path / "once", "A")
    assert result["valid"] and result["checksum_failures"] == 1
    fake = Fake()
    fake.files[name] = [b"damaged", b"damaged again"]
    fake.files[f"{name}.CHECKSUM"] = f"{'0' * 64}  {name}".encode()
    result = one(fake, tmp_path / "twice", "A")
    assert result["checksum_failures"] == 2 and not result["valid"]
    assert result["reasons"] == ["CHECKSUM_FAILED bookDepth"] and result["missing"]
    asked = [r for r in fake.requests if r.url.path.endswith(name)]
    assert len(asked) == 2  # one re-download, no more
    fake = Fake()
    fake.files[name] = 404
    result = one(fake, tmp_path / "absent", "A")
    assert result["reasons"] == ["NOT_AVAILABLE bookDepth"]


def test_bookdepth_sanity_at_its_boundary(tmp_path: Path) -> None:
    def day_with(bad: int, root: Path) -> dict[str, Any]:
        def sizes(second: int, band: int) -> int:
            return 10 - band if second < 30 * bad else 10 * band  # shrinks outward

        fake = Fake()
        stamps = list(range(0, 30 * 1000, 30))
        fake.files[sources.archive_name("bookDepth", COIN, DAY)] = zipped(
            depth_csv(stamps, sizes)
        )
        return one(fake, root, "A")

    at_limit = day_with(5, tmp_path / "a")  # 995 of 1,000 sane
    assert at_limit["valid"] and at_limit["depth"]["sane"] == 995
    over = day_with(6, tmp_path / "b")
    assert over["reasons"] == ["BOOKDEPTH_SANITY"]


def test_a_size_of_zero_is_not_sane_and_a_backward_file_is_counted(
    tmp_path: Path,
) -> None:
    fake = Fake()
    name = sources.archive_name("bookDepth", COIN, DAY)
    fake.files[name] = zipped(depth_csv([60, 30], lambda s, band: 0))
    result = one(fake, tmp_path, "A")
    assert result["depth"]["sane"] == 0 and result["depth"]["cumulative"] == 2
    assert result["backward_files"] == 1


def test_aggtrades_against_klines_at_the_boundary(tmp_path: Path) -> None:
    name = sources.archive_name("aggTrades", COIN, DAY)
    for skip, passes in (((5,), True), ((5, 6), False)):  # 1 of 1,440 is allowed
        fake = Fake()
        fake.files[name] = zipped(agg_csv(skip))
        result = one(fake, tmp_path / str(len(skip)), "A")
        assert result["agg_kline"]["volume_agrees"] == 1440 - len(skip)
        assert result["agg_kline"]["passes"] is passes
    fake = Fake()
    fake.files[name] = zipped(agg_csv(price="101.5"))  # above every high
    assert not one(fake, tmp_path / "price", "A")["agg_kline"]["passes"]


# ---- source B --------------------------------------------------------------------------


def test_a_clean_sample_day_of_source_b(tmp_path: Path) -> None:
    result = one(Fake(), tmp_path, "B")
    assert result["valid"] and result["gaps"] == {} and result["starts_known"]
    assert result["known_seconds"] == 86_400 and result["crossed_seconds"] == 0
    trades = result["trades"]
    assert trades["both_agree"] == trades["price_inside"] == 1440
    assert trades["stream"] == "single" and trades["count_agrees"] is None
    assert trades["not_market"] == 1440  # the vendor's "NA" rows carry no volume
    bands = result["bands"]
    assert bands["matched"] == 24 and bands["one_percent_agrees"]
    assert bands["far_missed_b_lower"] == bands["far_missed_other"] == []
    assert bands["differences"]["-5"] == {"0": 24}
    assert result["snapshot_levels"]["checkpoint bid"]["5"] == 24
    assert result["layout"]["price"] == "string"
    assert [line["type"] for line in manifest(tmp_path)][-2:] == ["orderbook", "trades"]
    assert len(manifest(tmp_path)[-2]["files"]) == 24
    assert raw_left(tmp_path) == []


def hour_name(hour: int, kind: str = "orderbook") -> str:
    return sources.vendor_name(kind, COIN, DAY, hour)


def test_crossed_seconds_and_duplicate_rows_are_counted(tmp_path: Path) -> None:
    fake = Fake()
    crossed = {"99": "10"}  # an ask below the best bid for one hour
    rows = book_hour(3, asks=crossed)
    fake.files[hour_name(3)] = parquet([*rows, rows[-1], rows[-1]], BOOK_TYPES)
    result = one(fake, tmp_path, "B")
    assert result["duplicate_rows"] == 2 and result["stale_updates"] == 0
    assert 3595 <= result["crossed_seconds"] <= 3600
    # 3,600 of 86,400 seconds and 2 rows of about 340: one limit missed, one not.
    assert result["reasons"] == ["CROSSED_BOOK"]


def test_crossed_and_duplicate_limits(tmp_path: Path) -> None:
    def day_of(**counts: int) -> list[str]:
        rebuilder = book.Rebuilder(0, lambda *_: None)
        state = jobs.BookDay(jobs.HourFiles("orderbook"), rebuilder, **counts)
        return state.summary()["reasons"]

    assert day_of(crossed_seconds=86) == []
    assert day_of(crossed_seconds=87) == ["CROSSED_BOOK"]
    assert day_of(rows=1000, duplicates=10) == []
    assert day_of(rows=1000, duplicates=11) == ["DUPLICATE_ROWS"]


def test_a_missing_hour_makes_the_day_missing(tmp_path: Path) -> None:
    fake = Fake()
    fake.files[hour_name(7)] = 404
    result = one(fake, tmp_path, "B")
    assert result["reasons"] == ["MISSING_FILE"] and result["missing_files"] == 1
    assert result["gaps"] == {"unexplained": 1}  # a checkpoint resumes at hour 8
    assert result["known_seconds"] == 86_400 - 3600
    assert manifest(tmp_path)[-2]["status"] == "1_HOURS_MISSING"


def test_bands_tell_a_near_miss_from_a_far_one(tmp_path: Path) -> None:
    def bands(root: str, sizes: Callable[[int, int], int]) -> dict[str, Any]:
        fake = Fake()
        stamps = list(range(30, 86_400, 3600))
        fake.files[sources.archive_name("bookDepth", COIN, DAY)] = zipped(
            depth_csv(stamps, sizes)
        )
        return one(fake, tmp_path / root, "B")["bands"]

    far = bands("far", lambda s, band: 10 * band if band < 4 else 100)
    assert far["one_percent_agrees"] and far["far_missed_b_lower"] == [-4, 4, -5, 5]
    near = bands("near", lambda s, band: 20 + band)
    assert not near["one_percent_agrees"]
    assert near["one_percent_missed_b_lower"] == [-1, 1]
    high = bands("high", lambda s, band: 10 if band < 5 else 10)
    assert set(high["far_missed_other"]) == {-5, -4, -3, -2, 2, 3, 4, 5}


def test_the_trade_streams_type_is_read_from_its_ids() -> None:
    official = jobs.Trades(agg_ids=(1, 100), raw_ids=(9001, 9300))
    assert jobs.stream_kind((9005, 9400), official) == "single"
    assert jobs.stream_kind((5, 50), official) == "aggregated"
    assert jobs.stream_kind((500, 600), official) == "unknown"
    assert jobs.stream_kind(None, official) == "unknown"


def test_an_unexpected_layout_stops_the_run(tmp_path: Path) -> None:
    types = {k: v for k, v in BOOK_TYPES.items() if k != "prev_final_update_id"}
    rows = [row[:7] + row[8:] for row in book_hour(0)]
    for content in (
        parquet(rows, types),
        parquet(book_hour(0, coin="ETHUSDT"), BOOK_TYPES),
        parquet([(r[0], r[1] * 1000, *r[2:]) for r in book_hour(0)], BOOK_TYPES),
        b"not parquet",
    ):
        fake = Fake()
        fake.files[hour_name(0)] = content
        with pytest.raises(rules.Step0Error):
            one(fake, tmp_path, "B")
        assert not jobs.result_path(tmp_path, "B", COIN, DAY).exists()
        assert raw_left(tmp_path) == []


@pytest.mark.parametrize(
    ("source", "name", "content"),
    [
        (
            "A",
            sources.archive_name("bookDepth", COIN, DAY),
            zipped("timestamp,percentage,depth,notional\nnot a time,1,1,1\n"),
        ),
        (
            "A",
            sources.archive_name("aggTrades", COIN, DAY),
            zipped("x,100,1,1,1,1,true\n"),
        ),
        (
            "B",
            sources.vendor_name("trades", COIN, DAY, 0),
            parquet([(1, 1, COIN, None, "1", "1", 1, False, "X")], TRADE_TYPES),
        ),
    ],
)
def test_malformed_values_stop_the_run_cleanly(
    source: str, name: str, content: bytes, tmp_path: Path
) -> None:
    fake = Fake()
    fake.files[name] = content
    with pytest.raises(rules.Step0Error, match="UNEXPECTED_LAYOUT"):
        one(fake, tmp_path, source)
    assert not jobs.result_path(tmp_path, source, COIN, DAY).exists()
    assert raw_left(tmp_path) == []


def test_zstd_wrapped_parquet_is_read(tmp_path: Path) -> None:
    path = tmp_path / "x.parquet"
    with pa.CompressedOutputStream(str(path), "zstd") as out:
        out.write(parquet(book_hour(0), BOOK_TYPES))
    assert path.read_bytes()[:4] != b"PAR1"
    table, layout = book.read_table(path, book.BOOK_COLUMNS)
    assert table.num_rows == len(book_hour(0)) and layout["side"] == "string"
    assert [p.name for p in tmp_path.iterdir()] == ["x.parquet"]


# ---- secrets, retries, the data folder ---------------------------------------------------


def assert_no_secret(text: str) -> None:
    for secret in (KEY, "api_key", "cryptohftdata.com/v1"):
        assert secret not in text


def test_the_vendor_key_and_url_are_never_shown(
    tmp_path: Path, caplog: pytest.LogCaptureFixture, monkeypatch: Any
) -> None:
    monkeypatch.setattr(logging.getLogger("httpx"), "disabled", False)
    caplog.set_level(logging.DEBUG)
    caplog.set_level(logging.DEBUG, logger="httpx")
    fake = Fake()
    one(fake, tmp_path, "B")
    vendor = [r for r in fake.requests if r.url.host == "api.cryptohftdata.com"]
    assert vendor and all(r.url.params["api_key"] == KEY for r in vendor)
    others = [r for r in fake.requests if r not in vendor]
    assert others and all(KEY not in str(r.url) for r in others)
    written = "".join(p.read_text("utf-8") for p in tmp_path.rglob("*") if p.is_file())
    assert_no_secret(caplog.text + written)
    assert not logging.getLogger("httpx").disabled


@pytest.mark.parametrize("failure", ["network", 403, 500])
def test_errors_hold_no_key_url_or_request(failure: Any, tmp_path: Path) -> None:
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        if failure == "network":
            raise httpx.ConnectError(f"failed {request.url}", request=request)
        return httpx.Response(failure, text=f"bad {KEY}")

    http = sources.Http(httpx.MockTransport(handler), lambda _: None)
    vendor = sources.Vendor(http, KEY)
    assert KEY not in repr(vendor)
    with pytest.raises(rules.Step0Error, match="DOWNLOAD_STOPPED") as caught:
        vendor.fetch(tmp_path, "orderbook", COIN, DAY, 0)
    assert_no_secret("".join(traceback.format_exception(caught.value)))
    assert caught.value.__context__ is None and caught.value.__cause__ is None
    assert len(calls) == (1 if failure == 403 else 4)
    with pytest.raises(rules.Step0Error, match="PROBE_STOPPED") as caught:
        vendor.has("orderbook", COIN, DAY, 0)
    assert_no_secret("".join(traceback.format_exception(caught.value)))


def test_a_throttled_request_waits_as_told(tmp_path: Path) -> None:
    waits: list[float] = []
    fake = Fake()
    fake.files[hour_name(0)] = [429, parquet(book_hour(0), BOOK_TYPES)]
    http = sources.Http(httpx.MockTransport(fake), waits.append)
    file = sources.Vendor(http).fetch(tmp_path, "orderbook", COIN, DAY, 0)
    assert file.status == "OK" and waits == [7.0]
    assert "api_key" not in str(fake.requests[0].url)  # keyless works


def test_keyless_requests_are_paced(tmp_path: Path) -> None:
    now, waits = [0.0], []
    http = sources.Http(httpx.MockTransport(Fake()), waits.append, clock=lambda: now[0])
    vendor = sources.open_vendor(http, tmp_path / ".env", {})
    vendor.symbols()
    vendor.symbols()
    assert waits == [sources.KEYLESS_PAUSE]
    keyed = sources.open_vendor(
        sources.Http(), tmp_path / ".env", {sources.KEY_ENV: KEY}
    )
    assert keyed.http.pause == 0 and keyed.key == KEY


def test_the_data_folder_must_be_set_and_is_the_only_place_written(
    tmp_path: Path, monkeypatch: Any
) -> None:
    env = tmp_path / ".env"
    with pytest.raises(rules.Step0Error, match="DATA_DIR_NOT_SET"):
        sources.data_dir(None, env, {})
    with pytest.raises(rules.Step0Error, match="DATA_DIR_NOT_ABSOLUTE"):
        sources.data_dir(Path("research-data"), env, {})
    chosen = tmp_path / "drive" / "orderflow"
    env.write_text(f"{sources.DATA_ENV}={chosen}\n", "utf-8")
    assert sources.data_dir(None, env, {}) == chosen
    other = tmp_path / "other"
    assert sources.data_dir(other, env, {}) == other
    elsewhere = tmp_path / "cwd"
    elsewhere.mkdir()
    monkeypatch.chdir(elsewhere)
    one(Fake(), chosen, "A")
    assert list(elsewhere.iterdir()) == [] and list(other.iterdir()) == []


def test_free_space_is_checked_before_each_day(tmp_path: Path) -> None:
    fake = Fake()
    blocked = context(fake, tmp_path)
    blocked.floor = 10**18
    with pytest.raises(rules.Step0Error, match="FREE_SPACE_FLOOR"):
        list(jobs.run_days(blocked, "A", COIN, [DAY]))
    assert fake.requests == []


def test_finished_days_are_not_downloaded_again(tmp_path: Path) -> None:
    fake = Fake()
    one(fake, tmp_path, "A")
    asked = len(fake.requests)
    later = DAY + timedelta(days=1)
    assert list(jobs.run_days(context(fake, tmp_path), "A", COIN, [DAY])) == []
    assert len(fake.requests) == asked
    with pytest.raises(rules.Step0Error):  # SYNTHETIC klines are for DAY only
        list(jobs.run_days(context(fake, tmp_path), "A", COIN, [DAY, later], 1))


# ---- our recorder ------------------------------------------------------------------------

REC_DAY = date(2026, 12, 10)
REC_START = jobs.day_start_ms(REC_DAY)


def recorder_archive(root: Path, bid: str = "100") -> Path:
    """One SYNTHETIC recorder day: a snapshot, then one update every 10 minutes."""

    def line(conn: str, stream: str, data: dict[str, Any]) -> str:
        return json.dumps({"conn": conn, "msg": {"stream": stream, "data": data}})

    bids = [[str(Decimal(bid) - i * Decimal("0.1")), "1"] for i in range(12)]
    asks = [[str(Decimal("100.1") + i * Decimal("0.1")), "1"] for i in range(12)]
    snapshot = {"lastUpdateId": 10, "bids": bids, "asks": asks}
    lines = [line("rest-snapshot", "btcusdt@depth", snapshot)]
    previous = 10
    moments = [REC_START + 600_000 * i for i in range(144)]
    for number, moment in enumerate([*moments, REC_START + book.DAY_MS + 5]):
        data = {
            "e": "depthUpdate",
            "s": COIN,
            "E": moment,
            "U": previous if number == 0 else previous + 1,
            "u": previous + 1,
            "pu": previous,
            "b": [],
            "a": [],
        }
        lines.append(line("usdm-public", "btcusdt@depth", data))
        previous += 1
    name = f"data/usdm/{REC_DAY}/usdm-20261210T00-0.jsonl.gz"
    path = root / name
    path.parent.mkdir(parents=True)
    path.write_bytes(gzip.compress("\n".join(lines).encode()))
    entry = {
        "file": name,
        "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
        "bytes": path.stat().st_size,
    }
    (root / "manifests").mkdir()
    (root / "manifests" / f"{REC_DAY}.jsonl").write_text(json.dumps(entry) + "\n")
    return root


def files_of(root: Path) -> dict[str, tuple[str, int]]:
    return {
        str(p.relative_to(root)): (
            hashlib.sha256(p.read_bytes()).hexdigest(),
            p.stat().st_mtime_ns,
        )
        for p in root.rglob("*")
        if p.is_file()
    }


# Job D against our recorder (matched at the same exchange update id since
# Clarification 3) is tested in test_orderflow0_clar3_516.py.


def test_best_prices_may_match_in_the_adjacent_second() -> None:
    def ours(bid: int) -> jobs.RecorderSecond:
        return jobs.RecorderSecond(bid, 200, None, 0, 1000, (1, 1))

    truth = jobs.GroundTruth({s: ours(100 + s) for s in range(10, 15)})
    for second in range(10, 15):  # one second late, and two seconds late at the end
        lag = 1 if second < 14 else 2
        truth.second(second, {100 + second - lag: 1}, {200: 1})
    summary = truth.summary()
    assert summary["matched_seconds"] == 5
    assert summary["best_equal"] == 3  # 13 and 14 have no equal neighbour


def test_only_recorder_days_that_pass_their_own_check_are_used(
    tmp_path: Path, monkeypatch: Any
) -> None:
    names = ["2026-12-09", *(f"2026-12-{n}" for n in range(10, 16))]
    monkeypatch.setattr(jobs, "archived_days", lambda root: names)

    def fake_manifest(folder: Path, day: str) -> tuple[Any, str | None]:
        if day == "2026-12-10":
            return None, "NO_SUMMARY"
        gaps = 3 if day == "2026-12-11" else 0
        item = {
            "market": "usdm",
            "symbol": COIN,
            "kind": "book",
            "snapshots_gap": gaps,
        }
        return {"files": [item]}, None

    monkeypatch.setattr(jobs.summaries, "read_verified_manifest", fake_manifest)
    days, refused = jobs.recorder_days(tmp_path, tmp_path, COIN)
    assert [d.day for d in days] == [12, 13, 14]
    assert refused == {"2026-12-10": "NO_SUMMARY", "2026-12-11": "SNAPSHOTS_GAP 3"}
    assert jobs.recorder_quality(tmp_path, "SOLUSDT", REC_DAY + timedelta(2)) == (
        "COIN_NOT_RECORDED"
    )


# ---- the report ----------------------------------------------------------------------------


def stored(root: Path, source: str, coin: str, day: date, **change: Any) -> None:
    """A SYNTHETIC clean result, with ``change`` applied."""
    sampled = day in rules.sample_days(coin)
    minutes = {"minutes": 1440, "price_inside": 1440}
    zero = {str(s * b): {"0": 10} for b in jobs.BANDS for s in (-1, 1)}
    base: dict[str, Any] = {
        "valid": True,
        "reasons": [],
        "backward_files": 0,
        "download_seconds": 1.0,
        "total_seconds": 2.0,
        "bytes": 1000,
        "code_commit": COMMIT,
    }
    if source == "A":
        base |= {
            "missing": False,
            "checksum_failures": 0,
            "depth": {
                "snapshots": 100,
                "sane": 100,
                "cumulative": 100,
                "spacing": {"30": 98, "60": 1},
            },
            "agg_kline": {**minutes, "volume_agrees": 1440, "passes": True}
            if sampled
            else None,
            "implied_price": {"snapshots": 100, "passed": 100},
            "implied_price_near": {"snapshots": 100, "passed": 99},
            "excluded_by_rule": rules.a_excluded(day),
        }
    elif source == "B":
        base |= {
            "missing_files": 0,
            "rows": 100,
            "duplicate_rows": 0,
            "known_seconds": 86_400,
            "crossed_seconds": 0,
            "starts_known": True,
            "gaps": {},
            "stale_updates": 0,
            "layout": {"price": "string"},
            "snapshot_levels": {"checkpoint bid": {"500": 24}},
            "snapshot_reach": {"checkpoint bid": {"12": 24}},
            "reach_mid": {"bid": {"600": 24}, "ask": {"600": 24}},
            "b2_valid_seconds": 86_400,
            "sampled": sampled,
            "trades": None,
            "bands": None,
            "bands_c1": None,
        }
        if sampled:
            base["trades"] = {
                **minutes,
                "buy_agrees": 1440,
                "sell_agrees": 1440,
                "both_agree": 1440,
                "stream": "single",
                "count_agrees": None,
                "missing_files": 0,
                "duplicate_rows": 0,
            }
            base["bands"] = bands_result(differences=zero)
            base["bands_c1"] = c1_result(differences=zero)
    else:
        sizes = ("top10 bid", "top10 ask", "band bid", "band ask")
        base |= {  # Clarification 3: matched at the same exchange update id
            "matched_by": "update_id",
            "best_compared": 1000,
            "best_equal": 1000,
            "differences": {name: {"0": 1000} for name in sizes},
        }
    base |= change
    sources.write_json(jobs.result_path(root, source, coin, day), base)


def bands_result(**change: Any) -> dict[str, Any]:
    return {
        "compared": True,
        "one_percent_agrees": True,
        "one_percent_missed_b_lower": [],
        "far_missed_b_lower": [],
        "far_missed_other": [],
        "differences": {},
        "b_lower": {},
    } | change


def c1_result(**change: Any) -> dict[str, Any]:
    """A SYNTHETIC comparable day under Clarification 1: every band compared."""
    every = {str(s * b): 10 for b in jobs.BANDS for s in (-1, 1)}
    return {
        "snapshots": 10,
        "timestamps": 10,
        "one_percent_comparable": 10,
        "day_counts": True,
        "one_percent_agrees": True,
        "one_percent_missed_b_lower": [],
        "far_missed_b_lower": [],
        "far_missed_other": [],
        "comparable": every,
        "skipped": {},
        "differences": {},
        "b_lower": {},
    } | change


@pytest.fixture
def small(monkeypatch: Any, tmp_path: Path) -> Path:
    """Ten-day windows, every coin covered, every result clean."""
    windows = {
        "calibration": (date(2025, 7, 1), date(2025, 7, 10)),
        "development": (date(2025, 7, 11), date(2025, 7, 20)),
        "sealed": (date(2025, 7, 21), date(2025, 8, 1)),
    }
    monkeypatch.setattr(rules, "windows", lambda source, coin: windows)
    listing = {"first": "2023-01-01", "last": "2026-11-30", "days": 1}
    entry = {"bookDepth": listing, "metrics": listing, "b_first_day": "2025-06-28"}
    sources.write_json(
        tmp_path / "coverage.json", {"coins": {coin: entry for coin in rules.COINS}}
    )
    for coin in rules.COINS:
        for source in ("A", "B"):
            for day in rules.window_days(source, coin):
                stored(tmp_path, source, coin, day)
    for coin in rules.RECORDER_COINS:
        for n in (12, 13, 14):
            stored(tmp_path, "D", coin, date(2026, 12, n))
    return tmp_path


def outcome(root: Path, source: str, coin: str = COIN) -> tuple[str, dict[str, str]]:
    entry = step0.build_report(root, COMMIT)["sources"][source][coin]
    return entry["outcome"], entry["labels"]


def test_a_clean_step_0_passes_both_sources(small: Path) -> None:
    report, path, digest = step0.write_report(small, COMMIT)
    assert report["complete"] and report["needs_review"] == []
    assert set(report["outcomes"]["A"].values()) == {"PASS"}
    assert set(report["outcomes"]["B"].values()) == {"PASS"}
    assert report["keeps_six_usable_coins"] == {"A": True, "B": True}
    assert hashlib.sha256(path.read_bytes()).hexdigest() == digest
    text = path.with_suffix(".md").read_text("utf-8")
    assert digest in text and "Cannot run as written" in text
    assert str(small) not in text + path.read_text("utf-8")
    facts = report["sources"]["A"][COIN]["bookdepth_facts"]["2025"]
    assert facts["spacing_seconds"]["median"] == "30"
    plan = report["projection"]  # 2 coins x 2 sources x 32 days x 2 s
    assert plan["steps_1_to_4_days"] == "0.00" and plan["over_limit"] is False
    assert report["provenance"]["one_commit"]


def test_the_posted_text_lists_excluded_days_and_source_bs_layout(small: Path) -> None:
    bad = {"valid": False, "reasons": ["MISSING_FILE"]}
    for day in (15, 16, 21):  # days source B reads under Clarification 2
        stored(small, "B", COIN, date(2025, 7, day), **bad)
    text = step0.to_markdown(step0.build_report(small, COMMIT), "0" * 64)
    row = "| B BTCUSDT | 3 | 2025-07-15 to 2025-07-16, 2025-07-21 | a) MISSING_FILE |"
    assert row in text
    assert "price string" in text  # the measured columns and types


def test_days_still_to_do_leave_the_report_incomplete(small: Path) -> None:
    jobs.result_path(small, "A", COIN, date(2025, 7, 2)).unlink()
    report = step0.build_report(small, COMMIT)
    assert report["outcomes"]["A"][COIN] == "INCOMPLETE" and not report["complete"]
    assert report["keeps_six_usable_coins"] is None


def test_invalid_days_move_the_window_label(small: Path) -> None:
    bad = {"valid": False, "reasons": ["BOOKDEPTH_SANITY"]}
    stored(small, "A", COIN, date(2025, 7, 2), **bad)
    assert outcome(small, "A")[0] == "LIMITED"  # 9 of 10 in one window
    stored(small, "A", COIN, date(2025, 7, 3), **bad)
    assert outcome(small, "A")[0] == "LIMITED"  # exactly 80%
    stored(small, "A", COIN, date(2025, 7, 4), **bad)
    assert outcome(small, "A")[0] == "FAIL"


def test_the_minute_level_kline_check_no_longer_makes_a_day_invalid(
    small: Path,
) -> None:
    # Clarification 3, 2: the minute-level check is withdrawn; its count is kept.
    check = {"minutes": 1440, "volume_agrees": 1, "price_inside": 1440, "passes": False}
    stored(small, "A", COIN, DAY, agg_kline=check)
    report = step0.build_report(small, COMMIT)["sources"]
    assert report["A"][COIN]["invalid_days"] == {}
    assert report["B"][COIN]["invalid_days"] == {}
    assert report["A"][COIN]["agg_kline"]["days_failed"] == 1
    assert report["A"][COIN]["agg_kline"]["minute_check_withdrawn"] is True


def test_the_one_percent_band_decides_for_source_a(small: Path) -> None:
    disagrees = bands_result(
        one_percent_agrees=False, one_percent_missed_b_lower=[-1, 1]
    )
    restated = c1_result(one_percent_agrees=False, one_percent_missed_b_lower=[-1, 1])
    stored(small, "B", COIN, DAY, bands=disagrees, bands_c1=restated)
    report = step0.build_report(small, COMMIT)["sources"]
    assert report["A"][COIN]["labels"]["c"] == "FAIL"  # 1 of 3 sampled days
    assert list(report["A"][COIN]["invalid_days"]) == ["2025-07-01"]
    assert report["B"][COIN]["invalid_days"] == {}
    assert report["B"][COIN]["cross_source"]["one_percent_disagrees_b_lower"] == 1
    # When B itself failed a) that day, the day is invalid for B only
    # (Clarification 1, 2d) and A keeps its label.
    stored(
        small,
        "B",
        COIN,
        DAY,
        bands=disagrees,
        bands_c1=restated,
        valid=False,
        reasons=["X"],
    )
    report = step0.build_report(small, COMMIT)["sources"]
    assert report["A"][COIN]["labels"]["c"] == "PASS"
    assert report["A"][COIN]["invalid_days"] == {}
    assert list(report["B"][COIN]["invalid_days"]) == ["2025-07-01"]


def test_far_bands_limit_or_stop_source_b(small: Path) -> None:
    stored(small, "B", COIN, DAY, bands_c1=c1_result(far_missed_b_lower=[-5]))
    assert outcome(small, "B")[1]["c"] == "LIMITED"
    # Clarification 3, 5: a far band missed with B the higher one sets no label.
    stored(small, "B", COIN, DAY, bands_c1=c1_result(far_missed_other=[5]))
    assert outcome(small, "B")[1]["c"] == "PASS"


def test_source_b_trades_label_and_undefined_results_stop(small: Path) -> None:
    base = json.loads(jobs.result_path(small, "B", COIN, DAY).read_text("utf-8"))
    for change, expected in (
        ({"both_agree": 1440 - 43}, "PASS"),  # 4,277 of 4,320: 99.005%
        ({"both_agree": 1440 - 44}, "LIMITED"),  # 98.98%
        ({"both_agree": 1440 - 216}, "FAIL"),  # exactly 95%
        ({"price_inside": 1440 - 4}, "PASS"),  # 99.907%
        ({"price_inside": 1440 - 5}, "STOP"),
        ({"stream": "unknown"}, "STOP"),
        ({"stream": "aggregated", "count_agrees": 1000}, "STOP"),
    ):
        stored(small, "B", COIN, DAY, trades={**base["trades"], **change})
        assert outcome(small, "B")[1]["b"] == expected, change


def test_ground_truth_labels_apply_to_every_coin(small: Path) -> None:
    def set_best(coin: str, equal: int) -> None:
        for n in (12, 13, 14):
            stored(small, "D", coin, date(2026, 12, n), best_equal=equal)

    set_best("ETHUSDT", 980)
    assert outcome(small, "B", "XAUUSDT")[1]["d"] == "LIMITED"
    set_best("ETHUSDT", 900)
    report = step0.build_report(small, COMMIT)
    assert not report["ground_truth"]["drops_source_b"]
    set_best("SOLUSDT", 900)
    report = step0.build_report(small, COMMIT)
    assert report["ground_truth"]["drops_source_b"]
    assert set(report["outcomes"]["B"].values()) == {"FAIL"}
    assert set(report["outcomes"]["A"].values()) == {"PASS"}


def test_too_few_recorder_days_stop_and_a_size_miss_limits(small: Path) -> None:
    wide = {"top10 bid": {"500": 1000}, "top10 ask": {"0": 1000}}
    wide |= {"band bid": {"0": 1000}, "band ask": {"0": 1000}}
    for n in (12, 13, 14):
        stored(small, "D", COIN, date(2026, 12, n), differences=wide)
    assert outcome(small, "B")[1]["d"] == "LIMITED"  # Clarification 3, 3
    truth = step0.build_report(small, COMMIT)["ground_truth"]["coins"][COIN]
    assert truth["reasons"] == ["sizes differ (LIMITED): top10 bid"]
    for n in (12, 13, 14):
        stored(small, "D", COIN, date(2026, 12, n))
    assert outcome(small, "B")[1]["d"] == "PASS"
    jobs.result_path(small, "D", COIN, date(2026, 12, 14)).unlink()
    assert outcome(small, "B")[1]["d"] == "STOP"


def test_a_backward_file_costs_its_day_and_uncovered_coins_are_dropped(
    small: Path,
) -> None:
    # Clarification 3, 1: the day is invalid for that coin and source; no stop.
    stored(small, "A", COIN, DAY, backward_files=1)
    assert outcome(small, "A")[0] == "LIMITED"  # 9 of 10 days in one window
    entry = step0.build_report(small, COMMIT)["sources"]
    assert entry["A"][COIN]["invalid_days"] == {"2025-07-01": rules.BACKWARD_DAY}
    assert entry["B"][COIN]["invalid_days"] == {}
    coverage = json.loads((small / "coverage.json").read_text("utf-8"))
    coverage["coins"]["XAUUSDT"]["b_first_day"] = None
    sources.write_json(small / "coverage.json", coverage)
    report = step0.build_report(small, COMMIT)
    assert report["outcomes"]["B"]["XAUUSDT"] == "NOT_COVERED"
    # Section 11 c) cannot be run for A without B.
    assert report["outcomes"]["A"]["XAUUSDT"] == "STOP"
    step0.to_markdown(report, "0" * 64)


# ---- command line -----------------------------------------------------------------------------


def command(monkeypatch: Any, fake: Fake, *argv: str) -> int:
    from trading_platform_api.research import __main__ as cli

    monkeypatch.chdir(REPO)
    monkeypatch.setattr(step0, "code_commit", lambda git: COMMIT)
    monkeypatch.setattr(sources.Http, "__init__", _http_init(fake))
    return step0.run_command(cli._parser().parse_args(["orderflow-step0", *argv]))


def _http_init(fake: Fake) -> Callable[..., None]:
    def init(self: Any, *args: Any, **kwargs: Any) -> None:
        self.transport = httpx.MockTransport(fake)
        self.sleep, self.clock = (lambda _: None), (lambda: 0.0)
        self.pause, self._last = 0.0, None

    return init


def test_licence_and_coverage_come_first(
    monkeypatch: Any, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    fake, data = Fake(), str(tmp_path / "data")
    env = ["--data", data, "--env-file", str(tmp_path / ".env")]
    assert command(monkeypatch, fake, "--stage", "coverage", *env) == 2
    assert "terms" in capsys.readouterr().err and fake.requests == []
    run = ["--stage", "run", "--source", "A", "--coins", COIN, *env]
    assert command(monkeypatch, fake, *run) == 2
    assert "NO_COVERAGE" in capsys.readouterr().err and fake.requests == []
    noon = "binance_futures/2025-06-{}/12/BTCUSDT_orderbook.parquet"
    fake.files = {noon.format(28): 404, noon.format(29): 404}
    licence = ["--licence-read", "SYNTHETIC: personal use, no redistribution"]
    assert command(monkeypatch, fake, "--stage", "coverage", *licence, *env) == 0
    document = json.loads((tmp_path / "data" / "coverage.json").read_text("utf-8"))
    assert document["coins"][COIN]["b_first_day"] == "2025-06-30"
    assert document["coins"][COIN]["bookDepth"]["first"] is not None
    assert document["coins"]["XAUUSDT"]["b_first_day"] is None
    assert document["source_b_licence"].startswith("SYNTHETIC")
    skipped = ["--stage", "run", "--source", "B", "--coins", "XAUUSDT", *env]
    assert command(monkeypatch, fake, *skipped) == 0
    assert "not covered, skipped" in capsys.readouterr().out
    assert command(monkeypatch, fake, *run[:-4], "--coins", "PEPEUSDT", *env) == 2


def test_the_recorder_archive_must_be_separate_from_the_data_folder(
    tmp_path: Path,
) -> None:
    with pytest.raises(rules.Step0Error, match="separate"):
        step0._separate(tmp_path, tmp_path / "recorder")
    with pytest.raises(rules.Step0Error, match="separate"):
        step0._separate(tmp_path / "recorder" / "x", tmp_path / "recorder")
    step0._separate(tmp_path / "a", tmp_path / "b")


def test_no_step_0_module_computes_an_outcome() -> None:
    for module in (step0, jobs, rules, book, sources):
        source = Path(module.__file__ or "").read_text("utf-8")
        for name in ("def pnl", "equity", "sharpe", "z_score", "bootstrap(", "/fapi/"):
            assert name not in source.lower(), (module.__name__, name)


# ---- Clarification 1 (2026-12-18): every file, book and recorder day SYNTHETIC ----


def test_clarification_1_constants_are_the_approved_ones_and_are_pinned(
    monkeypatch: Any,
) -> None:
    assert rules.C1_THRESHOLDS == {
        "implied_price_snapshots_min": "0.995",
        "day_comparable_timestamps_min": "0.50",
        "coin_comparable_days_min": "0.20",
        "b2_reach_both_sides": "0.0005",
        "recorder_day_comparable_timestamps_min": "0.50",
        "recorder_counted_days_min": "3",
        "recorder_disagree_days_max": "0.20",
    }
    assert rules.A_EXCLUDED == (date(2025, 4, 19), date(2025, 5, 19))
    assert len(rules.days(*rules.A_EXCLUDED)) == 31
    assert [rules.a_excluded(date(2025, m, d)) for m, d in ((4, 18), (4, 19), (5, 19), (5, 20))] == [
        False, True, True, False,
    ]  # fmt: skip
    assert rules.LIMITATION == "band depth not cross-checked against a second source"
    assert "December 2026" in rules.RECORDER_NOTE and "2024-2026" in rules.RECORDER_NOTE
    # The approved text above the clarification is byte for byte the old one.
    text = (REPO / rules.PREREG_PATH).read_bytes().replace(b"\r\n", b"\n")
    old = "12465a6a7281463cf10e44a3e1bb9871c2cab9091ed40689615044529ce7d839"  # pragma: allowlist secret
    assert hashlib.sha256(text[:21542]).hexdigest() == old
    assert b"# Clarification 1, 2026-12-18" in text[21542:]
    assert b"2g. The recorder as second source" in text[21542:]
    monkeypatch.chdir(REPO)
    monkeypatch.setitem(rules.C1_THRESHOLDS, "coin_comparable_days_min", "0.10")
    with pytest.raises(rules.Step0Error, match="Clarification 1"):
        rules.check_rules()
    monkeypatch.undo()
    monkeypatch.chdir(REPO)
    monkeypatch.setitem(rules.C1, "recorder_counted_days_min", Decimal(2))
    with pytest.raises(rules.Step0Error, match="Clarification 1"):
        rules.check_rules()


def test_implied_price_must_lie_inside_its_band() -> None:
    def inside(band: int, price: str, size: int = 7) -> bool:
        notional = int(Decimal(price) * size * S)
        return rules.implied_price_inside(band, size * S, notional, 100 * S, 101 * S)

    # Bid band -1 %: between low x 0.99 = 99 and the high, 101.
    assert inside(-1, "99") and not inside(-1, "98.99")
    assert inside(-1, "101") and not inside(-1, "101.01")
    assert inside(-5, "95") and not inside(-5, "94.99")
    # Ask band +1 %: between the low, 100, and high x 1.01 = 102.01.
    assert inside(1, "100") and not inside(1, "99.99")
    assert inside(1, "102.01") and not inside(1, "102.02")
    assert inside(5, "106.05") and not inside(5, "106.06")
    assert not rules.implied_price_inside(1, 0, 100 * S, 100 * S, 101 * S)
    # The 0.2 % band (in tenths of a percent): 99.8 to 101, and 100 to 101.202.
    near = rules.implied_price_inside_tenths
    assert near(-2, S, int(Decimal("99.8") * S), 100 * S, 101 * S)
    assert not near(-2, S, int(Decimal("99.79") * S), 100 * S, 101 * S)
    assert near(2, S, int(Decimal("101.202") * S), 100 * S, 101 * S)
    assert not near(2, S, int(Decimal("101.203") * S), 100 * S, 101 * S)
    assert rules.implied_price_passes(995, 1000)
    assert not rules.implied_price_passes(994, 1000)
    assert not rules.implied_price_passes(0, 0)


def test_a_day_needs_995_in_1000_snapshots_with_every_implied_price_inside(
    tmp_path: Path,
) -> None:
    def day_with(bad: int, root: Path, band: float = -1) -> dict[str, Any]:
        def price(second: int, at: float) -> str:  # the reported fault: far below
            return "82" if second < 30 * bad and at == band else "100.5"

        fake = Fake()
        stamps = list(range(0, 30 * 1000, 30))
        name = sources.archive_name("bookDepth", COIN, DAY)
        fake.files[name] = zipped(depth_csv(stamps, price=price))
        return one(fake, root, "A")

    clean = one(Fake(), tmp_path / "clean", "A")
    assert clean["implied_price"] == {"snapshots": 24, "passed": 24}
    assert clean["valid"] and clean["excluded_by_rule"] is False
    at_limit = day_with(5, tmp_path / "a")
    assert at_limit["valid"] and at_limit["implied_price"]["passed"] == 995
    over = day_with(6, tmp_path / "b")
    assert over["reasons"] == ["IMPLIED_PRICE"] and not over["valid"]
    assert over["depth"]["sane"] == 1000  # the sizes-only check does not see it
    assert day_with(6, tmp_path / "c", band=4)["reasons"] == ["IMPLIED_PRICE"]
    near = day_with(6, tmp_path / "d", band=0.2)
    # The 0.2 % band is reported and never judged: 6 of 1,000 bad, the day valid.
    assert near["valid"] and near["reasons"] == []
    assert near["implied_price"] == {"snapshots": 1000, "passed": 1000}
    assert near["implied_price_near"] == {"snapshots": 1000, "passed": 994}
    assert clean["implied_price_near"] == {"snapshots": 24, "passed": 24}
    assert over["implied_price_near"]["passed"] == 1000  # only the -1 % band was off
    missing = Fake()
    missing.files[sources.archive_name("klines", COIN, DAY)] = 404
    without = one(missing, tmp_path / "e", "A")
    assert without["implied_price"]["passed"] == 0  # no kline: no snapshot passes
    assert "IMPLIED_PRICE" in without["reasons"]


def test_reach_is_measured_from_the_mid_and_decides_what_is_comparable() -> None:
    levels = (("bid", 9950 * S, 1), ("bid", 9900 * S, 1), ("bid", 9000 * S, 0),
              ("ask", 10050 * S, 1), ("ask", 10200 * S, 1))  # fmt: skip
    reach = jobs.snapshot_reach(levels)
    assert reach == (9900 * S, 10200 * S, 20000 * S)  # a size of 0 is no level
    assert jobs.snapshot_reach(levels[:3]) is None
    # Mid 10,000: the bid side reaches exactly 1 %, the ask side 2 %.
    assert jobs.band_covered(reach, -1) and not jobs.band_covered(reach, -2)
    assert jobs.band_covered(reach, 2) and not jobs.band_covered(reach, 3)
    assert not jobs.band_covered(None, 1)
    assert rules.reach_steps(9900 * S, 20000 * S) == 100  # 1.00 %
    assert rules.reach_steps(10200 * S, 20000 * S) == 200
    short = (9900 * S + 1, 10200 * S, 20000 * S)  # a hair under 1 %
    assert not jobs.band_covered(short, -1)
    # B2: the snapshot must reach 0.05 % of the mid on both sides (9,995 / 10,005).
    assert jobs.b2_valid((9995 * S, 10005 * S, 20000 * S))
    assert not jobs.b2_valid((9995 * S + 1, 10005 * S, 20000 * S))
    assert not jobs.b2_valid((9995 * S, 10005 * S - 1, 20000 * S))
    assert not jobs.b2_valid(None)


# A book that reaches 0.74 % below its mid of 101.3525, and 4.02 % above it.
SHORT_BIDS = {"101.30": "10", "100.60": "10"}


def short_reach_day(root: Path, hours: int) -> dict[str, Any]:
    """Source B's first ``hours`` checkpoints do not reach 1 % on the bid side."""
    fake = Fake()
    for hour in range(hours):
        name = sources.vendor_name("orderbook", COIN, DAY, hour)
        fake.files[name] = parquet(book_hour(hour, bids=SHORT_BIDS), BOOK_TYPES)
    return one(fake, root, "B")


def test_only_bands_source_b_covers_are_compared(tmp_path: Path) -> None:
    result = one(Fake(), tmp_path / "full", "B")
    c1 = result["bands_c1"]
    # The synthetic book reaches 4.9 % a side: the 5 % bands are skipped.
    assert c1["timestamps"] == c1["one_percent_comparable"] == c1["snapshots"] == 24
    assert c1["comparable"] == {str(s * b): 24 for b in (1, 2, 3, 4) for s in (-1, 1)}
    assert c1["skipped"] == {"-5": 24, "5": 24}
    assert set(c1["differences"]) == set(c1["comparable"])
    assert c1["day_counts"] and c1["one_percent_agrees"]
    assert c1["far_missed_b_lower"] == c1["far_missed_other"] == []
    assert result["reach_mid"] == {"bid": {"490": 24}, "ask": {"490": 24}}
    assert result["b2_valid_seconds"] == result["known_seconds"] == 86_400
    assert result["bands"]["matched"] == 24  # the check as first written is kept

    short = short_reach_day(tmp_path / "short", 24)
    c1 = short["bands_c1"]
    assert c1["timestamps"] == 24 and c1["one_percent_comparable"] == 0
    assert c1["skipped"]["-1"] == 24 and c1["comparable"]["1"] == 24
    assert "-1" not in c1["comparable"] and "-1" not in c1["differences"]
    assert not c1["day_counts"] and not c1["one_percent_agrees"]
    # As first written, the same day would have been made invalid for source A.
    assert not short["bands"]["one_percent_agrees"]
    assert short["reach_mid"]["bid"] == {"74": 24}


def test_a_day_counts_with_half_of_its_timestamps_comparable(tmp_path: Path) -> None:
    half = short_reach_day(tmp_path / "half", 12)["bands_c1"]
    assert half["one_percent_comparable"] == 12 and half["day_counts"]
    assert half["skipped"]["-1"] == 12 and half["comparable"]["-1"] == 12
    assert half["one_percent_agrees"]  # judged on the 12 it could compare
    under = short_reach_day(tmp_path / "under", 13)["bands_c1"]
    assert under["one_percent_comparable"] == 11 and not under["day_counts"]
    assert rules.day_counts(1, 2) and not rules.day_counts(0, 0)
    assert rules.coin_comparable(1, 5) and not rules.coin_comparable(19, 100)


def not_comparable(root: Path, coin: str) -> None:
    for day in rules.sample_days(coin):
        skipped = c1_result(one_percent_comparable=0, day_counts=False, comparable={},
                            one_percent_agrees=False, skipped={"-1": 10, "1": 10})  # fmt: skip
        stored(root, "B", coin, day, bands_c1=skipped)


def recorder_result(root: Path, coin: str, n: int, **change: Any) -> None:
    """A SYNTHETIC counted, agreeing recorder day (job R)."""
    base = {
        "missing": False,
        "snapshots": 100,
        "recorder_known": 100,
        "one_percent_comparable": 100,
        "day_counts": True,
        "agrees": True,
        "comparable": {"-1": 100, "1": 100},
        "skipped": {"-1": 0, "1": 0},
        "differences": {"-1": {"0": 100}, "1": {"0": 100}},
        "a_lower": {"-1": 0, "1": 0},
        "recorder_reach": {"bid": {"150": 100}, "ask": {"140": 100}},
        "download_seconds": 1.0,
        "total_seconds": 2.0,
        "bytes": 10,
        "code_commit": COMMIT,
    } | change
    sources.write_json(jobs.result_path(root, "R", coin, date(2026, 12, n)), base)


def c1_of(root: Path, coin: str = COIN) -> tuple[dict[str, Any], dict[str, Any]]:
    report = step0.build_report(root, COMMIT)
    return report["sources"]["A"][coin], report["sources"]["B"][coin]["cross_source_c1"]


def test_a_not_comparable_coin_leaves_source_a_at_best_limited(small: Path) -> None:
    for coin in (COIN, "XRPUSDT"):
        not_comparable(small, coin)
    for coin in (COIN, "XRPUSDT"):  # a recorder coin without recorder days, and not one
        entry, c1 = c1_of(small, coin)
        assert c1["status"] == "NOT_COMPARABLE" and c1["second_source"] == "none"
        assert c1["comparable_days"] == 0 and c1["one_percent_disagrees"] == []
        assert entry["labels"]["c"] == entry["outcome"] == "LIMITED"
        assert entry["limitation"] == rules.LIMITATION
        assert entry["invalid_days"] == {}  # a not-comparable day is not invalid
    # Source B's own label: LIMITED (near-price only), never STOP or FAIL
    # (owner answer "pr761 reading 3: LIMITED").
    report = step0.build_report(small, COMMIT)
    for coin in (COIN, "XRPUSDT"):
        b_entry = report["sources"]["B"][coin]
        assert b_entry["labels"]["c"] == b_entry["outcome"] == "LIMITED"
        assert b_entry["cross_source_c1"]["limitation_b"] == rules.B_LIMITATION
    assert report["sources"]["B"]["SOLUSDT"]["cross_source_c1"]["limitation_b"] is None
    assert report["complete"] and report["needs_review"] == []
    assert report["usable_coins"] == {"A": 10, "B": 10}  # LIMITED excludes nothing
    # One comparable day in three (33 %, at least 20 %): the check runs on it.
    stored(small, "B", COIN, DAY)
    entry, c1 = c1_of(small)
    assert c1["status"] == "COMPARABLE" and c1["comparable_days"] == 1
    assert entry["labels"]["c"] == "PASS" and entry["limitation"] is None
    assert c1["label_b"] == "PASS" and c1["limitation_b"] is None
    # Clarification 3, 5: a far band missed with B the higher one is information.
    stored(small, "B", COIN, DAY, bands_c1=c1_result(far_missed_other=[5]))
    assert c1_of(small)[1]["label_b"] == "PASS"
    assert c1_of(small)[1]["far_band_missed_b_higher_days"] == ["2025-07-01"]


def test_the_recorder_corroborates_fails_or_cannot_run(small: Path) -> None:
    not_comparable(small, COIN)
    for n in (12, 13):
        recorder_result(small, COIN, n)
    entry, c1 = c1_of(small)
    assert entry["labels"]["c"] == "LIMITED" and c1["second_source"] == "none"  # 2 days
    recorder_result(small, COIN, 14)
    entry, c1 = c1_of(small)
    assert entry["labels"]["c"] == entry["outcome"] == "PASS"
    assert c1["second_source"] == "recorder" and c1["limitation"] is None
    assert c1["recorder_note"] == rules.RECORDER_NOTE
    recorder_result(small, COIN, 14, agrees=False)  # 1 of 3 counted days disagree
    entry, c1 = c1_of(small)
    assert entry["labels"]["c"] == entry["outcome"] == "FAIL"
    assert c1["second_source"] == "recorder"
    recorder_result(small, COIN, 14, day_counts=False, agrees=False)  # does not count
    assert c1_of(small)[0]["labels"]["c"] == "LIMITED"
    recorder_result(small, COIN, 14, missing=True)
    assert c1_of(small)[0]["labels"]["c"] == "LIMITED"
    assert rules.recorder_state(5, 1) == "CORROBORATED"  # exactly 20 % is not more
    assert rules.recorder_state(5, 2) == "FAILS"
    assert rules.recorder_state(2, 0) == "CANNOT_RUN"
    # Where source B can compare, the recorder is not used, even if it disagrees.
    for day in rules.sample_days(COIN):
        stored(small, "B", COIN, day)
    for n in (12, 13, 14):
        recorder_result(small, COIN, n, agrees=False)
    entry, c1 = c1_of(small)
    assert entry["labels"]["c"] == "PASS" and c1["second_source"] == "B"


def test_the_posted_text_states_the_recorder_days_beside_the_label(small: Path) -> None:
    not_comparable(small, COIN)
    not_comparable(small, "ETHUSDT")
    for n in (12, 13, 14):
        recorder_result(small, COIN, n)
    report, path, _ = step0.write_report(small, COMMIT)
    text = path.with_suffix(".md").read_text("utf-8")
    lines = text.splitlines()
    # Under the outcome table, beside source A's label:
    assert (
        f"- A BTCUSDT, check c) PASS: second source: the recorder. {rules.RECORDER_NOTE}"
        in lines
    )
    assert f"- A ETHUSDT, check c) LIMITED: {rules.LIMITATION}" in lines
    assert f"- B ETHUSDT, check c) LIMITED: {rules.B_LIMITATION}" in lines
    assert f"- B BTCUSDT, check c) LIMITED: {rules.B_LIMITATION}" in lines
    assert "## 10. Clarification 1 (2026-12-18)" in lines
    row = next(line for line in lines if line.startswith("| BTCUSDT | 6.00 / 6.00"))
    assert row.endswith(
        f"| NOT_COMPARABLE | recorder | PASS; {rules.RECORDER_NOTE}"
        f" | LIMITED; {rules.B_LIMITATION} |"
    )
    eth = next(line for line in lines if line.startswith("| ETHUSDT | 6.00 / 6.00"))
    assert eth.endswith(
        f"| NOT_COMPARABLE | none | LIMITED; {rules.LIMITATION}"
        f" | LIMITED; {rules.B_LIMITATION} |"
    )
    sol = next(line for line in lines if line.startswith("| SOLUSDT | 6.00 / 6.00"))
    assert sol.endswith(
        "| 3 of 3 | 0.000000 | 1.000000 | COMPARABLE | B | PASS | PASS |"
    )
    # The 0.2 % band's pass share stands beside the others, for information.
    assert "| BTCUSDT | 2025-07 | 31 | 0 | 3100 | 1.000000 | 3100 / 0.990000 |" in lines
    assert report["outcomes"]["B"]["ETHUSDT"] == "LIMITED"
    assert f"**{rules.RECORDER_NOTE}**" in text
    assert (
        "| BTCUSDT | CORROBORATED | 3 of 3: 2026-12-12, 2026-12-13, 2026-12-14"
        " (December 2026) | 0 | 1.50 / 1.50 | 1.40 / 1.40 | 1.000000 |"
    ) in text
    assert (
        "| ETHUSDT | CANNOT_RUN | 0 of 0: none (December 2026) | 0 | not measured |"
        in text
    )
    assert rules.C1_ANSWERS in text and "excluded by rule" in text
    assert report["clarification_1"]["thresholds"] == rules.C1_THRESHOLDS
    assert report["outcomes"]["A"]["ETHUSDT"] == "LIMITED"


def test_results_from_before_clarification_1_stop(small: Path) -> None:
    path = jobs.result_path(small, "B", COIN, DAY)
    old = json.loads(path.read_text("utf-8"))
    del old["bands_c1"]
    sources.write_json(path, old)
    entry, c1 = c1_of(small)
    assert entry["labels"]["c"] == "STOP" and c1["label_b"] == "STOP"
    assert c1["results_before_clarification_1"] == ["2025-07-01"]
    assert entry["labels"]["a"] == "PASS"
    path = jobs.result_path(small, "A", COIN, DAY + timedelta(days=1))
    old = json.loads(path.read_text("utf-8"))
    del old["implied_price"]  # the implied-price check was never run on this day
    sources.write_json(path, old)
    entry, _ = c1_of(small)
    assert entry["labels"]["a"] == "STOP"
    assert entry["results_before_clarification_1"] == ["2025-07-02"]


def test_the_excluded_days_are_in_no_window_for_source_a(
    small: Path, monkeypatch: Any
) -> None:
    b_windows = rules.windows("B", COIN)
    a_windows = {**b_windows, "development": (date(2025, 4, 10), date(2025, 5, 25))}
    monkeypatch.setattr(
        rules, "windows", lambda source, coin: a_windows if source == "A" else b_windows
    )
    for day in rules.days(date(2025, 4, 10), date(2025, 5, 25)):
        cluster = rules.a_excluded(day)
        stored(small, "A", COIN, day,
               implied_price={"snapshots": 100, "passed": 40 if cluster else 100},
               valid=not cluster, reasons=["IMPLIED_PRICE"] if cluster else [])  # fmt: skip
    report = step0.build_report(small, COMMIT)
    entry = report["sources"]["A"][COIN]
    assert entry["windows"]["development"] == {
        "days": 15,  # 46 less the 31 excluded
        "processed": 15,
        "valid": 15,
        "label": "PASS",
        "excluded_by_rule": 31,
    }
    assert entry["outcome"] == "PASS"
    excluded = {d: why for d, why in entry["invalid_days"].items() if "excluded" in why}
    assert (
        len(excluded) == 31
        and min(excluded) == "2025-04-19"
        and max(excluded) == "2025-05-19"
    )
    assert set(excluded.values()) == {rules.A_EXCLUDED_REASON}
    table = entry["implied_price"]
    assert table["excluded 2025-04-19 to 2025-05-19"] == {
        "days": 31, "days_failed": 31, "snapshots": 3100, "passed": 1240,
        "pass_share": "0.400000",
        "near_band_snapshots": 3100, "near_band_pass_share": "0.990000",
    }  # fmt: skip
    assert table["2025-04"]["days"] == 9 and table["2025-05"]["days"] == 6
    assert (
        table["2025-05"]["days_failed"] == 0
        and table["2025-05"]["pass_share"] == "1.000000"
    )
    assert (
        report["sources"]["B"][COIN]["windows"]["development"]["excluded_by_rule"] == 0
    )
    # Files without a 0.2 % band: nothing to report for it, and no label moves.
    for n in range(20, 26):
        none = None if n == 23 else {"snapshots": 0, "passed": 0}
        stored(small, "A", COIN, date(2025, 5, n), implied_price_near=none)
    entry = step0.build_report(small, COMMIT)["sources"]["A"][COIN]
    assert entry["implied_price"]["2025-05"]["near_band_snapshots"] == 0
    assert entry["implied_price"]["2025-05"]["near_band_pass_share"] is None
    assert entry["outcome"] == "PASS"
    assert report["clarification_1"]["a_excluded_days"] == 31


def band(
    sizes: tuple[int, int] = (10, 10), covered: tuple[bool, bool] = (True, True)
) -> Any:
    return jobs.RecorderBand((sizes[0] * S, sizes[1] * S), covered, (150, 140))


def test_bookdepth_against_the_recorder_where_its_book_reaches() -> None:
    depth = jobs.Depth()
    depth.at = {s: {-1: 10 * S, 1: 10 * S} for s in range(100)}
    agree = jobs.recorder_bands(depth, {s: band() for s in range(100)})
    assert agree["day_counts"] and agree["agrees"]
    assert agree["comparable"] == {-1: 100, 1: 100} and agree["skipped"] == {
        -1: 0,
        1: 0,
    }
    assert agree["recorder_reach"] == {"bid": {150: 100}, "ask": {140: 100}}
    # Half the timestamps reach on both sides: the day counts; one fewer, not.
    half = {s: band(covered=(s < 50, True)) for s in range(100)}
    counted = jobs.recorder_bands(depth, half)
    assert counted["one_percent_comparable"] == 50 and counted["day_counts"]
    assert counted["comparable"] == {-1: 50, 1: 100} and counted["skipped"][-1] == 50
    fewer = jobs.recorder_bands(
        depth, {s: band(covered=(s < 49, True)) for s in range(100)}
    )
    assert not fewer["day_counts"] and not fewer["agrees"]
    # A second the recorder does not know is skipped on both sides.
    known = jobs.recorder_bands(depth, {s: band() for s in range(50)})
    assert known["recorder_known"] == 50 and known["skipped"] == {-1: 50, 1: 50}
    assert known["day_counts"]
    # Agreement: median at most 2 %, at least 95 % within 10 % (the recorder is the reference).
    off = {
        s: band(sizes=(10, 11 if s < 6 else 10)) for s in range(100)
    }  # 6 are 9.1 % low
    assert jobs.recorder_bands(depth, off)["agrees"]
    far = {
        s: band(sizes=(10, 12 if s < 6 else 10)) for s in range(100)
    }  # 6 are 16.7 % low
    result = jobs.recorder_bands(depth, far)
    assert result["day_counts"] and not result["agrees"] and result["a_lower"][1] == 6
    assert not jobs.recorder_bands(jobs.Depth(), {})["day_counts"]


def test_job_r_reads_the_recorder_archive_only_and_asks_the_vendor_nothing(
    tmp_path: Path,
) -> None:
    archive = recorder_archive(tmp_path / "rec")
    before = files_of(archive)
    fake = Fake()
    stamps = list(range(30, 86_400, 3600))
    fake.files[sources.archive_name("bookDepth", COIN, REC_DAY)] = zipped(
        depth_csv(stamps, start=REC_START)
    )
    result = one(fake, tmp_path / "data", "R", REC_DAY, archive=archive)
    # The synthetic recorder book: mid 100.05, known from 98.9 to 101.2 (1.14 % a
    # side), ten levels of size 1 within 1 % a side; bookDepth says 10.
    assert result["snapshots"] == result["recorder_known"] == 24
    assert result["one_percent_comparable"] == 24 and result["day_counts"]
    assert result["agrees"] and result["differences"] == {
        "-1": {"0": 24},
        "1": {"0": 24},
    }
    assert result["recorder_reach"] == {"bid": {"114": 24}, "ask": {"114": 24}}
    assert files_of(archive) == before  # read-only
    assert {r.url.host for r in fake.requests} == {"data.binance.vision"}
    assert raw_left(tmp_path / "data") == []
    absent = Fake()
    absent.files[sources.archive_name("bookDepth", COIN, REC_DAY)] = 404
    none = one(absent, tmp_path / "none", "R", REC_DAY, archive=archive)
    assert none["missing"] and not none["day_counts"]


def test_recorder_days_are_read_in_order_until_three_count(
    tmp_path: Path, monkeypatch: Any, capsys: pytest.CaptureFixture[str]
) -> None:
    names = ["2026-12-09", *(f"2026-12-{n}" for n in range(10, 17))]
    monkeypatch.setattr(jobs, "archived_days", lambda root: names)
    item = {"market": "usdm", "symbol": COIN, "kind": "book", "snapshots_gap": 0}
    monkeypatch.setattr(
        jobs.summaries,
        "read_verified_manifest",
        lambda folder, day: (
            (None, "NO_SUMMARY") if day.endswith("-11") else ({"files": [item]}, None)
        ),
    )
    days, refused = jobs.recorder_days_c1(tmp_path, tmp_path, COIN)
    assert [d.day for d in days] == [10, 12, 13, 14, 15, 16]  # not capped at 3
    assert refused == {"2026-12-11": "NO_SUMMARY"}
    ran: list[int] = []

    def fake_run(
        context: Any, source: str, coin: str, chosen: list[date]
    ) -> Iterator[Any]:
        (day,) = chosen
        ran.append(day.day)
        result = {"day_counts": day.day != 12, "bytes": 1, "total_seconds": 0.1}
        sources.write_json(jobs.result_path(context.root, source, coin, day), result)
        yield day, result

    monkeypatch.setattr(jobs, "run_days", fake_run)
    context = jobs.Context(tmp_path / "data", sources.Http(), COMMIT, archive=tmp_path)
    assert step0.run_recorder_bands(context, tmp_path, COIN) == 3
    assert ran == [10, 12, 13, 14]  # the 12th does not count; the 15th is not read
    assert "counts: False" in capsys.readouterr().out


def test_source_r_needs_the_recorder_archive(
    monkeypatch: Any, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    data = tmp_path / "data"
    listing = {"first": "2023-01-01", "last": "2026-11-30", "days": 1}
    entry = {"bookDepth": listing, "metrics": listing, "b_first_day": "2025-06-28"}
    sources.write_json(
        data / "coverage.json", {"coins": {c: entry for c in rules.COINS}}
    )
    monkeypatch.delenv("RECORDER_RAW_ARCHIVE_DIR", raising=False)
    env = ["--data", str(data), "--env-file", str(tmp_path / ".env")]
    run = ["--stage", "run", "--source", "R", "--coins", COIN, *env]
    assert command(monkeypatch, Fake(), *run) == 2
    assert "recorder's raw archive" in capsys.readouterr().err
    inside = [*run, "--recorder-archive", str(data / "recorder")]
    (data / "recorder").mkdir()
    assert command(monkeypatch, Fake(), *inside) == 2
    assert "separate" in capsys.readouterr().err


# ---- bug fix: no file is deleted while it is still open (Windows, WinError 32) ----
#
# Windows refuses to delete an open file. pyarrow can keep a file it opened by
# path for a moment after its read returns (an intermittent race, a few in 200),
# so the tool reads through handles it closes itself. These tests give Linux the
# Windows rule: deleting a file that this process still holds open, or has
# mapped, raises. All files are SYNTHETIC.

OPEN_FILE_CHECK = Path("/proc/self/fd").is_dir()
REPEATS = 500  # the race (a few in 200) must not be able to pass by luck


def still_open(path: Path) -> int:
    """Open descriptors and memory maps this process has on ``path``."""
    target = str(path.resolve())
    count = 0
    for name in os.listdir("/proc/self/fd"):
        try:
            count += os.readlink(f"/proc/self/fd/{name}") == target
        except OSError:
            continue  # the descriptor used for the listing itself
    with open("/proc/self/maps", encoding="utf-8") as maps:
        count += sum(target in line for line in maps)
    return count


@pytest.fixture
def windows_delete(monkeypatch: Any) -> list[str]:
    """Deleting a file that is still open raises, as on Windows. Returns the
    names deleted, so a test can see the rule was exercised."""
    if not OPEN_FILE_CHECK:
        pytest.skip("needs /proc to see open files")
    real, deleted = Path.unlink, []

    def unlink(self: Path, missing_ok: bool = False) -> None:
        if self.exists():
            if still_open(self):
                raise PermissionError(
                    32, "SYNTHETIC WinError 32: still open", str(self)
                )
            deleted.append(self.name)
        real(self, missing_ok=missing_ok)

    monkeypatch.setattr(Path, "unlink", unlink)
    return deleted


def test_the_open_file_check_sees_a_handle_and_a_memory_map(
    tmp_path: Path, windows_delete: list[str]
) -> None:
    path = tmp_path / "held.bin"
    path.write_bytes(b"x" * 4096)
    with path.open("rb") as handle:
        assert still_open(path) == 1
        with pytest.raises(PermissionError, match="still open"):
            path.unlink()
        mapped = mmap.mmap(handle.fileno(), 0, access=mmap.ACCESS_READ)
    assert still_open(path) >= 1  # our handle is closed; the map still holds it
    with pytest.raises(PermissionError):
        path.unlink()
    mapped.close()
    path.unlink()
    assert windows_delete == ["held.bin"] and not path.exists()


@pytest.mark.parametrize("wrapped", [True, False])
def test_no_parquet_file_is_still_open_when_it_is_deleted(
    wrapped: bool, tmp_path: Path, windows_delete: list[str]
) -> None:
    """Both places: the decompressed ``.plain`` copy that ``read_table`` deletes,
    and the vendor's own file that the caller deletes straight after the read."""
    raw = parquet(book_hour(0), BOOK_TYPES)
    data = pa.compress(raw, codec="zstd", asbytes=True) if wrapped else raw
    assert (data[:4] == b"PAR1") is not wrapped
    for number in range(REPEATS):
        path = tmp_path / f"hour-{number}.parquet"
        path.write_bytes(data)
        table, layout = book.read_table(path, book.BOOK_COLUMNS)
        assert still_open(path) == 0
        path.unlink()  # what run_book and vendor_trades do next
        assert table.num_rows == len(book_hour(0)) and layout["price"] == "string"
    expected = REPEATS * (2 if wrapped else 1)  # the .plain copies too
    assert len(windows_delete) == expected and list(tmp_path.iterdir()) == []


@pytest.mark.parametrize("wrapped", [True, False])
def test_parquet_is_read_only_through_handles_the_tool_closes(
    wrapped: bool, tmp_path: Path, monkeypatch: Any
) -> None:
    """Not a matter of timing: pyarrow is never given a path to open itself."""
    given: list[Any] = []
    real = pq.ParquetFile

    def spy(source: Any, *args: Any, **kwargs: Any) -> Any:
        given.append(source)
        return real(source, *args, **kwargs)

    def refuse(*args: Any, **kwargs: Any) -> Any:
        raise AssertionError("pyarrow was asked to open the file by its path")

    monkeypatch.setattr(pq, "ParquetFile", spy)
    for name in ("read_table", "read_schema"):
        monkeypatch.setattr(pq, name, refuse)
    monkeypatch.setattr(pa, "input_stream", refuse)
    raw = parquet(book_hour(0), BOOK_TYPES)
    path = tmp_path / "hour.parquet"
    path.write_bytes(pa.compress(raw, codec="zstd", asbytes=True) if wrapped else raw)
    table, _ = book.read_table(path, book.BOOK_COLUMNS)
    assert table.num_rows == len(book_hour(0))
    assert len(given) == 1 and not isinstance(given[0], str | Path)
    assert given[0].closed  # our own handle, closed when read_table returned
    assert [p.name for p in tmp_path.iterdir()] == ["hour.parquet"]


def test_a_refused_file_is_closed_before_it_is_deleted(
    tmp_path: Path, windows_delete: list[str]
) -> None:
    for number in range(REPEATS // 10):
        lacking = tmp_path / f"lacking-{number}.parquet"
        trades = parquet(trade_hour(0), TRADE_TYPES)
        lacking.write_bytes(pa.compress(trades, codec="zstd", asbytes=True))
        with pytest.raises(rules.Step0Error, match="UNEXPECTED_LAYOUT"):
            book.read_table(lacking, book.BOOK_COLUMNS)  # trade columns, not book
        lacking.unlink()
        broken = tmp_path / f"broken-{number}.parquet"
        broken.write_bytes(b"PAR1 not a parquet file")
        with pytest.raises(rules.Step0Error, match="unreadable"):
            book.read_table(broken, book.BOOK_COLUMNS)
        broken.unlink()
    assert list(tmp_path.iterdir()) == []


def test_whole_days_of_both_sources_delete_only_closed_files(
    tmp_path: Path, windows_delete: list[str]
) -> None:
    b_day = one(Fake(), tmp_path / "b", "B")  # 24 book and 24 trade files, 3 zips
    assert b_day["valid"] and b_day["trades"]["missing_files"] == 0
    assert one(Fake(), tmp_path / "a", "A")["valid"]
    assert sum(name.endswith(".parquet") for name in windows_delete) == 48
    assert sum(name.endswith(".zip") for name in windows_delete) == 6
    assert raw_left(tmp_path / "a") == raw_left(tmp_path / "b") == []
    # A zip whose reader stops mid-file is closed before it is deleted too.
    fake = Fake()
    name = sources.archive_name("bookDepth", COIN, DAY)
    fake.files[name] = zipped("timestamp,percentage,depth\n2025-07-01 00:00:30,1,2\n")
    with pytest.raises(rules.Step0Error, match="expected 4 columns"):
        one(fake, tmp_path / "bad", "A")
    assert name in windows_delete and raw_left(tmp_path / "bad") == []


def test_a_temporary_folder_that_cannot_be_deleted_stops_the_run(
    tmp_path: Path, monkeypatch: Any
) -> None:
    monkeypatch.setattr(jobs.shutil, "rmtree", lambda path, ignore_errors=False: None)
    with pytest.raises(rules.Step0Error, match="TEMP_NOT_DELETED"):
        one(Fake(), tmp_path, "A")
    assert not jobs.result_path(tmp_path, "A", COIN, DAY).exists()  # no result kept


# ---- Clarification 2 (2026-12-18): source B's check a) on a dated sample (SYNTHETIC) ----

OLD_TEXT_SHA256 = "b0d76f988682118e873f40da96e08cfc472c17e30eaa16a0d3d6b249057ede5e"  # pragma: allowlist secret


def test_the_sample_rule_is_the_approved_one_and_is_pinned(monkeypatch: Any) -> None:
    assert rules.C2_CONSTANTS == {
        "b_sample_first_day": "2025-07-01",
        "b_sample_every_days": "5",
    }
    assert (rules.B_SAMPLE_FIRST, rules.B_SAMPLE_EVERY) == (date(2025, 7, 1), 5)
    picked = [
        d
        for d in rules.days(date(2025, 6, 26), date(2025, 7, 16))
        if rules.in_b_sample(d)
    ]
    assert [d.isoformat() for d in picked] == [
        "2025-07-01", "2025-07-06", "2025-07-11", "2025-07-16",
    ]  # fmt: skip
    assert not rules.in_b_sample(date(2025, 6, 26))  # nothing before the first day
    # The earlier text is byte for byte what was pinned before; only an appendix is new.
    text = (REPO / rules.PREREG_PATH).read_bytes().replace(b"\r\n", b"\n")
    assert hashlib.sha256(text[:30367]).hexdigest() == OLD_TEXT_SHA256
    assert hashlib.sha256(text).hexdigest() == rules.PREREG_SHA256 != OLD_TEXT_SHA256
    added = text[30367:]
    assert b"# Clarification 2, 2026-12-18" in added and b"every 5th" in added
    assert b"A FAIL is final" in added and b"PASS and LIMITED are provisional" in added
    for name, value in (
        ("b_sample_every_days", "7"),
        ("b_sample_first_day", "2025-07-02"),
    ):
        monkeypatch.chdir(REPO)
        monkeypatch.setitem(rules.C2_CONSTANTS, name, value)
        with pytest.raises(rules.Step0Error, match="SAMPLE_RULE_CHANGED"):
            rules.check_rules()
        monkeypatch.undo()
    monkeypatch.chdir(REPO)
    monkeypatch.setattr(rules, "B_SAMPLE_EVERY", 7)  # the code, not the pinned text
    with pytest.raises(rules.Step0Error, match="SAMPLE_RULE_CHANGED"):
        rules.check_rules()
    monkeypatch.undo()
    monkeypatch.chdir(REPO)
    rules.check_rules()


def test_the_sample_is_104_days_a_coin_and_covers_every_weekday() -> None:
    sample = rules.b_sample_days(COIN)
    per_window = [
        sum(first <= day <= last for day in sample)
        for first, last in rules.windows("B", COIN).values()
    ]
    assert per_window == [19, 36, 49] and len(sample) == 104  # as the text states
    weekdays = [sum(day.weekday() == n for day in sample) for n in range(7)]
    # Monday first. Every weekday is covered evenly; the short one is Thursday
    # (the approved text says "14 Fridays": the rule is what is pinned, not that note).
    assert weekdays == [15, 15, 15, 14, 15, 15, 15]
    assert len(rules.window_days("A", COIN)) == 974  # source A: every day, as approved
    assert all((b - a).days == 5 for a, b in zip(sample, sample[1:], strict=False))
    assert {
        rules.b_sample_days(coin)[0] for coin in rules.COINS if coin != "XAUUSDT"
    } == {date(2025, 7, 1)}
    # XAUUSDT: the same dates, inside its own later windows.
    gold = rules.b_sample_days("XAUUSDT")
    assert gold and set(gold) <= set(rules.window_days("B", "XAUUSDT"))
    assert all(rules.in_b_sample(day) for day in gold) and gold[0] == date(2026, 1, 7)
    # Checks b) and c) keep their days, and they are read as well (1c).
    assert len(rules.sample_days(COIN)) == 34
    run = rules.b_run_days(COIN)
    assert set(run) == set(sample) | set(rules.sample_days(COIN)) and run == sorted(run)
    assert len(run) == 104 + 34 - len(set(sample) & set(rules.sample_days(COIN)))


def test_source_a_is_untouched_by_clarification_2(small: Path) -> None:
    assert rules.THRESHOLDS_SHA256.startswith("0a4bd31b")
    assert rules.C1_THRESHOLDS_SHA256.startswith("d74ef369")
    entry = step0.build_report(small, COMMIT)["sources"]["A"][COIN]
    assert entry["windows"]["calibration"] == {
        "days": 10, "processed": 10, "valid": 10, "label": "PASS", "excluded_by_rule": 0,
    }  # fmt: skip
    assert "provisional" not in entry and entry["outcome"] == "PASS"
    stored(
        small, "A", COIN, date(2025, 7, 3), valid=False, reasons=["X"]
    )  # not a 5th day
    assert outcome(small, "A")[0] == "LIMITED"  # every source A day still counts


def b_results(days: list[date]) -> dict[date, dict[str, Any]]:
    return {day: {} for day in days}


def test_the_window_label_comes_from_the_sample_days(monkeypatch: Any) -> None:
    windows = {
        "calibration": (date(2025, 7, 1), date(2025, 8, 19))
    }  # 50 days, 10 sampled
    monkeypatch.setattr(rules, "windows", lambda source, coin: windows)
    sample = rules.b_sample_days(COIN)
    every = rules.window_days("B", COIN)
    assert len(sample) == 10 and len(every) == 50

    def row(done: list[date], invalid: list[date]) -> dict[str, Any]:
        table, _ = step0.window_table(
            "B", COIN, b_results(done), dict.fromkeys(invalid, "x")
        )
        return table["calibration"]

    clean = row(sample, [])
    assert clean == {
        "days": 10, "processed": 10, "valid": 10, "label": "PASS", "excluded_by_rule": 0,
        "window_days": 50, "provisional": True,
    }  # fmt: skip
    limited = row(sample, sample[:1])  # 9 of 10
    assert (limited["label"], limited["provisional"]) == ("LIMITED", True)
    assert row(sample, sample[:2])["label"] == "LIMITED"  # exactly 80 %
    failed = row(sample, sample[:3])  # 7 of 10
    assert (failed["label"], failed["provisional"]) == (
        "FAIL",
        False,
    )  # a FAIL is final
    short = row(sample[:-1], [])
    assert (short["label"], short["provisional"]) == ("INCOMPLETE", False)
    # Days outside the sample change nothing: done or not, valid or not.
    others = [day for day in every if day not in sample]
    assert row(every, others) == clean and row(sample + others[:7], others[:7]) == clean
    assert rules.is_provisional("PASS") and rules.is_provisional("LIMITED")
    assert not any(
        rules.is_provisional(x) for x in ("FAIL", "STOP", "INCOMPLETE", "DROPPED")
    )


def test_the_report_marks_source_b_provisional_with_its_sample_size(
    small: Path,
) -> None:
    report, path, _ = step0.write_report(small, COMMIT)
    entry = report["sources"]["B"][COIN]
    assert entry["outcome"] == "PASS" and entry["provisional"] is True
    sizes = {
        name: (w["days"], w["window_days"]) for name, w in entry["windows"].items()
    }
    assert sizes == {"calibration": (2, 10), "development": (2, 10), "sealed": (3, 12)}
    assert entry["sample_days"] == 7 and all(
        w["provisional"] for w in entry["windows"].values()
    )
    assert report["clarification_2"]["constants"] == rules.C2_CONSTANTS
    lines = path.with_suffix(".md").read_text("utf-8").splitlines()
    assert any(
        line.startswith(
            "| BTCUSDT | PASS | a:PASS c:PASS | PASS, provisional (sample) |"
        )
        for line in lines
    )
    assert (
        "| B BTCUSDT | calibration | 2 sampled of 10 | 2 | 2 | PASS, provisional (sample) |"
        in lines
    )
    assert (
        "| B BTCUSDT | sealed | 3 sampled of 12 | 3 | 3 | PASS, provisional (sample) |"
        in lines
    )
    assert (
        "| A BTCUSDT | calibration | 10 | 10 | 10 | PASS |" in lines
    )  # source A as before
    assert f"Source B: {rules.C2_NOTE}" in lines
    assert "## 11. Clarification 2 (2026-12-18)" in lines
    assert (
        "| BTCUSDT | 2 / 2 / 2 | 2 / 2 / 2 | 3 / 3 / 3 | 7 | PASS, provisional (sample)"
        " | PASS, provisional (sample) | 23 (2025-07-02 to 2025-07-30) |"
    ) in lines
    # A FAIL is final: one of calibration's two sample days invalid is 50 %.
    stored(small, "B", COIN, date(2025, 7, 6), valid=False, reasons=["MISSING_FILE"])
    report, path, _ = step0.write_report(small, COMMIT)
    entry = report["sources"]["B"][COIN]
    assert (
        entry["outcome"] == entry["labels"]["a"] == "FAIL"
        and entry["provisional"] is False
    )
    assert entry["windows"]["calibration"]["provisional"] is False
    assert entry["windows"]["sealed"]["provisional"] is True
    lines = path.with_suffix(".md").read_text("utf-8").splitlines()
    assert any(
        line.startswith("| BTCUSDT | PASS | a:PASS c:PASS | FAIL | a:FAIL ")
        for line in lines
    )
    assert "| B BTCUSDT | calibration | 2 sampled of 10 | 2 | 1 | FAIL |" in lines
    assert report["usable_coins"] == {
        "A": 10,
        "B": 9,
    }  # dropped for source B, as approved


def test_resume_keeps_finished_days_and_uses_only_sample_days(small: Path) -> None:
    clean = step0.build_report(small, COMMIT)["sources"]["B"][COIN]
    assert clean["other_days_done"] == 23  # 32 days done, 9 of them read under the rule
    # Days finished before the restart that the rule does not read: used for nothing.
    for n in (2, 3, 4, 5, 7):
        stored(small, "B", COIN, date(2025, 7, n), valid=False, reasons=["MISSING_FILE"],
               backward_files=1, missing_files=24)  # fmt: skip
    entry = step0.build_report(small, COMMIT)["sources"]["B"][COIN]
    assert entry["outcome"] == "PASS" and entry["labels"] == clean["labels"]
    assert entry["invalid_days"] == {} and entry["backward_files"] == 0
    assert entry["hours_missing"] == 0 and entry["windows"] == clean["windows"]
    assert entry["other_days_done"] == 23
    assert entry["other_days_done_range"] == ["2025-07-02", "2025-07-30"]
    # A finished sample day is kept and counted.
    stored(small, "B", COIN, date(2025, 7, 11), valid=False, reasons=["MISSING_FILE"])
    entry = step0.build_report(small, COMMIT)["sources"]["B"][COIN]
    assert entry["labels"]["a"] == "FAIL" and list(entry["invalid_days"]) == [
        "2025-07-11"
    ]
    stored(small, "B", COIN, date(2025, 7, 11))
    # The 15th is read for b) and c): invalid, it is listed but is no sample day for a).
    stored(small, "B", COIN, date(2025, 7, 15), valid=False, reasons=["MISSING_FILE"])
    entry = step0.build_report(small, COMMIT)["sources"]["B"][COIN]
    assert entry["labels"]["a"] == "PASS" and list(entry["invalid_days"]) == [
        "2025-07-15"
    ]
    stored(small, "B", COIN, date(2025, 7, 15))
    # Days the rule does not read need not exist at all; a sample day must.
    for n in (2, 3, 8, 9, 12):
        jobs.result_path(small, "B", COIN, date(2025, 7, n)).unlink()
    report = step0.build_report(small, COMMIT)
    assert report["complete"] and report["sources"]["B"][COIN]["other_days_done"] == 18
    jobs.result_path(small, "B", COIN, date(2025, 7, 26)).unlink()
    report = step0.build_report(small, COMMIT)
    assert report["sources"]["B"][COIN]["labels"]["a"] == "INCOMPLETE"
    # Clarification 3, 6: source B is dropped from the study, so its open label
    # is listed and no longer holds the report back.
    assert report["needs_review"] == []
    held = report["clarification_3"]["source_b_open_labels_not_holding_the_report"]
    assert held == ["B BTCUSDT"]


def test_the_report_states_the_code_commit_of_each_source(small: Path) -> None:
    newer = "b" * 40  # source B restarted on a later commit; source A kept running
    for day in rules.b_run_days(COIN):
        stored(small, "B", COIN, day, code_commit=newer)
    report = step0.build_report(small, newer)
    proof = report["provenance"]
    assert proof["commits_by_source"] == {
        "A": [COMMIT], "B": [COMMIT, newer], "D": [COMMIT], "R": [],
    }  # fmt: skip
    assert proof["one_commit"] is False
    text = step0.to_markdown(report, "0" * 64)
    assert (
        f"by source: A `{COMMIT}`; B `{COMMIT}`, `{newer}`; D `{COMMIT}`; R none"
        in text
    )


def test_the_run_stage_reads_only_source_bs_sample_and_check_days(
    monkeypatch: Any, tmp_path: Path
) -> None:
    data = tmp_path / "data"
    listing = {"first": "2023-01-01", "last": "2026-11-30", "days": 1}
    entry = {"bookDepth": listing, "metrics": listing, "b_first_day": "2025-06-28"}
    sources.write_json(
        data / "coverage.json", {"coins": {c: entry for c in rules.COINS}}
    )
    asked: dict[str, list[date]] = {}

    def fake_run(
        context: Any, source: str, coin: str, days: list[date], limit: Any = None
    ) -> Iterator[Any]:
        asked[source] = list(days)
        return iter(())

    monkeypatch.setattr(jobs, "run_days", fake_run)
    env = ["--data", str(data), "--env-file", str(tmp_path / ".env"), "--coins", COIN]
    for source in ("A", "B"):
        assert (
            command(monkeypatch, Fake(), "--stage", "run", "--source", source, *env)
            == 0
        )
    assert asked["B"] == rules.b_run_days(COIN) and len(asked["B"]) == 132
    assert asked["A"] == rules.window_days("A", COIN) and len(asked["A"]) == 974


# ---- worker -> coin assignment: workload only (SYNTHETIC) ----------------------------

CUSTOM_PAIRS = (
    "XAUUSDT+BTCUSDT,ETHUSDT,SOLUSDT+BNBUSDT+XRPUSDT,DOGEUSDT+ADAUSDT,LINKUSDT+AVAXUSDT"
)


def test_assignments_step_0_keeps_its_pairs_and_later_steps_are_balanced() -> None:
    old = (("BTCUSDT", "ETHUSDT"), ("SOLUSDT", "BNBUSDT"), ("XRPUSDT", "DOGEUSDT"),
           ("ADAUSDT", "LINKUSDT"), ("AVAXUSDT", "XAUUSDT"))  # fmt: skip
    assert tuple(map(tuple, rules.default_pairs(0))) == old  # unchanged: resume-safe
    assert rules.worker_pairs(None) == rules.worker_pairs("step0") == rules.STEP0_PAIRS
    balanced = (("BTCUSDT", "AVAXUSDT"), ("ETHUSDT", "XAUUSDT"), ("SOLUSDT", "DOGEUSDT"),
                ("BNBUSDT", "ADAUSDT"), ("XRPUSDT", "LINKUSDT"))  # fmt: skip
    for step in (1, 2, 3, 4):
        assert rules.default_pairs(step) == balanced
    assert (
        rules.worker_pairs("balanced") == rules.worker_pairs(None, step=1) == balanced
    )
    assert not any({"BTCUSDT", "ETHUSDT"} <= set(pair) for pair in balanced)
    custom = rules.worker_pairs(CUSTOM_PAIRS.lower())
    assert custom[0] == ("XAUUSDT", "BTCUSDT") and custom[1] == ("ETHUSDT",)
    for pairs in (old, balanced, custom):  # every coin exactly once: no shared coin
        assert sorted(c for pair in pairs for c in pair) == sorted(rules.COINS)
    for bad in (
        "BTCUSDT+ETHUSDT",  # not five workers
        CUSTOM_PAIRS.replace("LINKUSDT+AVAXUSDT", "LINKUSDT"),  # a coin left out
        CUSTOM_PAIRS.replace("ETHUSDT,", "ETHUSDT+BTCUSDT,"),  # a coin twice
        CUSTOM_PAIRS.replace("XAUUSDT", "PEPEUSDT"),  # not a study coin
        CUSTOM_PAIRS + ",",  # an empty worker
    ):
        with pytest.raises(rules.Step0Error, match="every study coin exactly once"):
            rules.worker_pairs(bad)


def test_every_assignment_reads_the_same_days_for_every_coin(
    monkeypatch: Any, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    data = tmp_path / "data"
    listing = {"first": "2023-01-01", "last": "2026-11-30", "days": 1}
    entry = {"bookDepth": listing, "metrics": listing, "b_first_day": "2025-06-28"}
    sources.write_json(
        data / "coverage.json", {"coins": {c: entry for c in rules.COINS}}
    )
    asked: dict[tuple[str, str], list[date]] = {}
    by_worker: list[str] = []

    def fake_run(
        context: Any, source: str, coin: str, days: list[date], limit: Any = None
    ) -> Iterator[Any]:
        assert (source, coin) not in asked  # no coin is read by two workers
        asked[source, coin] = list(days)
        by_worker.append(coin)
        return iter(())

    monkeypatch.setattr(jobs, "run_days", fake_run)
    env = ["--data", str(data), "--env-file", str(tmp_path / ".env")]
    seen: dict[str, dict[tuple[str, str], list[date]]] = {}
    for name, extra in (
        ("default", []),
        ("balanced", ["--pairs", "balanced"]),
        ("custom", ["--pairs", CUSTOM_PAIRS]),
    ):
        asked.clear()
        for source in ("A", "B"):
            for worker in range(1, 6):
                run = ["--stage", "run", "--source", source, "--worker", str(worker)]
                assert command(monkeypatch, Fake(), *run, *extra, *env) == 0
        seen[name] = dict(asked)
        if name == "balanced":
            assert by_worker[-10:] == [c for pair in rules.BALANCED_PAIRS for c in pair]
    assert seen["default"] == seen["balanced"] == seen["custom"]
    assert len(seen["default"]) == 20  # ten coins, two sources
    assert seen["default"]["B", COIN] == rules.b_run_days(COIN)
    assert seen["default"]["A", "XAUUSDT"] == rules.window_days("A", "XAUUSDT")
    capsys.readouterr()
    only = [
        "--stage",
        "run",
        "--source",
        "A",
        "--coins",
        COIN,
        "--pairs",
        "balanced",
        *env,
    ]
    assert command(monkeypatch, Fake(), *only) == 2
    assert "only used with --worker" in capsys.readouterr().err
    bad = [
        "--stage",
        "run",
        "--source",
        "A",
        "--worker",
        "1",
        "--pairs",
        "BTCUSDT",
        *env,
    ]
    assert command(monkeypatch, Fake(), *bad) == 2


def test_labels_are_identical_whatever_the_assignment(
    small: Path, monkeypatch: Any
) -> None:
    """The report never reads which worker produced a day: with mixed results
    (a failed coin, a limited one, provisional ones) every label, outcome and
    invalid day is the same under any assignment; only the workload differs."""
    stored(
        small, "B", "ETHUSDT", date(2025, 7, 6), valid=False, reasons=["MISSING_FILE"]
    )
    stored(
        small,
        "A",
        "DOGEUSDT",
        date(2025, 7, 2),
        valid=False,
        reasons=["BOOKDEPTH_SANITY"],
    )
    not_comparable(small, "BNBUSDT")

    def verdict() -> tuple[Any, ...]:
        report = step0.build_report(small, COMMIT)
        return (
            report["sources"], report["outcomes"], report["usable_coins"],
            report["needs_review"], report["complete"], report["ground_truth"],
            report["clarification_1"], report["clarification_2"],
        )  # fmt: skip

    base = verdict()
    assert base[1]["B"]["ETHUSDT"] == "FAIL" and base[1]["A"]["DOGEUSDT"] == "LIMITED"
    assert base[1]["A"]["BNBUSDT"] == "LIMITED" and base[0]["B"][COIN]["provisional"]
    reversed_pairs = tuple(
        tuple(reversed(pair)) for pair in reversed(rules.BALANCED_PAIRS)
    )
    one_each = rules.worker_pairs(CUSTOM_PAIRS)
    for step0_pairs, later_pairs in (
        (rules.BALANCED_PAIRS, rules.STEP0_PAIRS),
        (reversed_pairs, one_each),
        (one_each, reversed_pairs),
    ):
        monkeypatch.setattr(rules, "STEP0_PAIRS", step0_pairs)
        monkeypatch.setattr(rules, "BALANCED_PAIRS", later_pairs)
        assert verdict() == base
        workers = step0.build_report(small, COMMIT)["projection"]["workers"]
        assert workers["step_0"] == [list(pair) for pair in step0_pairs]
    # Nothing stored for a day names a worker, so there is nothing to disagree.
    result = json.loads(jobs.result_path(small, "B", COIN, DAY).read_text("utf-8"))
    assert not any("worker" in key or "pair" in key for key in result)
