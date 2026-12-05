"""Labelled SYNTHETIC public responses; no network or owner database access."""

from datetime import UTC, datetime, timedelta
from hashlib import sha256

import httpx
import pytest
from trading_platform_api.research import carry_inputs
from trading_platform_api.research.__main__ import main
from trading_platform_api.research.candles import (
    APPROVED_SPOT_SYMBOLS,
    CandleDataError,
    format_candle_csv,
    parse_candle_csv,
)
from trading_platform_api.research.futures_data import (
    HOUR_MS,
    check_common_halts,
    fetch_futures_data,
    format_dataset,
    scan_rows,
    snap_funding,
    validate_rows,
)

START = datetime(2024, 1, 1, tzinfo=UTC)
BASE = int(START.timestamp() * 1000)


def synthetic_rows(count=16, *, premium=False):
    return [
        [
            str(BASE + i * HOUR_MS),
            *(
                ["-0.001", "0", "-0.002", "-0.001", "0"]
                if premium
                else ["100", "101", "99", "100", "1"]
            ),
            str(BASE + (i + 1) * HOUR_MS - 1),
        ]
        for i in range(count)
    ]


def synthetic_client(*, bad=None):
    """Only in-memory httpx transport; short pages still require pagination."""

    def response(request):
        assert request.method == "GET" and "X-MBX-APIKEY" not in request.headers
        funding = request.url.path.endswith("fundingRate")
        spot = request.url.path.startswith("/api/")
        if funding:
            rows = [
                {
                    "symbol": request.url.params["symbol"],
                    "fundingTime": BASE + i * 8 * HOUR_MS,
                    "fundingRate": "0.0001",
                }
                for i in range(2)
            ]
            if bad == "funding":
                rows.pop()
        else:
            rows = synthetic_rows(
                premium=request.url.path.endswith("premiumIndexKlines")
            )
            if spot and bad == "alignment":
                rows = rows[1:]
            if spot and bad == "malformed-spot":
                return httpx.Response(200, json=[[BASE]])
            if not spot and bad == "csv-injection":
                rows[0][1] = "100\n"
            if not spot and bad == "timestamp-overflow":
                rows[0][0] = "9" * 100
            if not spot and bad == "close":
                # A close after the hour ends is still invalid (Amendment 2 only
                # accepts an exchange-shortened candle with an on-time successor).
                rows[0][6] = str(BASE + HOUR_MS)
            if not spot and bad == "open":
                rows.append(synthetic_rows(17)[-1])
        cursor = int(request.url.params["startTime"])
        rows = [r for r in rows if int(r["fundingTime"] if funding else r[0]) >= cursor]
        return httpx.Response(200, json=rows)

    return httpx.Client(transport=httpx.MockTransport(response))


@pytest.mark.parametrize(
    "symbol", ["BTCUSDT", "ETHUSDT", "BNBUSDT", "SOLUSDT", "XRPUSDT"]
)
def test_fetch_provenance_digests_signed_premium_and_spot_alignment(symbol):
    approved = dict(APPROVED_SPOT_SYMBOLS)
    with synthetic_client() as client:
        documents = fetch_futures_data(
            symbol=symbol,
            start=START,
            now=START + timedelta(hours=16, minutes=30),
            client=client,
            pause_seconds=0,
        )
    assert set(documents) == {"spot", "klines", "premium", "funding"}
    for dataset in ("klines", "premium", "funding"):
        document = documents[dataset]
        header, body = document.split("\n", 1)
        prefix, digest = header.rsplit(" content_sha256=", 1)
        assert sha256((prefix + "\n" + body).encode()).hexdigest() == digest
        assert f"venue=BINANCE-USDM symbol={symbol}" in header
        assert f"dataset={dataset}" in header and "fetched_at=" in header
    assert "-0.001" in documents["premium"]
    assert APPROVED_SPOT_SYMBOLS == approved


@pytest.mark.parametrize(
    "bad",
    [
        "funding",
        "alignment",
        "close",
        "open",
        "malformed-spot",
        "csv-injection",
        "timestamp-overflow",
    ],
)
def test_fetch_rejects_bad_provider_or_cross_market_coverage(bad):
    with synthetic_client(bad=bad) as client, pytest.raises(CandleDataError) as error:
        fetch_futures_data(
            symbol="ETHUSDT",
            start=START,
            now=START + timedelta(hours=16),
            client=client,
            pause_seconds=0,
        )
    assert "ETHUSDT" in str(error.value) and "2024-01-01T" in str(error.value)


