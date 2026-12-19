"""Futures research data refresh, freshness and timeframes (#516,
owner-answer:desk-live-updates).

Everything here is SYNTHETIC: invented prices and rates, a fake exchange, no
network.
"""

from __future__ import annotations

import asyncio
import json
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import pytest
from test_futures_decisions_673 import _request
from test_lineage_postgresql import database_url as database_url
from test_signal_engine import FakeSpot
from test_spot_research_api import client_for
from trading_platform_api import futures_api, futures_refresh
from trading_platform_api.futures_refresh import FuturesRefresher
from trading_platform_api.journal_api import JournalService
from trading_platform_api.research.futures_data import format_dataset

START = datetime(2026, 10, 1, tzinfo=UTC)
OLD = datetime(2026, 12, 15, 16, tzinfo=UTC)  # the research folder ends here
NOW = datetime(2026, 12, 18, 16, 0, 45, tzinfo=UTC)
STEP = {
    "15m": timedelta(minutes=15),
    "1h": timedelta(hours=1),
    "4h": timedelta(hours=4),
    "1d": timedelta(days=1),
}
EIGHT = timedelta(hours=8)
FRESH = ("as_of", "next_update_expected_at", "stale", "stale_reason", "served_from")
LISTING = {
    "listed_at": "2026-10-01T00:00:00Z",
    "first_candle": "2026-10-01T00:00:00Z",
    "funding_interval_source": "binance-fundingInfo",
}


def _ms(moment: datetime) -> int:
    return int(moment.timestamp() * 1000)


def candle(at: datetime, step: timedelta) -> list[str]:
    return [str(_ms(at)), "100", "101", "99", "100.5", "7", str(_ms(at + step) - 1)]


