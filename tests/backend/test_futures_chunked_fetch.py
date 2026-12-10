"""IF1 data: chunked, stream-parsed Futures fetch (claude-correction:futures-fetch-memory).

Every response here is a labelled SYNTHETIC public response (in-memory httpx
transport); nothing reaches Binance and no value is real. The row cap is
lowered so a short synthetic range spans several chunks.
"""

from __future__ import annotations

from datetime import UTC, datetime

import httpx
import pytest
from trading_platform_api.research import futures_data
from trading_platform_api.research.candles import CandleDataError
from trading_platform_api.research.futures_data import (
    HOUR_MS,
    document_lines,
    fetch_chunks,
    fetch_futures_data,
)

LISTED = datetime(2026, 1, 5, 2, 10, tzinfo=UTC)  # SYNTHETIC listing time
FIRST = int(datetime(2026, 1, 5, 2, 15, tzinfo=UTC).timestamp() * 1000)
NOW = datetime(2026, 1, 6, 3, 10, tzinfo=UTC)
END = int(datetime(2026, 1, 6, 3, tzinfo=UTC).timestamp() * 1000)
M15 = 15 * 60 * 1000
CHUNK = 7  # SYNTHETIC cap: 99 candles -> 15 chunks


def client(
    *,
    missing: frozenset[int] = frozenset(),
    honour_end: bool = True,
    seen: list[httpx.Request] | None = None,
) -> httpx.Client:
    """SYNTHETIC USD-M responses for DOGEUSDT at 15m, honouring start/end/limit."""

    def response(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if seen is not None:
            seen.append(request)
        if path.endswith("exchangeInfo"):
            item = {
                "symbol": "DOGEUSDT",
                "contractType": "PERPETUAL",
                "quoteAsset": "USDT",
                "status": "TRADING",
                "onboardDate": int(LISTED.timestamp() * 1000),
            }
            return httpx.Response(200, json={"symbols": [item]})
        if path.endswith("fundingInfo"):
            return httpx.Response(
                200, json=[{"symbol": "DOGEUSDT", "fundingIntervalHours": 4}]
            )
        start = int(request.url.params["startTime"])
        stop = int(request.url.params["endTime"]) if honour_end else END
        limit = int(request.url.params["limit"])
        if path.endswith("fundingRate"):
            times = range(FIRST + (-FIRST) % (4 * HOUR_MS), END, 4 * HOUR_MS)
            rows: list[object] = [
                {"symbol": "DOGEUSDT", "fundingTime": at + 3, "fundingRate": "0.0001"}
                for at in times
                if start <= at <= stop
            ]
            return httpx.Response(200, json=rows[:limit])
        premium = path.endswith("premiumIndexKlines")
        rows = [
            [
                at,
                *(("0.0001",) * 4 if premium else ("0.31", "0.32", "0.30", "0.315")),
                "0" if premium else "1000",
                at + M15 - 1,
            ]
            for at in range(FIRST, END, M15)
            if start <= at <= stop and at not in missing
        ]
        return httpx.Response(200, json=rows[:limit])

    return httpx.Client(transport=httpx.MockTransport(response))


def fetch(http: httpx.Client, **kw: object) -> dict[str, str]:
    return fetch_futures_data(
        symbol="DOGEUSDT",
        start=datetime(2025, 1, 1, tzinfo=UTC),
        now=NOW,
        client=http,
        pause_seconds=0,
        include_mark=True,
        interval="15m",
        **kw,  # type: ignore[arg-type]
    )


def test_chunks_meet_exactly_at_their_edges() -> None:
    chunks = fetch_chunks(FIRST, END, M15)
    assert chunks[0][0] == FIRST and chunks[-1][1] == END
    assert all(a[1] == b[0] for a, b in zip(chunks, chunks[1:], strict=False))
    assert all(end - start <= futures_data.MAX_ROWS * M15 for start, end in chunks)


def test_a_range_over_the_cap_matches_one_unchunked_fetch(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Rows and content digests are identical; only the requests are split."""
    with client() as http:
        whole = fetch(http)
    seen: list[httpx.Request] = []
    monkeypatch.setattr(futures_data, "MAX_ROWS", CHUNK)
    with client(seen=seen) as http:
        chunked = fetch(http)
    assert chunked == whole
    assert set(chunked) == {"klines", "premium", "mark", "funding"}
    rows = whole["klines"].count("\n") - 2
    assert rows == (END - FIRST) // M15 > CHUNK
    # Each chunk's request ends on its own edge.
    ends = {
        int(r.url.params["endTime"]) + 1 for r in seen if r.url.path.endswith("/klines")
    }
    assert ends == {end for _, end in fetch_chunks(FIRST, END, M15)}
    # Funding settlements snapped on the way in are still counted once.
    assert "grid_snapped_rows=6 grid_snap_max_offset_ms=3" in chunked["funding"]


def test_a_halt_across_a_chunk_edge_is_judged_as_in_one_fetch(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    edge = FIRST + CHUNK * M15
    accepted = frozenset({edge - M15, edge})  # 2 missing candles: a halt
    with client(missing=accepted) as http:
        whole = fetch(http)
    monkeypatch.setattr(futures_data, "MAX_ROWS", CHUNK)
    with client(missing=accepted) as http:
        assert fetch(http) == whole
    # 13 missing 15m candles exceed the 3-hour halt rule, at the edge too.
    too_long = frozenset(edge - 6 * M15 + k * M15 for k in range(13))
    with (
        client(missing=too_long) as http,
        pytest.raises(CandleDataError, match="missing"),
    ):
        fetch(http)


def test_a_row_past_the_chunk_edge_fails_closed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(futures_data, "MAX_ROWS", CHUNK)
    with (
        client(honour_end=False) as http,
        pytest.raises(CandleDataError, match="out-of-window"),
    ):
        fetch(http)


def test_scan_findings_do_not_depend_on_chunking(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    gap = frozenset(FIRST + CHUNK * M15 + k * M15 for k in range(-6, 7))
    with client(missing=gap) as http:
        whole: list[str] = []
        fetch(http, scan=whole)
    monkeypatch.setattr(futures_data, "MAX_ROWS", CHUNK)
    with client(missing=gap) as http:
        chunked: list[str] = []
        fetch(http, scan=chunked)
    assert chunked == whole
    assert any(item.startswith("WOULD FAIL") for item in chunked)
    assert any("gap of 13 candle(s)" in item for item in chunked)


def test_document_lines_streams_without_copying_the_text() -> None:
    text = "# provenance\nheader\n1,2\n3,4\n"
    assert list(document_lines(text, skip=2)) == text.splitlines()[2:]
    assert list(document_lines("a\nb")) == ["a", "b"]
    assert list(document_lines("")) == []