@pytest.mark.parametrize(
    "defect", ["gap", "duplicate", "grid", "close", "unclosed", "leading", "trailing"]
)
def test_synthetic_candle_quality_rules(defect):
    rows = synthetic_rows(3)
    if defect == "gap":
        # Amendment 3 accepts a halt of up to 3 hours; 4 missing still fails.
        rows = synthetic_rows(7)
        del rows[1:5]
    elif defect == "duplicate":
        rows[1] = rows[0]
    elif defect == "grid":
        rows[0][0] = str(BASE + 1)
    elif defect == "close":
        # A close after the hour ends is still invalid (Amendment 2 only
        # accepts an exchange-shortened candle with an on-time successor).
        rows[0][6] = str(BASE + HOUR_MS)
    elif defect == "unclosed":
        rows.append(synthetic_rows(4)[-1])
    elif defect == "leading":
        rows.pop(0)
    else:
        rows.pop()
    with pytest.raises(CandleDataError, match="BTCUSDT 2024-01-01T"):
        validate_rows(
            rows,
            symbol="BTCUSDT",
            dataset="klines",
            start_ms=BASE,
            end_ms=BASE + 3 * HOUR_MS,
        )


@pytest.mark.parametrize("offsets", [[0], [0, 7], [0, 8, 8], [0, 8, 16]])
def test_synthetic_funding_grid_and_settled_boundary(offsets):
    rows = [[str(BASE + hour * HOUR_MS), "-0.0001"] for hour in offsets]
    with pytest.raises(CandleDataError, match="BTCUSDT 2024-01-01T"):
        validate_rows(
            rows,
            symbol="BTCUSDT",
            dataset="funding",
            start_ms=BASE,
            end_ms=BASE + 16 * HOUR_MS,
        )


def test_submillisecond_start_is_not_silently_rounded():
    with (
        synthetic_client() as client,
        pytest.raises(CandleDataError, match="invalid 1h"),
    ):
        fetch_futures_data(
            symbol="BTCUSDT",
            start=START + timedelta(microseconds=1),
            now=START + timedelta(hours=16),
            client=client,
            pause_seconds=0,
        )


def test_cli_writes_nothing_for_bad_symbol_and_continues(tmp_path, monkeypatch, capsys):
    from trading_platform_api.research import __main__ as cli

    def fetch(**kwargs):
        with synthetic_client(
            bad="malformed-spot" if kwargs["symbol"] == "BTCUSDT" else None
        ) as client:
            return fetch_futures_data(
                symbol=kwargs["symbol"],
                start=START,
                now=START + timedelta(hours=16),
                client=client,
                pause_seconds=0,
            )

    monkeypatch.setattr(cli, "fetch_futures_data", fetch)
    assert (
        main(
            [
                "fetch",
                "--market",
                "um-futures",
                "--timeframe",
                "1h",
                "--symbols",
                "BTCUSDT,ETHUSDT",
                "--data",
                str(tmp_path),
            ]
        )
        == 1
    )
    files = list(tmp_path.rglob("*.csv"))
    assert len(files) == 4 and all("ETHUSDT" in path.name for path in files)
    for path in files:
        if path.parent.name == "um-futures":
            raw = path.read_bytes()
            assert b"\r\n" not in raw
            header, body = raw.split(b"\n", 1)
            prefix, digest = header.rsplit(b" content_sha256=", 1)
            assert sha256(prefix + b"\n" + body).hexdigest().encode() == digest
    assert "BTCUSDT 2024-01-01T" in capsys.readouterr().err


def test_futures_cli_preserves_start_offset_and_rejects_empty_symbols(
    tmp_path, monkeypatch
):
    from trading_platform_api.research import __main__ as cli

    captured = []

    def fetch(**kwargs):
        captured.append(kwargs["start"])
        raise CandleDataError("SYNTHETIC unavailable response")

    monkeypatch.setattr(cli, "fetch_futures_data", fetch)
    args = [
        "fetch",
        "--market",
        "um-futures",
        "--timeframe",
        "1h",
        "--data",
        str(tmp_path),
    ]
    assert (
        main([*args, "--symbols", "BTCUSDT", "--start", "2024-01-01T05:00:00+05:00"])
        == 1
    )
    assert captured == [START]
    assert main([*args, "--symbols", ","]) == 2
    assert not list(tmp_path.rglob("*.csv"))


