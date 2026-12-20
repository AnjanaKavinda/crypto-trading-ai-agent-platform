"""Chart timeframes the refresher keeps by itself (``owner-answer:xau-4h-15m``,
#516): XAUUSDT at 15m and 4h, and the nine other desk perpetuals at 15m.

Everything here is SYNTHETIC: invented prices and rates, a fake exchange, no
network.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from test_futures_refresh_516 import (
    NOW,
    START,
    STEP,
    Desk,
    _clear,  # noqa: F401 - clears the file caches around every test
    _ms,
    files,
    store,
)
from trading_platform_api import futures_api, futures_refresh
from trading_platform_api.signal_engine_api import xau_series

API = "/api/research/futures"
EXISTING = (
    f"{API}/symbols",
    f"{API}/desk-perps",
    *(f"{API}/{s}?interval={i}" for s in ("BTCUSDT", "DOGEUSDT") for i in STEP),
    f"{API}/XAUUSDT?interval=1h",
    f"{API}/XAUUSDT?interval=1d",
    f"{API}/XAUUSDT?interval=1m",
)


def gold(desk: Desk) -> Path:
    """The forward check's folder: 1h and 1d candles, mark at 1h only."""
    folder = desk.root / "xau-forward"
    store(folder, "XAUUSDT", mark=("1h",))
    for path in (folder / "um-futures").glob("*_4h.csv"):
        path.unlink()
    desk.exchange.gold_listed = True
    desk.worker.symbols = (*desk.worker.symbols, "XAUUSDT")
    return folder


