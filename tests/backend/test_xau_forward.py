"""Focused tests for the R1 forward tracker on XAUUSDT (#633).

Every candle, mark, funding rate and margin tier here is SYNTHETIC; nothing
reaches Binance and no value is real.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from trading_platform_api.research.candles import Candle
from trading_platform_api.research.strategy import StrategySignals
from trading_platform_api.research.xau_forward import (
    FEE,
    SLIPPAGE,
    Mark,
    descriptive,
    history_start,
    simulate,
    xau_forward_record,
)

DAY = timedelta(days=1)
HOUR = timedelta(hours=1)
D0 = datetime(2026, 3, 2, tzinfo=UTC)  # SYNTHETIC
RATE = Decimal("0.0001")


@dataclass(frozen=True)
class FakeRows:
    """SYNTHETIC stand-in for a validated ``futures_api.Dataset``."""

    rows: tuple[tuple[str, ...], ...]
    interval: str
    events: tuple[str, ...] = ()
    sha256: str = "synthetic"
    fetched_at: str = "2030-01-01T00:00:00Z"  # SYNTHETIC: after every as_of


def ms(at: datetime) -> str:
    return str(int(at.timestamp() * 1000))


def flat(days: int, price: str = "100", start: datetime = D0) -> tuple[Candle, ...]:
    p = Decimal(price)
    return tuple(Candle(start + DAY * i, p, p, p, p, Decimal(1)) for i in range(days))


def marks(days: int, low: str = "100", start: datetime = D0) -> dict[datetime, Mark]:
    return {
        start + HOUR * h: Mark(Decimal(100), Decimal(low)) for h in range(days * 24)
    }


def four_hourly(days: int, start: datetime = D0) -> dict[datetime, Decimal]:
    return {start + HOUR * h: RATE for h in range(0, days * 24, 4)}


def signals(days: int, enter: int, leave: int) -> StrategySignals:
    return StrategySignals(
        enter_long=tuple(i == enter for i in range(days)),
        exit_long=tuple(i == leave for i in range(days)),
        stop_distance=(None,) * days,
        first_tradable_index=0,
        stopless=True,
    )


class Tiers:
    def __init__(self, rate: Decimal) -> None:
        self.rate = rate

    def maintenance(self, symbol: str, at: datetime, notional: Decimal) -> Decimal:
        assert symbol == "XAUUSDT"
        return notional * self.rate


def test_long_trade_pays_funding_between_entry_and_exit() -> None:
    """Signal at day 0 close, entry at day 1 open, exit signal at day 2 close,
    exit at day 3 open: settlements after the entry open through the exit open
    (5 on day 1, 6 on day 2, the day-3 00:00 one) = 12 are paid."""
    run = simulate(
        flat(5),
        start=0,
        marks=marks(5),
        funding=four_hourly(5),
        margins=Tiers(Decimal("0.005")),
        signals=signals(5, enter=0, leave=2),
    )
    units = (1 - FEE) / (Decimal(100) * (1 + SLIPPAGE))
    proceeds = units * 100 * (1 - SLIPPAGE) * (1 - FEE) - 12 * RATE * units * 100
    (trade,) = run.trades
    assert trade.exit_reason == "SIGNAL_EXIT"
    assert trade.entry_time == D0 + DAY and trade.exit_time == D0 + 3 * DAY
    assert trade.net_return == proceeds - 1
    assert run.liquidation_check == "VERIFIED" and not run.liquidated
    assert run.equity[-1] == proceeds


def test_unpublished_settlement_is_no_funding() -> None:
    settlements = four_hourly(5)
    del settlements[D0 + DAY + 8 * HOUR]  # XAUUSDT funding-gap rule
    run = simulate(
        flat(5),
        start=0,
        marks=marks(5),
        funding=settlements,
        margins=None,
        signals=signals(5, enter=0, leave=2),
    )
    units = (1 - FEE) / (Decimal(100) * (1 + SLIPPAGE))
    proceeds = units * 100 * (1 - SLIPPAGE) * (1 - FEE) - 11 * RATE * units * 100
    assert run.trades[0].net_return == proceeds - 1
    assert run.liquidation_check == "UNVERIFIED"


def test_liquidation_is_total_loss_of_margin() -> None:
    run = simulate(
        flat(5),
        start=0,
        marks=marks(5, low="40"),
        funding={},
        # At 1x long the balance at the mark low equals the notional, so only
        # a SYNTHETIC 100% maintenance rate (or funding drain) can liquidate.
        margins=Tiers(Decimal(1)),
        signals=signals(5, enter=0, leave=3),
    )
    (trade,) = run.trades
    assert run.liquidated and trade.exit_reason == "LIQUIDATION"
    assert trade.net_return == Decimal(-1)
    assert run.equity[-1] == 0


def test_missing_mark_while_held_leaves_liquidation_unverified() -> None:
    """Codex review on #634: an accepted 1h mark gap while the position is
    open means a liquidation cannot be ruled out there (SYNTHETIC data)."""
    gappy = marks(5)
    gap = D0 + DAY + 5 * HOUR  # not a settlement hour
    del gappy[gap]
    run = simulate(
        flat(5),
        start=0,
        marks=gappy,
        funding=four_hourly(5),
        margins=Tiers(Decimal("0.005")),
        signals=signals(5, enter=0, leave=2),
    )
    assert run.liquidation_check == "UNVERIFIED"
    assert run.unchecked_hours == (gap,)


def test_missing_mark_at_a_settlement_fails_closed() -> None:
    gappy = marks(5)
    del gappy[D0 + DAY + 4 * HOUR]
    with pytest.raises(ValueError, match="no mark price"):
        simulate(
            flat(5),
            start=0,
            marks=gappy,
            funding=four_hourly(5),
            margins=None,
            signals=signals(5, enter=0, leave=2),
        )


def datasets(start: datetime, days_after: int) -> tuple[FakeRows, FakeRows, FakeRows]:
    first = history_start(start)
    days = (start - first).days + days_after
    klines = FakeRows(
        tuple(
            (ms(first + DAY * i), "100", "100", "100", "100", "1", "0")
            for i in range(days)
        ),
        "1d",
    )
    mark = FakeRows(
        tuple(
            (ms(first + HOUR * h), "100", "100", "100", "100", "0", "0")
            for h in range(days * 24)
        ),
        "1h",
    )
    funding = FakeRows(
        tuple((ms(first + HOUR * h), "0.0001") for h in range(0, days * 24, 4)),
        "4h",
        events=(
            "XAUUSDT missing funding settlement 2026-10-20T08:00:00+00:00:"
            " none published by Binance; no funding paid or received",
        ),
    )
    return klines, mark, funding


def test_record_is_forward_testing_research_and_lists_events() -> None:
    start = datetime(2026, 12, 6, tzinfo=UTC)  # SYNTHETIC start for the test
    klines, mark, funding = datasets(start, days_after=4)
    record = xau_forward_record(
        klines, mark, funding, start=start, as_of=start + 4 * DAY, margins=None
    )
    assert record["stage"] == "FORWARD_TESTING"
    assert record["reason"] == "REVIEW_POINT_NOT_REACHED"
    assert record["market"] == "usdm" and record["closed_trades"] == 0
    assert record["authority"] == dict.fromkeys(
        ("qualification_authorized", "approval_authorized", "execution_authorized"),
        False,
    )
    assert any("missing funding settlement" in e for e in record["exchange_events"])
    assert record["descriptive"]["status"] == "INFORMATIONAL_NEVER_JUDGED"
    assert record["descriptive"]["funding_missing_settlements"] == 1
    assert record["review_point"]["date"] == datetime(2027, 6, 6, tzinfo=UTC)


def test_record_fails_closed_on_short_or_stale_history() -> None:
    start = datetime(2026, 12, 6, tzinfo=UTC)
    klines, mark, funding = datasets(start, days_after=4)
    with pytest.raises(ValueError, match="latest closed day"):
        xau_forward_record(
            klines, mark, funding, start=start, as_of=start + 6 * DAY, margins=None
        )
    stale = FakeRows(funding.rows, "4h", fetched_at="2026-12-05T00:00:00Z")
    with pytest.raises(ValueError, match="funding data was fetched before"):
        xau_forward_record(
            klines, mark, stale, start=start, as_of=start + 4 * DAY, margins=None
        )
    short = FakeRows(klines.rows[3:], "1d")
    with pytest.raises(ValueError, match="fixed warm-up"):
        xau_forward_record(
            short, mark, funding, start=start, as_of=start + 4 * DAY, margins=None
        )


def test_start_not_reached_is_reported() -> None:
    start = datetime(2026, 12, 6, tzinfo=UTC)
    klines, mark, funding = datasets(start, days_after=0)
    record = xau_forward_record(
        klines, mark, funding, start=start, as_of=start, margins=None
    )
    assert record["reason"] == "PROSPECTIVE_START_NOT_REACHED"


def test_descriptive_counts_a_missing_slot_as_zero() -> None:
    funding = FakeRows(
        (("0", "0.0001"), (str(8 * 3_600_000), "0.0001")),
        "4h",
        events=("XAUUSDT missing funding settlement x",),
    )
    section = descriptive(funding, None, None)
    assert section["funding_mean_annualised"] == (
        Decimal("0.0002") / 3 * Decimal(365 * 6)
    )
    assert section["basis"].startswith("UNAVAILABLE")


def test_committed_margin_file_loads_for_xauusdt_only() -> None:
    """The owner-supplied tier (owner-answer:xau-r1-tracker) loads for XAUUSDT
    and is rejected by the carry study's default symbol list."""
    from pathlib import Path

    from trading_platform_api.research.carry_inputs import load_margin_schedule
    from trading_platform_api.research.report import StudyError

    path = Path(__file__).parents[2] / "docs/research/data/xau-margin-tiers.json"
    schedule = load_margin_schedule(path, ("XAUUSDT",))
    at = datetime(2026, 12, 7, tzinfo=UTC)
    assert schedule.maintenance("XAUUSDT", at, Decimal(1000)) == Decimal("5.000")
    with pytest.raises(StudyError):
        load_margin_schedule(path)  # carry symbols only