@pytest.mark.parametrize("offset_ms", [1, 7, 1_000])
def test_funding_settlements_a_few_ms_late_are_snapped_and_recorded(offset_ms):
    # SYNTHETIC: Binance stamps some historical settlements a few ms late.
    rows = [[str(BASE + hour * HOUR_MS + offset_ms), "0.0001"] for hour in (0, 8)]
    snapped, moved, worst = snap_funding(rows)
    assert [row[0] for row in snapped] == [str(BASE), str(BASE + 8 * HOUR_MS)]
    assert (moved, worst) == (2, offset_ms)
    validate_rows(
        snapped,
        symbol="BTCUSDT",
        dataset="funding",
        start_ms=BASE,
        end_ms=BASE + 9 * HOUR_MS,
    )
    document = format_dataset(
        snapped,
        symbol="BTCUSDT",
        dataset="funding",
        fetched_at=datetime(2024, 1, 2, tzinfo=UTC),
        snapped=(moved, worst),
    )
    assert f"grid_snapped_rows=2 grid_snap_max_offset_ms={offset_ms}" in document


def test_funding_settlement_beyond_tolerance_still_fails_closed():
    # SYNTHETIC: 1,001 ms late is outside the tolerance and must not be repaired.
    rows = [[str(BASE), "0.0001"], [str(BASE + 8 * HOUR_MS + 1_001), "0.0001"]]
    snapped, moved, _ = snap_funding(rows)
    assert moved == 0
    with pytest.raises(CandleDataError, match=r"off-grid .*\(got 2024-01-01T08:00:01"):
        validate_rows(
            snapped,
            symbol="BTCUSDT",
            dataset="funding",
            start_ms=BASE,
            end_ms=BASE + 9 * HOUR_MS,
        )


def test_fetch_snaps_late_funding_and_carry_loader_accepts_it(tmp_path):
    # SYNTHETIC provider: every settlement 3 ms late; Spot and perp otherwise clean.
    def response(request):
        if request.url.path.endswith("fundingRate"):
            cursor = int(request.url.params["startTime"])
            rows = [
                {
                    "symbol": "BTCUSDT",
                    "fundingTime": BASE + i * 8 * HOUR_MS + 3,
                    "fundingRate": "0.0001",
                }
                for i in range(2)
            ]
            return httpx.Response(
                200, json=[r for r in rows if r["fundingTime"] >= cursor]
            )
        cursor = int(request.url.params["startTime"])
        rows = synthetic_rows(premium=request.url.path.endswith("premiumIndexKlines"))
        return httpx.Response(200, json=[r for r in rows if int(r[0]) >= cursor])

    client = httpx.Client(transport=httpx.MockTransport(response))
    documents = fetch_futures_data(
        symbol="BTCUSDT",
        start=datetime.fromtimestamp(BASE / 1000, UTC),
        now=datetime.fromtimestamp((BASE + 16 * HOUR_MS) / 1000, UTC),
        client=client,
        pause_seconds=0,
    )
    assert "grid_snapped_rows=2 grid_snap_max_offset_ms=3" in documents["funding"]
    path = tmp_path / "BTCUSDT-funding.csv"
    path.write_text(documents["funding"], encoding="utf-8")
    rows, _ = carry_inputs._futures_rows(path, "BTCUSDT", "funding")
    assert rows[1][0] == str(BASE + 8 * HOUR_MS)


def test_amendment2_early_closed_candle_needs_an_on_time_successor():
    # SYNTHETIC: an exchange outage closed the 01:00 candle 20 minutes early.
    rows = synthetic_rows(4)
    rows[1][6] = str(BASE + HOUR_MS + 40 * 60_000)
    events = validate_rows(
        rows,
        symbol="XRPUSDT",
        dataset="klines",
        start_ms=BASE,
        end_ms=BASE + 4 * HOUR_MS,
    )
    assert events == [
        "XRPUSDT klines candle 2024-01-01T01:00:00+00:00 closed early"
        " at 2024-01-01T01:40:00+00:00"
    ]
    last = synthetic_rows(4)
    last[3][6] = str(BASE + 3 * HOUR_MS + 5)
    with pytest.raises(CandleDataError, match="no on-time successor"):
        validate_rows(
            last,
            symbol="XRPUSDT",
            dataset="klines",
            start_ms=BASE,
            end_ms=BASE + 4 * HOUR_MS,
        )
    gap = synthetic_rows(7)
    gap[1][6] = str(BASE + HOUR_MS + 5)
    del gap[2:6]  # longer than an Amendment 3 halt
    with pytest.raises(CandleDataError, match="off-grid"):
        validate_rows(
            gap,
            symbol="XRPUSDT",
            dataset="klines",
            start_ms=BASE,
            end_ms=BASE + 4 * HOUR_MS,
        )