@pytest.fixture
def desk(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Desk:
    made = Desk(tmp_path, monkeypatch, ("BTCUSDT", "DOGEUSDT"), charts=True)
    gold(made)
    return made


def asked(desk: Desk, interval: str) -> list[Any]:
    found = [r for r in desk.exchange.seen if r.url.params.get("interval") == interval]
    desk.exchange.seen.clear()
    return found


def listed(desk: Desk, symbol: str) -> dict[str, Any]:
    (item,) = desk.get("timeframes", symbol=symbol)["instruments"]
    return item


def opens(body: dict[str, Any], name: str = "perp_candles") -> list[datetime]:
    return [datetime.fromisoformat(c["open_time"]) for c in body[name]]


def test_the_chart_timeframes_are_published_listed_and_served(desk: Desk) -> None:
    research = files(desk.root)
    assert desk.worker.known_files("BTCUSDT") is None
    desk.worker.run_once()
    desk.worker._warm()
    assert files(desk.root) == research  # the research and gold folders: untouched

    charts = [("BTCUSDT", "15m"), ("DOGEUSDT", "15m")]
    charts += [("XAUUSDT", "15m"), ("XAUUSDT", "4h")]
    for symbol, interval in charts:
        body = desk.get(symbol, interval=interval, limit=1000)
        assert body["served_from"] == "api-refresh" and body["interval"] == interval
        assert body["as_of"] == body["window"]["end"] == "2026-12-18T16:00:00Z"
        assert (body["stale"], body["stale_reason"]) == (False, None)
        due = NOW.replace(second=40) + STEP[interval]
        assert body["next_update_expected_at"] == due.isoformat().replace("+00:00", "Z")
        times = opens(body)
        assert {b - a for a, b in zip(times, times[1:], strict=False)} == {
            STEP[interval]
        }
        assert times == opens(body, "premium_index") == opens(body, "mark_candles")
        assert body["funding"]
        (found,) = [
            t for t in listed(desk, symbol)["timeframes"] if t["timeframe"] == interval
        ]
        assert found == {
            "timeframe": interval,
            **{k: body[k] for k in ("as_of", "next_update_expected_at")},
            **{k: body[k] for k in ("stale", "stale_reason")},
        }
    assert [t["timeframe"] for t in listed(desk, "BTCUSDT")["timeframes"]] == [
        "15m",
        "1h",
        "4h",
        "1d",
    ]

    # Gold's other timeframes stay refused, with the same code and reason.
    item = listed(desk, "XAUUSDT")
    assert [t["timeframe"] for t in item["timeframes"]] == ["15m", "1h", "4h", "1d"]
    reason = (
        "XAUUSDT is validated at 15m, 1h, 4h, 1d only (the files the XAU forward"
        " check stores, and the validated copies the API keeps)."
    )
    read = desk.client.get(f"{API}/XAUUSDT?interval=1m").json()
    assert read["detail"] == reason
    assert item["invalid"] == [
        {
            "timeframe": interval,
            "code": "FUTURES_INTERVAL_NOT_VALIDATED",
            "reason": reason,
        }
        for interval in futures_api.FUTURES_INTERVALS
        if interval not in ("15m", "1h", "4h", "1d")
    ]
    # Public endpoints only, no key.
    assert {r.method for r in desk.exchange.seen} == {"GET"}
    assert all("x-mbx-apikey" not in r.headers for r in desk.exchange.seen)


def test_gold_reason_names_exactly_the_timeframes_served_now(desk: Desk) -> None:
    def reasons() -> tuple[set[str], list[str]]:
        item = listed(desk, "XAUUSDT")
        served = [t["timeframe"] for t in item["timeframes"]]
        return {i["reason"] for i in item["invalid"]}, served

    # Before any copy: word for word what it always said.
    assert reasons() == (
        {
            "XAUUSDT is validated at 1h, 1d only (the files the XAU forward check"
            " stores)."
        },
        ["1h", "1d"],
    )
    # Only one copy published: the text names that one too, not the other.
    desk.exchange.edit = lambda kind, interval, rows: (
        rows[:-1] if interval == "4h" else rows
    )
    desk.worker.run_once()
    for expected in (["15m", "1h", "1d"], ["15m", "1h", "4h", "1d"]):
        (reason,), served = reasons()
        assert served == expected
        assert f" at {', '.join(expected)} only " in reason
        desk.exchange.edit = lambda kind, interval, rows: rows
        desk.clock[0] += timedelta(minutes=2)
        desk.worker.run_once()


def test_a_bounded_first_copy_then_only_new_candles(desk: Desk) -> None:
    desk.worker.run_once()
    kept = futures_refresh.KEEP_CANDLES
    first = {int(r.url.params["startTime"]) for r in asked(desk, "15m")}
    newest = _ms(NOW.replace(minute=0, second=0))
    quarter = _ms(START + STEP["15m"]) - _ms(START)
    assert min(first) == newest - kept * quarter
    folder = desk.copies / "um-futures"
    copy = folder / "BTCUSDT_klines_15m.csv"
    before = copy.read_text().splitlines()
    assert len(before) == kept + 2
    names = {p.name for p in folder.iterdir()}
    size = sum(p.stat().st_size for p in folder.iterdir())

    # Nothing until the next close; then one candle per file, in the same file.
    assert desk.worker.run_once() == 0 and desk.exchange.seen == []
    desk.clock[0] = NOW + STEP["15m"]
    assert desk.worker.run_once() == 3  # BTC, DOGE and gold at 15m
    requests = asked(desk, "15m")
    assert len(requests) == 9  # perpetual, premium and mark of each
    for request in requests:
        assert int(request.url.params["startTime"]) == newest
        assert int(request.url.params["endTime"]) == newest + quarter - 1
    after = copy.read_text().splitlines()
    assert after[2:-1] == before[3:] and len(after) == len(before)
    assert {p.name for p in folder.iterdir()} == names
    assert abs(sum(p.stat().st_size for p in folder.iterdir()) - size) < 1000

    # 4h gold only after a 4h close.
    desk.clock[0] = NOW + STEP["4h"]
    desk.worker.run_once()
    assert len(asked(desk, "4h")) == 3 * 2 + 3  # BTC and DOGE as before, and gold


@pytest.mark.parametrize(
    "edit",
    [
        lambda rows: rows[:-1],  # not published yet
        lambda rows: rows[1:],  # does not start where asked
        lambda rows: [[r[0], "100", "90", "99", *r[4:]] for r in rows],
        lambda rows: {"code": -1},
    ],
)
def test_only_validated_data_is_published(desk: Desk, edit: Any) -> None:
    desk.exchange.edit = lambda kind, interval, rows: (
        edit(rows)
        if kind == "klines" and interval in ("15m", "4h") and len(rows) > 1
        else rows
    )
    before = {path: desk.client.get(path).status_code for path in EXISTING}
    desk.worker.symbols = ("XAUUSDT",)
    desk.exchange.seen.clear()
    assert desk.worker.run_once() == 3  # gold's 1h, 1d and funding, as before
    copies = {p.name for p in desk.copies.rglob("*.csv")}
    assert copies and not any(n.endswith(("_15m.csv", "_4h.csv")) for n in copies)
    for interval in ("15m", "4h"):
        answer = desk.client.get(f"{API}/XAUUSDT?interval={interval}")
        assert answer.json()["code"] == "FUTURES_INTERVAL_NOT_VALIDATED"
        assert desk.worker.trouble("XAUUSDT", interval) is not None
    assert {path: desk.client.get(path).status_code for path in EXISTING} == before


def test_a_failure_keeps_the_last_valid_chart_and_says_why(desk: Desk) -> None:
    desk.worker.run_once()
    good = desk.get("XAUUSDT", interval="15m")
    kept = files(desk.copies)
    desk.exchange.status = 503
    desk.clock[0] = NOW + STEP["15m"]
    assert desk.worker.run_once() == 0
    desk.clock[0] += timedelta(minutes=6)
    late = desk.get("XAUUSDT", interval="15m")
    assert files(desk.copies) == kept
    for name in ("perp_candles", "as_of", "provenance", "window"):
        assert late[name] == good[name]
    assert late["stale"] is True
    assert late["stale_reason"] == (
        "OUT_OF_DATE: the 15m candles end at 2026-12-18T16:00:00Z."
        " Last refresh failed: Binance answered HTTP 503."
    )
    # The 4h chart is not behind yet, and it recovers by itself.
    assert desk.get("XAUUSDT", interval="4h")["stale"] is False
    desk.exchange.status = 200
    desk.clock[0] += timedelta(minutes=20)
    desk.worker.run_once()
    assert desk.get("XAUUSDT", interval="15m")["stale"] is False


def test_a_damaged_or_long_outdated_copy_starts_again(desk: Desk) -> None:
    desk.worker.run_once()
    copy = desk.copies / "um-futures" / "BTCUSDT_klines_15m.csv"
    whole = len(copy.read_text().splitlines())
    copy.write_text("damaged\n")
    answer = desk.client.get(f"{API}/BTCUSDT?interval=15m")
    assert (answer.status_code, answer.json()["code"]) == (422, "FUTURES_DATA_INVALID")
    desk.worker.run_once()
    assert desk.get("BTCUSDT", interval="15m")["stale"] is False

    asked(desk, "15m")
    desk.clock[0] = NOW + timedelta(days=30)
    desk.worker.run_once()
    starts = {int(r.url.params["startTime"]) for r in asked(desk, "15m")}
    keep = futures_refresh.KEEP_CANDLES * STEP["15m"]
    assert min(starts) == _ms(desk.clock[0].replace(second=0) - keep)
    assert len(copy.read_text().splitlines()) == whole


def test_existing_answers_and_the_gold_check_are_unchanged(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The same data with and without the chart timeframes."""

    def answers(charts: bool) -> tuple[dict[str, Any], dict[str, bytes], Any]:
        futures_api._CACHE.clear()
        futures_api._CHECKS.clear()
        with monkeypatch.context() as patch:
            folder = tmp_path / str(charts)
            desk = Desk(folder, patch, ("BTCUSDT", "DOGEUSDT"), charts=charts)
            gold(desk)
            desk.worker.run_once()
            assert desk.worker.trouble("XAUUSDT", "15m") is None
            # 15m was "not found" and is not an existing answer any more.
            paths = [p for p in EXISTING if not p.endswith("=15m")]
            found = {}
            for path in paths:
                answer = desk.client.get(path)
                found[path] = (answer.status_code, answer.content)
                if answer.status_code != 200:  # its reason names the copies
                    found[path] = (answer.status_code, answer.json()["code"])
            return found, files(desk.root), xau_series()

    before, after = answers(False), answers(True)
    assert after == before


def test_a_symbol_that_was_never_fetched_gets_no_chart(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    desk = Desk(tmp_path, monkeypatch, (), charts=True)
    desk.worker.symbols = ("BTCUSDT",)
    assert desk.worker.run_once() == 0 and desk.exchange.seen == []


def test_which_timeframes_they_are() -> None:
    nine = {s: ("15m",) for s in futures_refresh.REFRESH_SYMBOLS if s != "XAUUSDT"}
    assert len(nine) == 9
    assert futures_api.DESK_COPIES == {**nine, "XAUUSDT": ("15m", "4h")}
    assert futures_api.XAU_INTERVALS == ("1h", "1d")
    assert futures_api.REFRESH_INTERVALS == ("1h", "4h", "1d")