def _binance(start: datetime, end: datetime):
    """SYNTHETIC Binance USD-M public responses for XAUUSDT (flat at 2650)."""
    import httpx

    listed = int((start - DAY).timestamp() * 1000)

    def response(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        assert "X-MBX-APIKEY" not in request.headers
        if path.endswith("exchangeInfo"):
            item = {
                "symbol": "XAUUSDT",
                "contractType": "TRADIFI_PERPETUAL",
                "quoteAsset": "USDT",
                "status": "TRADING",
                "onboardDate": listed,
            }
            return httpx.Response(200, json={"symbols": [item]})
        if path.endswith("fundingInfo"):
            return httpx.Response(
                200, json=[{"symbol": "XAUUSDT", "fundingIntervalHours": 4}]
            )
        cursor = int(request.url.params["startTime"])
        stop = int(request.url.params["endTime"])
        if path.endswith("fundingRate"):
            step = 4 * 3_600_000
            first = cursor + (-cursor) % step
            rows = [
                {"symbol": "XAUUSDT", "fundingTime": at, "fundingRate": "0.00005"}
                for at in range(first, stop + 1, step)
            ][:1000]
            return httpx.Response(200, json=rows)
        step = 86_400_000 if request.url.params["interval"] == "1d" else 3_600_000
        premium = path.endswith("premiumIndexKlines")
        rows = [
            [
                at,
                *(("0.0001",) * 4 if premium else ("2650", "2650", "2650", "2650")),
                "0" if premium else "5",
                at + step - 1,
            ]
            for at in range(cursor, stop + 1, step)
        ][:1000]
        return httpx.Response(200, json=rows)

    return httpx.Client(transport=httpx.MockTransport(response))


def _paxg_fetch(**kwargs) -> str:
    """SYNTHETIC PAXGUSDT Spot candles (flat at 2640)."""
    from trading_platform_api.research.candles import format_candle_csv
    from trading_platform_api.research.fetch import SOURCE_ID

    step = DAY if kwargs["timeframe"] == "1d" else HOUR
    now = kwargs["now"]
    at, rows = kwargs["start"], []
    while at + step <= now:
        ms_at = int(at.timestamp() * 1000)
        step_ms = int(step.total_seconds() * 1000)
        rows.append((ms_at, "2640", "2640", "2640", "2640", "1", ms_at + step_ms - 1))
        at += step
    return format_candle_csv(
        source=SOURCE_ID,
        symbol="PAXGUSDT",
        timeframe=kwargs["timeframe"],
        fetched_at=now,
        rows=rows,
    )


def test_daily_check_fetches_validates_writes_and_evaluates(tmp_path) -> None:
    """End to end on SYNTHETIC responses: the daily-check step writes the
    validated files to the folder the engine will read, and the record is
    FORWARD_TESTING research with the margin file's provenance."""
    from pathlib import Path

    from trading_platform_api.research import daily_check
    from trading_platform_api.research.futures_data import fetch_futures_data
    from trading_platform_api.research.xau_forward import (
        XAU_HISTORY_START,
        XAU_START,
    )

    now = XAU_START + 3 * DAY + 10 * timedelta(minutes=1)
    client = _binance(XAU_HISTORY_START, now)

    def futures_fetch(**kwargs):
        return fetch_futures_data(client=client, pause_seconds=0, **kwargs)

    margin = Path(__file__).parents[2] / "docs/research/data/xau-margin-tiers.json"
    result = daily_check._xau_forward_check(
        now, tmp_path, margin, futures_fetch, _paxg_fetch
    )
    assert result.ready, result.detail
    record = result.evidence
    assert record["stage"] == "FORWARD_TESTING"
    assert record["margin_schedule"]["source"].startswith("https://www.binance.com/")
    assert record["descriptive"]["basis_vs_paxg_close"]["count"] > 0
    assert record["paxg_buy_and_hold_information_only"]["status"] == (
        "INFORMATION_ONLY_NEVER_JUDGED"
    )
    names = sorted(p.name for p in (tmp_path / "um-futures").iterdir())
    assert names == [
        "XAUUSDT_funding_4h.csv",
        "XAUUSDT_klines_1d.csv",
        "XAUUSDT_klines_1h.csv",
        "XAUUSDT_mark_1h.csv",
        "XAUUSDT_premium_1d.csv",
        "XAUUSDT_premium_1h.csv",
    ]


def test_daily_check_writes_nothing_when_a_fetch_fails(tmp_path) -> None:
    from trading_platform_api.research import daily_check
    from trading_platform_api.research.candles import CandleDataError
    from trading_platform_api.research.xau_forward import XAU_START

    def broken(**kwargs):
        raise CandleDataError("synthetic failure")

    result = daily_check._xau_forward_check(
        XAU_START + DAY, tmp_path, None, broken, _paxg_fetch
    )
    assert not result.ready and "unavailable" in result.detail
    assert not (tmp_path / "um-futures").exists()


def test_engine_evaluates_r1_from_the_daily_check_files(
    tmp_path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """PR 2 (#633, owner-answer:xau-r1-engine): the daily check writes the
    validated files and the tier file under <root>/xau-forward; the engine
    reads them and stores a usdm research record (SYNTHETIC responses)."""
    import asyncio
    from pathlib import Path

    from test_signal_engine import FakeStore
    from trading_platform_api import signal_engine_api
    from trading_platform_api.futures_api import ROOT_ENV
    from trading_platform_api.research import daily_check
    from trading_platform_api.research.futures_data import fetch_futures_data
    from trading_platform_api.research.xau_forward import (
        XAU_HISTORY_START,
        XAU_START,
    )

    now = XAU_START + 3 * DAY + 10 * timedelta(minutes=1)
    client = _binance(XAU_HISTORY_START, now)

    def futures_fetch(**kwargs):
        return fetch_futures_data(client=client, pause_seconds=0, **kwargs)

    margin = Path(__file__).parents[2] / "docs/research/data/xau-margin-tiers.json"
    folder = tmp_path / signal_engine_api.XAU_FOLDER
    assert daily_check._xau_forward_check(
        now, folder, margin, futures_fetch, _paxg_fetch
    ).ready
    assert (folder / signal_engine_api.XAU_MARGIN_FILE).read_bytes() == (
        margin.read_bytes()
    )
    monkeypatch.setenv(ROOT_ENV, str(tmp_path))
    assert signal_engine_api.xau_stage(now=now) == (
        "FORWARD_TESTING",
        "REVIEW_POINT_NOT_REACHED",
    )
    store = FakeStore()
    result = asyncio.run(
        signal_engine_api.run_signal_engine(
            object(),
            object(),  # type: ignore[arg-type]
            store,  # type: ignore[arg-type]
            now=now,
            targets=frozenset({("1d", "XAUUSDT")}),
        )
    )
    (item,) = result["items"]
    assert item["status"] == "STORED", item
    assert item["market"] == "usdm" and item["symbol"] == "XAUUSDT"
    assert item["validation_stage"] == "FORWARD_TESTING"
    assert item["actionable"] is False and item["data_fresh"] is True
    assert item["side"] != "SELL"
    # Codex review on #636: the perp costs are stated per item and per market.
    assert item["costs"]["fee_bps_per_side"] == "5"
    assert item["costs"]["slippage_bps_per_side"] == "5"
    assert result["costs_by_market"]["usdm"] == item["costs"]
    assert result["costs"]["market"] == "spot"
    (record,) = store.saved.values()
    assert record.snapshot_id.startswith("usdm-file-sha256:")

    # A stale or missing file fails closed: nothing recorded, stage unverified.
    later = now + 2 * DAY
    assert signal_engine_api.xau_stage(now=later)[0] == "NOT_VALIDATED"
    monkeypatch.setenv(ROOT_ENV, str(tmp_path / "elsewhere"))
    gone = asyncio.run(
        signal_engine_api.run_signal_engine(
            object(),
            object(),  # type: ignore[arg-type]
            FakeStore(),  # type: ignore[arg-type]
            now=now,
            targets=frozenset({("1d", "XAUUSDT")}),
        )
    )
    assert gone["items"][0]["reason_codes"] == ["XAU_FORWARD_DATA_UNAVAILABLE"]


def test_scheduler_refreshes_spot_only() -> None:
    from trading_platform_api.signal_scheduler import engine_instruments

    assert all("XAUUSDT" not in items for items in engine_instruments().values())