@pytest.mark.parametrize(
    ("extra_ms", "accepted"),
    [
        (20 * HOUR_MS, True),
        (20 * HOUR_MS + 18, True),
        (20 * HOUR_MS + 30 * 60_000, False),
    ],
)
def test_amendment2_extra_funding_settlement_on_an_exact_hour(extra_ms, accepted):
    # SYNTHETIC: an off-schedule settlement between 16:00 and 24:00 (SOL, Nov 2022).
    rows = [[str(BASE + h * HOUR_MS), "0.0001"] for h in (0, 8, 16)]
    rows.append([str(BASE + extra_ms), "0.0003"])
    rows.append([str(BASE + 24 * HOUR_MS), "0.0001"])
    rows, _, _ = snap_funding(rows)
    run = lambda: validate_rows(  # noqa: E731
        rows,
        symbol="SOLUSDT",
        dataset="funding",
        start_ms=BASE,
        end_ms=BASE + 25 * HOUR_MS,
    )
    if accepted:
        assert run() == ["SOLUSDT extra funding settlement 2024-01-01T20:00:00+00:00"]
    else:
        with pytest.raises(CandleDataError):
            run()


def test_amendment2_extra_settlement_does_not_replace_a_missing_regular_one():
    rows = [[str(BASE + h * HOUR_MS), "0.0001"] for h in (0, 8, 20)]
    with pytest.raises(CandleDataError):
        validate_rows(
            rows,
            symbol="SOLUSDT",
            dataset="funding",
            start_ms=BASE,
            end_ms=BASE + 17 * HOUR_MS,
        )


def test_amendment2_spot_flag_is_opt_in():
    # SYNTHETIC Spot file with one early-closed candle; default parsing still rejects it.
    rows = [
        (
            BASE + i * HOUR_MS,
            "100",
            "101",
            "99",
            "100",
            "1",
            BASE + (i + 1) * HOUR_MS - 1,
        )
        for i in range(3)
    ]
    rows[1] = (*rows[1][:6], BASE + HOUR_MS + 5_000)
    document = format_candle_csv(
        source="binance-spot-rest-v3-klines",
        symbol="BTCUSDT",
        timeframe="1h",
        fetched_at=START + timedelta(days=1),
        rows=rows,
    )
    with pytest.raises(CandleDataError, match="close_time_ms does not match"):
        parse_candle_csv(document)
    series = parse_candle_csv(document, allow_exchange_short=True)
    assert series.short_candles == (START + timedelta(hours=1),)


@pytest.mark.parametrize(("missing", "accepted"), [(1, True), (3, True), (4, False)])
def test_amendment3_trading_halt_of_at_most_three_hours(missing, accepted):
    # SYNTHETIC: an exchange halt removed `missing` hourly candles after 01:00.
    rows = synthetic_rows(10)
    del rows[2 : 2 + missing]
    run = lambda: validate_rows(  # noqa: E731
        rows,
        symbol="BTCUSDT",
        dataset="klines",
        start_ms=BASE,
        end_ms=BASE + 10 * HOUR_MS,
    )
    if accepted:
        assert run() == [
            f"BTCUSDT klines trading halt: {missing} missing candle(s)"
            " from 2024-01-01T02:00:00+00:00"
        ]
    else:
        with pytest.raises(CandleDataError, match="off-grid"):
            run()


def test_amendment3_early_close_then_halt_is_accepted():
    # SYNTHETIC: as XRP on 2023-03-24, a candle closes early and the next hour is missing.
    rows = synthetic_rows(5)
    rows[1][6] = str(BASE + HOUR_MS + 20 * 60_000)
    del rows[2]
    events = validate_rows(
        rows,
        symbol="XRPUSDT",
        dataset="klines",
        start_ms=BASE,
        end_ms=BASE + 5 * HOUR_MS,
    )
    assert len(events) == 2 and "closed early" in events[0] and "halt" in events[1]


def test_amendment4_halt_in_either_market_skips_the_hour():
    # SYNTHETIC: as on 2023-03-24, Spot misses 03:00 while the perpetual trades.
    rows = {name: synthetic_rows(6) for name in ("spot", "klines", "premium", "mark")}
    del rows["spot"][3]
    assert check_common_halts("BTCUSDT", rows, BASE, BASE + 6 * HOUR_MS) == [
        "BTCUSDT 2024-01-01T03:00:00+00:00 skipped: Spot halted"
    ]
    perp_only = {**rows, "spot": synthetic_rows(6), "klines": synthetic_rows(6)}
    del perp_only["klines"][2]
    assert check_common_halts("BTCUSDT", perp_only, BASE, BASE + 6 * HOUR_MS) == [
        "BTCUSDT 2024-01-01T02:00:00+00:00 skipped: perpetual halted"
    ]
    # mark may trade on in a halt, but not be missing where both markets traded
    mark_gap = {**rows, "mark": synthetic_rows(6)[:1] + synthetic_rows(6)[2:]}
    with pytest.raises(CandleDataError, match="2024-01-01T01:00.*mark candle missing"):
        check_common_halts("BTCUSDT", mark_gap, BASE, BASE + 6 * HOUR_MS)