def times(start: datetime, end: datetime, step: timedelta) -> list[datetime]:
    return [start + n * step for n in range((end - start) // step)]


def store(
    root: Path, symbol: str, *, mark: tuple[str, ...] = ("1h", "4h", "1d")
) -> None:
    """The research folder as a manual fetch left it at ``OLD``."""
    folder = root / "um-futures"
    folder.mkdir(parents=True, exist_ok=True)
    extra = None if symbol == "BTCUSDT" else LISTING

    def write(name: str, rows: list[list[str]], interval: str, stated: str) -> None:
        text = format_dataset(
            rows,
            symbol=symbol,
            dataset=name,
            fetched_at=OLD + timedelta(minutes=31),
            interval=interval,
            extra=extra,
            snapped=(3, 12) if name == "funding" else None,
        )
        (folder / f"{symbol}_{name}_{stated}.csv").write_text(
            text, encoding="utf-8", newline="\n"
        )

    for interval in ("1h", "4h", "1d"):
        step = STEP[interval]
        rows = [candle(at, step) for at in times(START, OLD, step)]
        for name in ("klines", "premium", "mark"):
            if name != "mark" or interval in mark:
                write(name, rows, interval, interval)
    settled = [[str(_ms(at)), "0.0001"] for at in times(START, OLD, EIGHT)]
    write("funding", settled, "1h", "8h")


class Exchange:
    """Answers the four public endpoints up to ``clock`` (SYNTHETIC)."""

    def __init__(self, clock: list[datetime]) -> None:
        self.clock = clock
        self.seen: list[httpx.Request] = []
        self.status = 200
        self.headers: dict[str, str] = {}
        self.edit: Any = lambda dataset, interval, rows: rows
        self.trading = "TRADING"
        self.gold_listed = False

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.seen.append(request)
        if self.status != 200:
            return httpx.Response(self.status, headers=self.headers, json={})
        kind = request.url.path.rsplit("/", 1)[1]
        query = dict(request.url.params)
        if kind == "exchangeInfo":
            item = {
                "symbol": "DOGEUSDT",
                "contractType": "PERPETUAL",
                "quoteAsset": "USDT",
                "status": self.trading,
                "onboardDate": _ms(START),
            }
            gold = {**item, "symbol": "XAUUSDT", "contractType": "TRADIFI_PERPETUAL"}
            listed = [item, gold] if self.gold_listed else [item]
            return httpx.Response(200, json={"symbols": listed})
        if kind == "fundingInfo":
            rate = {"symbol": "XAUUSDT", "fundingIntervalHours": 8}
            return httpx.Response(200, json=[rate] if self.gold_listed else [])
        first, last = int(query["startTime"]), int(query["endTime"])
        rows: list[Any]
        if kind == "fundingRate":
            rows = [
                # Binance stamps a settlement a few ms late.
                {
                    "symbol": query["symbol"],
                    "fundingTime": _ms(at) + 4,
                    "fundingRate": "0.0001",
                }
                for at in times(START, self.clock[0] + EIGHT, EIGHT)
                if first <= _ms(at) + 4 <= last
            ]
        else:
            step = STEP[query["interval"]]
            rows = [
                [*candle(at, step), "700", 5, "3", "300", "0"]
                for at in times(START, self.clock[0] + step, step)
                if first <= _ms(at) <= last
            ]
        rows = self.edit(kind, query.get("interval"), rows)
        return httpx.Response(200, json=rows[: int(query["limit"])])


class Desk:
    def __init__(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        symbols: tuple[str, ...] = ("BTCUSDT",),
        *,
        charts: bool = False,
    ) -> None:
        if not charts:  # the chart timeframes: test_chart_timeframes_516.py
            monkeypatch.setattr(futures_api, "DESK_COPIES", {})
        self.root, self.copies = tmp_path / "research", tmp_path / "copies"
        for symbol in symbols:
            store(self.root, symbol)
        self.clock = [NOW]
        self.exchange = Exchange(self.clock)
        self.worker = FuturesRefresher(
            self.root,
            self.copies,
            clock=lambda: self.clock[0],
            pause=lambda _: None,
            transport=httpx.MockTransport(self.exchange),
            symbols=symbols,
        )
        monkeypatch.setenv(futures_api.ROOT_ENV, str(self.root))
        monkeypatch.setenv(futures_api.REFRESH_ROOT_ENV, str(self.copies))
        monkeypatch.setattr(futures_api, "_now", lambda: self.clock[0])
        self.client = client_for(FakeSpot())  # type: ignore[arg-type]
        self.client.app.state.futures_refresher = self.worker  # type: ignore[attr-defined]

    def get(self, path: str, **params: Any) -> dict[str, Any]:
        answer = self.client.get(f"/api/research/futures/{path}", params=params)
        assert answer.status_code == 200, answer.text
        return answer.json()


@pytest.fixture(autouse=True)
def _clear() -> None:
    futures_api._CACHE.clear()
    futures_api._CHECKS.clear()


@pytest.fixture
def desk(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Desk:
    return Desk(tmp_path, monkeypatch)


def files(folder: Path) -> dict[str, bytes]:
    return {
        str(p.relative_to(folder)): p.read_bytes()
        for p in sorted(folder.rglob("*"))
        if p.is_file()
    }


def test_a_refresh_publishes_the_missing_candles_and_leaves_the_research_folder(
    desk: Desk,
) -> None:
    before = files(desk.root)
    old = desk.get("BTCUSDT", limit=5)
    assert (old["as_of"], old["stale"]) == ("2026-12-15T16:00:00Z", True)
    assert old["served_from"] == "research-folder"
    assert desk.worker.run_once() == 4  # 1h, 4h, 1d and the funding
    assert files(desk.root) == before

    for interval, close in (("1h", "18T16"), ("4h", "18T16"), ("1d", "18T00")):
        body = desk.get("BTCUSDT", interval=interval, limit=1000)
        assert body["as_of"] == body["window"]["end"] == f"2026-12-{close}:00:00Z"
        assert (body["stale"], body["stale_reason"]) == (False, None)
        assert body["served_from"] == "api-refresh"
        count = len(body["perp_candles"])
        assert len(body["premium_index"]) == len(body["mark_candles"]) == count
        # One unbroken series across the old rows and the new ones.
        opens = [datetime.fromisoformat(c["open_time"]) for c in body["perp_candles"]]
        steps = {b - a for a, b in zip(opens, opens[1:], strict=False)}
        assert steps == {STEP[interval]}
    hourly = desk.get("BTCUSDT")
    assert hourly["next_update_expected_at"] == "2026-12-18T17:00:40Z"
    assert hourly["funding"][-1]["funding_time"] == "2026-12-18T08:00:00Z"
    copy = next((desk.copies / "um-futures").glob("*_funding_8h.csv")).read_text()
    # 3 moved before, and the 9 new settlements each 4 ms late.
    assert " grid_snapped_rows=12 grid_snap_max_offset_ms=12 " in copy
    assert not (desk.copies / ".staging").exists()

    # Only missing rows were asked for, keyless; then nothing until the next close.
    assert {r.method for r in desk.exchange.seen} == {"GET"}
    assert {r.url.host for r in desk.exchange.seen} == {"fapi.binance.com"}
    assert all("x-mbx-apikey" not in r.headers for r in desk.exchange.seen)
    starts = {
        int(r.url.params["startTime"])
        for r in desk.exchange.seen
        if r.url.params.get("interval") == "1h"
    }
    assert starts == {_ms(OLD)}
    asked = len(desk.exchange.seen)
    assert asked == 10
    assert desk.worker.run_once() == 0 and len(desk.exchange.seen) == asked
    desk.clock[0] = NOW + timedelta(hours=1)
    assert desk.worker.run_once() == 2  # the 17:00 candle and the 16:00 funding
    assert len(desk.exchange.seen) == asked + 4
    assert desk.get("BTCUSDT")["as_of"] == "2026-12-18T17:00:00Z"


def test_a_copy_holds_only_the_newest_candles(
    desk: Desk, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(futures_refresh, "KEEP_CANDLES", 100)
    desk.worker.run_once()
    text = (desk.copies / "um-futures" / "BTCUSDT_klines_1h.csv").read_text()
    assert len(text.splitlines()) == 102
    assert len(desk.get("BTCUSDT", limit=1000)["perp_candles"]) == 100


def test_a_failed_download_keeps_the_last_valid_data_and_says_so(desk: Desk) -> None:
    desk.worker.run_once()
    good = desk.get("BTCUSDT")
    kept = files(desk.copies)
    desk.exchange.status = 503
    desk.clock[0] = NOW + timedelta(hours=1)
    assert desk.worker.run_once() == 0
    soon = desk.get("BTCUSDT")
    assert soon["stale"] is False  # only just due
    desk.clock[0] = NOW + timedelta(hours=1, minutes=6)
    late = desk.get("BTCUSDT")
    assert files(desk.copies) == kept
    for name in ("perp_candles", "funding", "as_of", "provenance", "window"):
        assert late[name] == good[name]
    assert late["stale"] is True
    assert late["stale_reason"].startswith(
        "OUT_OF_DATE: the 1h candles end at 2026-12-18T16:00:00Z"
    )
    assert "Last refresh failed: Binance answered HTTP 503." in late["stale_reason"]

    # Retries wait longer each time, up to 15 minutes.
    def waits() -> list[float]:
        found = []
        for _ in range(7):
            trouble = desk.worker.trouble("BTCUSDT", "1h")
            assert trouble is not None
            found.append((trouble.retry_at - desk.clock[0]).total_seconds() / 60)
            desk.clock[0] = trouble.retry_at
            desk.worker.run_once()
        return found[1:]

    desk.worker.run_once()
    assert waits() == [4, 8, 15, 15, 15, 15]
    # It recovers by itself.
    desk.exchange.status = 200
    desk.clock[0] += timedelta(minutes=20)
    desk.worker.run_once()
    assert desk.get("BTCUSDT")["stale"] is False


@pytest.mark.parametrize(
    ("name", "edit"),
    [
        ("a gap", lambda kind, interval, rows: rows[:1] + rows[6:]),
        ("not published yet", lambda kind, interval, rows: rows[:-1]),
        (
            "an impossible candle",
            lambda kind, interval, rows: [
                [r[0], "100", "90", "99", *r[4:]] if kind == "klines" else r
                for r in rows
            ],
        ),
        ("not candles", lambda kind, interval, rows: {"code": -1}),
    ],
)
def test_candles_that_do_not_validate_are_never_published(
    desk: Desk, name: str, edit: Any
) -> None:
    desk.exchange.edit = lambda kind, interval, rows: (
        edit(kind, interval, rows) if interval == "1h" else rows
    )
    assert desk.worker.run_once() == 3, name  # 4h, 1d and funding still refresh
    copies = {p.name for p in (desk.copies / "um-futures").iterdir()}
    assert not any(n.endswith("_1h.csv") for n in copies)
    body = desk.get("BTCUSDT")
    assert (body["as_of"], body["stale"]) == ("2026-12-15T16:00:00Z", True)
    assert "Last refresh failed" in body["stale_reason"]
    assert body["served_from"] == "research-folder"
    assert desk.get("BTCUSDT", interval="4h")["stale"] is False


def test_a_changed_funding_rate_is_refused(desk: Desk) -> None:
    desk.worker.run_once()
    last = datetime(2026, 12, 18, 8, tzinfo=UTC)

    def changed(kind: str, interval: Any, rows: Any) -> Any:
        if kind != "fundingRate":
            return rows
        again = {
            "symbol": "BTCUSDT",
            "fundingTime": _ms(last) + 4,
            "fundingRate": "0.9",
        }
        return [again, *(r for r in rows if r["fundingTime"] > again["fundingTime"])]

    desk.exchange.edit = changed
    desk.clock[0] = NOW + timedelta(hours=1)
    assert desk.worker.run_once() == 1
    trouble = desk.worker.trouble("BTCUSDT", "funding")
    assert trouble is not None and "Binance now has 0.9" in trouble.reason


def test_too_many_requests_stops_everything_for_a_while(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    desk = Desk(tmp_path, monkeypatch, ("BTCUSDT", "DOGEUSDT"))
    desk.exchange.status, desk.exchange.headers = 429, {"retry-after": "1200"}
    assert desk.worker.run_once() == 0 and len(desk.exchange.seen) == 1
    desk.exchange.status = 200
    desk.clock[0] = NOW + timedelta(minutes=19)
    assert desk.worker.run_once() == 0 and len(desk.exchange.seen) == 1
    desk.clock[0] = NOW + timedelta(minutes=21)
    assert desk.worker.run_once() == 8


def test_a_listed_coin_must_still_trade(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    desk = Desk(tmp_path, monkeypatch, ("DOGEUSDT",))
    desk.exchange.trading = "SETTLING"
    assert desk.worker.run_once() == 3
    trouble = desk.worker.trouble("DOGEUSDT", "funding")
    assert trouble is not None and "SETTLING" in trouble.reason
    desk.exchange.trading = "TRADING"
    desk.clock[0] += timedelta(minutes=2)
    assert desk.worker.run_once() == 1
    entry = desk.get("desk-perps")["instruments"][0]
    assert entry["last_1h_close"] == entry["as_of"] == "2026-12-18T16:00:00Z"
    assert (entry["stale"], entry["next_update_expected_at"]) == (
        False,
        "2026-12-18T17:00:40Z",
    )
    desk.clock[0] += timedelta(hours=3)
    assert desk.get("desk-perps")["instruments"][0]["stale"] is True


def test_the_newer_file_is_served_and_a_damaged_copy_is_replaced(desk: Desk) -> None:
    desk.worker.run_once()
    copy = desk.copies / "um-futures" / "BTCUSDT_klines_1h.csv"
    copy.write_text(copy.read_text().replace(",100,", ",100.25,", 1), newline="\n")
    refused = desk.client.get("/api/research/futures/BTCUSDT")
    assert (refused.status_code, refused.json()["code"]) == (
        422,
        "FUTURES_DATA_INVALID",
    )
    desk.clock[0] = NOW + timedelta(hours=1)
    assert desk.worker.run_once() == 2  # rebuilt from the research folder
    assert desk.get("BTCUSDT")["as_of"] == "2026-12-18T17:00:00Z"
    # A newer manual fetch in the research folder wins.
    rows = [
        candle(at, STEP["1h"]) for at in times(START, NOW + 5 * STEP["1h"], STEP["1h"])
    ]
    for name in ("klines", "premium", "mark"):
        (desk.root / "um-futures" / f"BTCUSDT_{name}_1h.csv").write_text(
            format_dataset(
                rows,
                symbol="BTCUSDT",
                dataset=name,
                fetched_at=NOW + timedelta(hours=6),
            ),
            newline="\n",
        )
    body = desk.get("BTCUSDT")
    assert body["served_from"] == "research-folder"
    assert body["as_of"] == "2026-12-18T21:00:00Z"


def test_gold_keeps_its_folder_and_its_timeframes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    desk = Desk(tmp_path, monkeypatch, ())
    store(desk.root / "xau-forward", "XAUUSDT", mark=("1h",))
    desk.worker.symbols = ("XAUUSDT",)
    desk.exchange.trading = "SETTLING"  # no gold listing here: funding stays
    before = files(desk.root)
    assert desk.worker.run_once() == 2
    assert files(desk.root) == before
    daily = desk.get("XAUUSDT", interval="1d")
    assert daily["as_of"] == "2026-12-18T00:00:00Z"
    assert daily["mark_unavailable_reason"].startswith("MARK_NOT_STORED_AT_1D")
    refused = desk.client.get("/api/research/futures/XAUUSDT?interval=4h")
    assert refused.json()["code"] == "FUTURES_INTERVAL_NOT_VALIDATED"
    (item,) = desk.get("timeframes", symbol="XAUUSDT")["instruments"]
    assert [t["timeframe"] for t in item["timeframes"]] == ["1h", "1d"]
    # Every refused timeframe is listed with the code and reason its read gives.
    assert [t["timeframe"] for t in item["invalid"]] == [
        interval
        for interval in futures_api.FUTURES_INTERVALS
        if interval not in ("1h", "1d")
    ]
    for entry in item["invalid"]:
        answer = desk.client.get(
            f"/api/research/futures/XAUUSDT?interval={entry['timeframe']}"
        )
        assert answer.status_code == 422
        assert entry["code"] == answer.json()["code"]
        assert entry["reason"] in answer.json().values()


def test_the_timeframes_endpoint_lists_only_valid_data(desk: Desk) -> None:
    folder = desk.root / "um-futures"
    bad = folder / "BTCUSDT_premium_4h.csv"
    bad.write_text(bad.read_text().replace(",100,", ",100.25,", 1), newline="\n")
    body = desk.get("timeframes")
    assert len(body["instruments"]) == len(futures_api.DATA_SYMBOLS)
    btc = body["instruments"][0]
    assert (btc["symbol"], btc["market"], btc["instrument_id"]) == (
        "BTCUSDT",
        "usdm",
        "BTC-USDT-PERP",
    )
    assert [(t["timeframe"], t["as_of"]) for t in btc["timeframes"]] == [
        ("1h", "2026-12-15T16:00:00Z"),
        ("1d", "2026-12-15T00:00:00Z"),
    ]
    (broken,) = btc["invalid"]
    assert (broken["timeframe"], broken["code"]) == ("4h", "FUTURES_DATA_INVALID")
    assert "SHA256 mismatch" in broken["reason"]
    assert all(
        not i["timeframes"] and not i["invalid"] for i in body["instruments"][1:]
    )
    # It agrees with what each timeframe answers, and those answers are as before.
    for interval in futures_api.FUTURES_INTERVALS:
        answer = desk.client.get(f"/api/research/futures/BTCUSDT?interval={interval}")
        expected = 200 if interval in ("1h", "1d") else 422 if interval == "4h" else 404
        assert answer.status_code == expected, interval
    one = desk.get("timeframes", symbol="BTCUSDT")
    assert one["instruments"] == [btc]
    unknown = desk.client.get("/api/research/futures/timeframes?symbol=PEPEUSDT")
    assert (unknown.status_code, unknown.json()["code"]) == (
        404,
        "FUTURES_SYMBOL_NOT_RESEARCH",
    )


def test_the_timeframes_list_is_kept_until_a_file_changes(
    desk: Desk, monkeypatch: pytest.MonkeyPatch
) -> None:
    """E3: the files are read again only after a refresh or another change."""
    bad = desk.root / "um-futures" / "BTCUSDT_premium_4h.csv"
    bad.write_text(bad.read_text().replace(",100,", ",100.25,", 1), newline="\n")
    reads: list[str] = []
    files_of = futures_api.timeframe_files

    def counted(root: Path, symbol: str, refreshed: Path | None = None) -> Any:
        reads.append(symbol)
        return files_of(root, symbol, refreshed)

    monkeypatch.setattr(futures_api, "timeframe_files", counted)

    def listed() -> tuple[bytes, bytes]:
        """The answer, and the one worked out from the files themselves."""
        path = "/api/research/futures/timeframes"
        answer = desk.client.get(path)
        held, desk.worker.known = desk.worker.known, {}
        direct = desk.client.get(path)
        desk.worker.known = held
        return answer.content, direct.content

    def unread() -> bytes:
        reads.clear()
        start = time.perf_counter()
        body = desk.client.get("/api/research/futures/timeframes").content
        assert reads == [] and time.perf_counter() - start < 1
        return body

    desk.worker._warm()
    before, direct = listed()
    assert before == direct == unread()
    assert b"SHA256 mismatch" in before

    # How current it is, is judged now: the same files, a day later.
    desk.clock[0] += timedelta(days=1)
    assert unread() != before and listed()[0] == listed()[1]

    # A refresh is in the next answer, without another read of the files.
    reads.clear()
    assert desk.worker.run_once() > 0
    assert set(reads) == {"BTCUSDT"}
    after = unread()
    assert after != before and after == listed()[1]

    # So is a research file changed by hand, once the worker has looked.
    good = desk.root / "um-futures" / "BTCUSDT_klines_1d.csv"
    good.unlink()
    reads.clear()
    desk.worker._warm()
    assert reads == ["BTCUSDT"] and unread() == listed()[1]

    # If the worker has not looked for a while, the files are read directly.
    monkeypatch.setattr(futures_refresh, "KNOWN_FILES_SECONDS", -1.0)
    reads.clear()
    desk.get("timeframes", symbol="BTCUSDT")
    assert reads == ["BTCUSDT"]


def test_a_decision_is_recorded_on_the_refreshed_data_that_was_shown(
    desk: Desk, database_url: str
) -> None:
    """Real PostgreSQL: the journal checks the files the desk was served."""
    from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

    desk.worker.run_once()
    body = desk.get("BTCUSDT", limit=24)
    viewed = {item["dataset"]: item["file_sha256"] for item in body["provenance"]}
    at = NOW + timedelta(minutes=2)

    async def save() -> Any:
        db = create_async_engine(database_url)
        try:
            service = JournalService(
                async_sessionmaker(db, expire_on_commit=False), clock=lambda: at
            )
            return await service.save_futures(
                _request(viewed, declared_at=at.isoformat())
            )
        finally:
            await db.dispose()

    observed = asyncio.run(save()).futures_observation
    assert {f.dataset: f.file_sha256 for f in observed.files} == viewed
    assert observed.window_last_close == datetime(2026, 12, 18, 16, tzinfo=UTC)


def test_existing_responses_are_byte_identical_on_the_same_files(
    desk: Desk, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Without the added fields, each body is exactly the view of those files."""
    monkeypatch.delenv(futures_api.REFRESH_ROOT_ENV)
    desk.client.app.state.futures_refresher = None  # type: ignore[attr-defined]
    for interval in ("1h", "4h", "1d"):
        answer = desk.client.get(
            f"/api/research/futures/BTCUSDT?interval={interval}&limit=50"
        )
        body = answer.json()
        assert tuple(body)[-len(FRESH) :] == FRESH
        assert "Auto-refresh is off" in body["stale_reason"]
        assert body["next_update_expected_at"] is None
        kept = {k: v for k, v in body.items() if k not in FRESH}
        view = futures_api.futures_view(desk.root, "BTCUSDT", 50, interval)
        assert json.dumps(kept) == json.dumps(view)


@pytest.mark.parametrize(
    ("setting", "environment", "folder", "reason"),
    [
        (None, "dev", True, None),
        ("enabled", "dev", True, None),
        ("disabled", "dev", True, "AUTO_REFRESH_DISABLED"),
        (None, "test", True, "LOCAL_RESEARCH_REQUIRED"),
        (None, "dev", False, "REFRESH_FOLDER_NOT_CONFIGURED"),
    ],
)
def test_it_is_on_by_default_and_can_be_turned_off(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    setting: str | None,
    environment: str,
    folder: bool,
    reason: str | None,
) -> None:
    monkeypatch.setenv(futures_api.ROOT_ENV, str(tmp_path))
    monkeypatch.delenv(futures_api.REFRESH_ENV, raising=False)
    monkeypatch.delenv(futures_api.REFRESH_ROOT_ENV, raising=False)
    if setting is not None:
        monkeypatch.setenv(futures_api.REFRESH_ENV, setting)
    if folder:
        monkeypatch.setenv(futures_api.REFRESH_ROOT_ENV, str(tmp_path / "copies"))
    app: Any = type("App", (), {})()
    app.state = type("State", (), {})()
    app.state.settings = type("Settings", (), {})()
    app.state.settings.mode = type("Mode", (), {"value": "research"})
    app.state.settings.environment = type("Env", (), {"value": environment})
    futures_refresh.attach_futures_refresh(app)
    assert app.state.futures_refresh_disabled_reason == reason
    assert (app.state.futures_refresher is None) == (reason is not None)
    if setting == "disabled":  # copies are not served either
        assert futures_api.refresh_root() is None


def test_it_covers_the_desk_and_has_no_order_path() -> None:
    assert futures_refresh.REFRESH_SYMBOLS == (
        *("BTCUSDT", "ETHUSDT", "BNBUSDT", "SOLUSDT", "XRPUSDT"),
        *("DOGEUSDT", "ADAUSDT", "LINKUSDT", "AVAXUSDT", "XAUUSDT"),
    )
    source = Path(futures_refresh.__file__).read_text("utf-8").lower()
    for word in ("/order", "apikey", "api_key", "secret", "orderflow", "signature"):
        assert word not in source, word