def test_amendment4_combined_halt_over_three_hours_fails_at_its_start():
    # SYNTHETIC: Spot misses 01:00-02:00 and the perpetual 03:00-04:00 (4h combined).
    rows = {name: synthetic_rows(8) for name in ("spot", "klines", "premium", "mark")}
    del rows["spot"][1:3]
    del rows["klines"][3:5]
    with pytest.raises(CandleDataError, match="2024-01-01T01:00.*longer than 3 hours"):
        check_common_halts("BTCUSDT", rows, BASE, BASE + 8 * HOUR_MS)


def test_amendment3_funding_settlement_inside_a_halt_fails():
    # SYNTHETIC: the 08:00 settlement hour is missing on Spot and perp.
    rows = {name: synthetic_rows(10) for name in ("spot", "klines", "premium", "mark")}
    for name in ("spot", "klines"):
        del rows[name][8]
    rows["funding"] = [[str(BASE), "0.0001"], [str(BASE + 8 * HOUR_MS), "0.0001"]]
    with pytest.raises(CandleDataError, match="funding settlement inside a trading"):
        check_common_halts("BTCUSDT", rows, BASE, BASE + 10 * HOUR_MS)


def test_scan_rows_lists_every_anomaly_without_raising():
    # SYNTHETIC: one early close, one 5-hour gap (too long), one missing tail candle.
    rows = synthetic_rows(12)
    rows[0][6] = str(BASE + 60_000)
    del rows[3:8]
    rows.pop()
    found = scan_rows(
        rows,
        symbol="BTCUSDT",
        dataset="klines",
        start_ms=BASE,
        end_ms=BASE + 12 * HOUR_MS,
    )
    assert any("closed early" in f for f in found)
    assert any("gap of 5 candle(s) from 2024-01-01T03:00:00" in f for f in found)
    assert any("1 missing candle(s) at the end" in f for f in found)
    funding = [
        [str(BASE), "0"],
        [str(BASE + 20 * HOUR_MS), "0"],
        [str(BASE + 20 * HOUR_MS + 9), "0"],
    ]
    found = scan_rows(
        funding,
        symbol="SOLUSDT",
        dataset="funding",
        start_ms=BASE,
        end_ms=BASE + 17 * HOUR_MS,
    )
    assert any("missing regular settlement 2024-01-01T08:00:00" in f for f in found)
    assert any("extra settlement on the hour 2024-01-01T20:00:00" in f for f in found)
    assert any("off-grid" in f for f in found)


def test_amendment3_spot_halt_flag_is_opt_in():
    # SYNTHETIC Spot file with the 01:00 candle missing; default parsing still rejects it.
    rows = [
        (
            BASE + i * HOUR_MS,
            "100",
            "101",
            "99",
            "100",
            "1",
            BASE + (i + 1) * HOUR_MS - 1,
        )
        for i in (0, 2, 3)
    ]
    document = format_candle_csv(
        source="binance-spot-rest-v3-klines",
        symbol="BTCUSDT",
        timeframe="1h",
        fetched_at=START + timedelta(days=1),
        rows=rows,
    )
    with pytest.raises(CandleDataError, match="not contiguous"):
        parse_candle_csv(document)
    series = parse_candle_csv(document, max_gap_steps=3)
    assert series.missing_candles == (START + timedelta(hours=1),)


def test_scan_mode_collects_failures_instead_of_raising():
    # SYNTHETIC provider with a Spot/perp misalignment; scan mode must not raise.
    findings: list[str] = []
    fetch_futures_data(
        symbol="BTCUSDT",
        start=START,
        now=START + timedelta(hours=16),
        client=synthetic_client(bad="alignment"),
        pause_seconds=0,
        scan=findings,
    )
    assert any(f.startswith("WOULD FAIL") for f in findings)
    clean: list[str] = []
    fetch_futures_data(
        symbol="BTCUSDT",
        start=START,
        now=START + timedelta(hours=16),
        client=synthetic_client(),
        pause_seconds=0,
        scan=clean,
    )
    assert not any(f.startswith("WOULD FAIL") for f in clean)
