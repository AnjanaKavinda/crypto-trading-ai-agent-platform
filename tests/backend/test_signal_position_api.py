"""Focused tests for the signal position view (#516 owner-answer:signal-boxes-api).

Every candle, signal, outcome, ledger row and report here is a labelled
SYNTHETIC fixture; nothing is real market data and no figure is a research
result.
"""

from __future__ import annotations

import hashlib
import json
import os
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path

import pytest
from test_signal_outcome import FakeOutcomes
from test_signal_outcome import FakeSpot as BarsSpot
from test_signal_record import signal
from test_signals_api import FakeSignalStore
from test_spot_research_api import client_for
from trading_platform_api import signal_position
from trading_platform_api.research.backtest import CostAssumptions
from trading_platform_api.research.candles import Candle
from trading_platform_api.research.engine_registry import ENGINE_REGISTRY
from trading_platform_api.research.indicators import ema, sma
from trading_platform_api.research.signal_engine import evaluate_latest
from trading_platform_api.research.signal_outcome import trade_outcome
from trading_platform_api.research.signal_record import SignalRecord
from trading_platform_api.research.strategy import (
    BbReversion1d,
    EmaCross1d,
    EmaTrendAtrStop,
    Sma200LongCash,
    TrendDailyRegime,
)
from trading_platform_api.research.trial_ledger import (
    LEDGER_PATH,
    load,
    next_row,
    render,
)
from trading_platform_api.signal_position import (
    Unavailable,
    position_view,
)
from trading_platform_api.signal_position import (
    tested_expectations as expectations,
)

D = Decimal
DAY = timedelta(days=1)
START = datetime(2025, 1, 1, tzinfo=UTC)
COSTS = CostAssumptions()
TAG = ("ABOVE_200D", "MID", "f" * 64)
ORIGIN = "http://127.0.0.1:5173"
SOURCE = "https://github.com/AnjanaKavinda/crypto-trading-ai-agent-platform/issues/516#issuecomment-1"

# Pinned before exit_rule_text / exit_level were added (equal to the trial
# ledger's strategy_sha256 for each of these versions).
PINNED_SHA256 = {
    "bb-reversion-1d": "eaff160d8ee0aa816f84192f6cf6094f959845f5a9590d9e8fe6934d2d87dcc7",  # pragma: allowlist secret
    "donchian-20-10": "66d97a098038738242ef34a5c241722ac8c3f95fd7151418e5bf3ed6e385b5e5",  # pragma: allowlist secret
    "ema-cross-1d": "f0f80642028d59e360ed34f26cb287275c7665016524e08b12f3817be44fbfb2",  # pragma: allowlist secret
    "ema-trend-atr-stop": "534253499a2fd5e5dc605b7c7c0f5dcac4a59c1a14ac11f75ac85bc169b05e9a",  # pragma: allowlist secret
    "range-reversion-4h": "e6d0f9456ab8f12ad7da67d5661b41e89c80e5c5af30a1ef79f440f80878e466",  # pragma: allowlist secret
    "rsi2-uptrend": "f1632b2d1597efc0afe6d9e7f30a48a2f6503164a25f199e8c9807e568402fd4",  # pragma: allowlist secret
    "sma200-long-cash": "43bf4e3d9aa3578cf345294bac09885a35ebb4f088ebdeb054820fe726bd820a",  # pragma: allowlist secret
    "sma200-voltarget": "7a983cb1b3b0b42e0a711207b02f04cd5f8e841238957f6140d30602e10caae6",  # pragma: allowlist secret
    "trend-daily-regime": "1d9e6f419db69d9a8c719c2d29219bcb7117a797c8acd38a9e60603cfc4fbee2",  # pragma: allowlist secret
    "tsmom-28d": "8e8b0fef401121512479e3fbcfd8d5690d496344ba825d65e53343bec15baa68",  # pragma: allowlist secret
    "tsmom-84d": "43ed5939b37bb113ea69d094ae3f8f340be51ee1325c29d266d172a81fc924b4",  # pragma: allowlist secret
}


def bar(
    index: int, close: object, *, open_: object = None, low: object = None
) -> Candle:
    """SYNTHETIC daily candle ``index`` days after START (range +/- 1)."""
    c = D(str(close))
    o = c if open_ is None else D(str(open_))
    lo = min(o, c) - 1 if low is None else D(str(low))
    return Candle(START + DAY * index, o, max(o, c) + 1, lo, c, D(1))


def now_after(candles: tuple[Candle, ...]) -> datetime:
    """A moment at which the last candle is the latest closed one."""
    return candles[-1].open_time + DAY + timedelta(hours=1)


def buy_at(strategy: object, candles: tuple[Candle, ...], index: int) -> SignalRecord:
    history = candles[: index + 1]
    record = evaluate_latest(
        strategy,  # type: ignore[arg-type]
        market="spot",
        symbol="BTCUSDT",
        timeframe="1d",
        candles=history,
        data_quality_status="VALID",
        snapshot_id="synthetic",
        stage="FAIL",
        stage_reason=None,
        costs=COSTS,
        now=now_after(history),
    )
    assert record.side == "BUY"
    return record


def rising(count: int) -> tuple[Candle, ...]:
    """SYNTHETIC steadily rising closes: C1 enters at its first tradable bar."""
    return tuple(bar(i, 100 + i, open_=100 + i - D("0.5")) for i in range(count))


def ema_cross(count: int) -> tuple[Candle, ...]:
    """SYNTHETIC: flat 100 for 60 bars, then rising: EMA20 crosses EMA50 at 60."""
    return tuple(bar(i, 100 if i < 60 else 100 + (i - 59)) for i in range(count))


def bb_drop(after: list[object]) -> tuple[Candle, ...]:
    """SYNTHETIC: flat 100 for 30 bars, a drop to 90 at bar 30 (below the lower
    band), then the given closes."""
    flat = [bar(i, 100) for i in range(30)]
    drop = [bar(30, 90, open_=100, low=89)]
    rest = [
        bar(31 + n, close, open_=90 if n == 0 else None)
        for n, close in enumerate(after)
    ]
    return tuple(flat + drop + rest)


# ------------------------------------------------------------------ position


def test_buy_awaits_entry_until_the_next_candle_is_validated() -> None:
    strategy = Sma200LongCash()
    candles = rising(200)
    record = buy_at(strategy, candles, 199)
    view = position_view(record, strategy, candles, None, now=now_after(candles))
    assert view["status"] == "AWAITING_ENTRY"
    assert view["entry"] is None and view["open"] is None and view["exit"] is None
    stale = position_view(record, strategy, candles, None, now=now_after(candles) + DAY)
    assert (stale["status"], stale["reason"]) == ("UNAVAILABLE", "DATA_STALE")
    missing = position_view(
        record, strategy, Unavailable("DATA_NOT_VALID"), None, now=now_after(candles)
    )
    assert (missing["status"], missing["reason"]) == ("UNAVAILABLE", "DATA_NOT_VALID")


def test_open_stopless_position_with_a_price_level_exit() -> None:
    strategy = Sma200LongCash()
    candles = rising(205)
    record = buy_at(strategy, candles, 199)
    view = position_view(record, strategy, candles, None, now=now_after(candles))
    assert view["status"] == "OPEN", view
    entry, held = view["entry"], view["open"]
    fill = candles[200].open * D("1.0005")
    assert entry["entry_time"] == candles[200].open_time.isoformat()
    assert D(entry["entry_fill"]) == fill
    assert entry["stopless"] is True
    assert entry["stop_at_fill"] is None and entry["r_levels"] is None
    assert held["bars_held"] == 5
    units = (1 - D("0.001")) / fill
    assert D(held["unrealised_return"]) == units * candles[-1].close - 1
    assert "entry costs only" in held["unrealised_label"]
    level = sma([c.close for c in candles], 200)[-1]
    assert D(held["rule_exit_level"]) == level
    assert held["rule_exit_level_candle_open_time"] == candles[-1].open_time.isoformat()
    assert held["rule_exit_reason"] is None and held["rule_indicators_now"] is None
    assert held["trailing_stop_now"] is None
    assert held["exit_pending_next_open"] is False


def test_open_position_with_stop_r_levels_and_middle_band_level() -> None:
    strategy = BbReversion1d()
    candles = bb_drop([90, 91, 92])
    record = buy_at(strategy, candles, 30)
    view = position_view(record, strategy, candles, None, now=now_after(candles))
    assert view["status"] == "OPEN", view
    entry = view["entry"]
    fill = D(90) * D("1.0005")
    distance = strategy.signals(candles).stop_distance[30]
    assert distance is not None
    assert D(entry["entry_fill"]) == fill
    assert D(entry["stop_at_fill"]) == fill - distance
    assert D(entry["stop_distance_at_fill"]) == distance
    assert entry["r_levels"] == {
        "1R": str(fill + distance),
        "2R": str(fill + 2 * distance),
    }
    assert entry["r_levels_label"] == "reference, not a target"
    assert entry["target_level_at_fill"] is None
    middle = sma([c.close for c in candles], 20)[-1]
    assert D(view["open"]["rule_exit_level"]) == middle


def test_two_average_cross_is_not_a_price_level() -> None:
    strategy = EmaCross1d()
    candles = ema_cross(64)
    record = buy_at(strategy, candles, 60)
    view = position_view(record, strategy, candles, None, now=now_after(candles))
    assert view["status"] == "OPEN", view
    held = view["open"]
    closes = [c.close for c in candles]
    assert held["rule_exit_level"] is None
    assert held["rule_exit_reason"] == "NOT_A_PRICE_LEVEL"
    assert held["rule_indicators_now"] == {
        "EMA20": str(ema(closes, 20)[-1]),
        "EMA50": str(ema(closes, 50)[-1]),
    }


def test_trailing_stop_for_trend_daily_regime() -> None:
    strategy = TrendDailyRegime()
    count = 216
    candles = tuple(
        bar(i, 100 if i < 210 else 102 + 3 * (i - 210)) for i in range(count)
    )
    record = buy_at(strategy, candles, 210)
    view = position_view(record, strategy, candles, None, now=now_after(candles))
    assert view["status"] == "OPEN", view
    signals = strategy.signals(candles)
    stop = D(view["entry"]["stop_at_fill"])
    expected, highest = stop, D(0)
    for index in range(211, count):
        highest = max(highest, candles[index].close)
        trail = signals.trail_distance[index]  # type: ignore[index]
        assert trail is not None
        expected = max(expected, highest - trail)
    assert D(view["open"]["trailing_stop_now"]) == expected > stop
    assert view["open"]["trailing_stop_label"].startswith("trailed stop")
    assert view["open"]["rule_exit_reason"] == "NOT_A_PRICE_LEVEL"


def test_closed_comes_from_the_stored_outcome() -> None:
    strategy = BbReversion1d()
    candles = bb_drop([90, 91, 101, 101, 101])  # back above the middle band
    record = buy_at(strategy, candles, 30)
    stored = trade_outcome(record, strategy, candles, TAG, now=now_after(candles))
    assert stored.exit_reason == "SIGNAL_EXIT"
    view = position_view(record, strategy, candles, stored, now=now_after(candles))
    assert view["status"] == "CLOSED"
    assert view["exit"] == {
        "source": "C-111",
        "outcome_content_sha256": stored.content_sha256,
        "outcome": "EXITED_BY_RULE",
        "exit_reason": "SIGNAL_EXIT",
        "exit_time": stored.exit_time.isoformat(),  # type: ignore[union-attr]
        "exit_fill": str(stored.exit_fill),
        "bars_held": stored.bars_held,
        "net_return": str(stored.net_return),
    }
    assert D(view["entry"]["entry_fill"]) == stored.entry_fill
    assert view["entry"]["stop_at_fill"] is not None and view["levels_reason"] is None
    no_candles = position_view(
        record, strategy, Unavailable("DATA_NOT_VALID"), stored, now=now_after(candles)
    )
    assert no_candles["status"] == "CLOSED"
    assert no_candles["levels_reason"] == "DATA_NOT_VALID"
    assert no_candles["entry"]["entry_fill"] == str(stored.entry_fill)
    assert "stop_at_fill" not in no_candles["entry"]
    # Without a stored outcome the replay's exit is not served as CLOSED.
    pending = position_view(record, strategy, candles, None, now=now_after(candles))
    assert (pending["status"], pending["reason"]) == (
        "UNAVAILABLE",
        "EXITED_OUTCOME_NOT_STORED",
    )


def test_non_buy_sides_have_no_position() -> None:
    strategy = EmaCross1d()
    short = signal(
        market="usdm", side="SELL", simulated_entry=D(100), simulated_stop=D(104)
    )
    assert position_view(short, strategy, (), None, now=START)["reason"] == (
        "NO_SHORT_ENTRIES_IN_ENGINE"
    )
    flat = signal(
        side="NO_TRADE",
        simulated_entry=None,
        simulated_stop=None,
        simulated_size_fraction=None,
        reason_codes=("NO_ENTRY_SIGNAL",),
    )
    assert position_view(flat, strategy, (), None, now=START)["reason"] == (
        "NOT_AN_ENTRY_SIGNAL"
    )


# ---------------------------------------------------------- strategy facts


def test_every_strategy_has_exit_rule_text_and_an_unchanged_digest() -> None:
    rows, _ = load(LEDGER_PATH)
    ledger = {(r.strategy_id, r.strategy_version): r.strategy_sha256 for r in rows}
    strategies = [entry.strategy for entry in ENGINE_REGISTRY] + [EmaTrendAtrStop()]
    for strategy in strategies:
        text = strategy.exit_rule_text()  # type: ignore[attr-defined]
        assert text.startswith("exit at the next open"), strategy.strategy_id
        assert strategy.content_sha256 == PINNED_SHA256[strategy.strategy_id]
        assert ledger[(strategy.strategy_id, str(strategy.version))] == (
            strategy.content_sha256
        )
    assert EmaCross1d().exit_rule_text() == (
        "exit at the next open after EMA20 crosses below EMA50"
    )
    assert "or after 20 bars held" in BbReversion1d().exit_rule_text()


# ---------------------------------------------------- tested expectations


def report_files(tmp_path: Path, sha: str) -> tuple[Path, Path, str]:
    """A SYNTHETIC tournament-shaped report and a ledger row recording it."""
    stats = {
        "trades": 40,
        "wins": 14,
        "win_rate": "0.35",
        "expectancy": "0.012",
        "average_win": "0.09",
        "average_loss": "-0.03",
        "profit_factor": "1.6",
        "average_r": "0.4",
    }
    report = {
        "report_type": "SYNTHETIC",
        "protocol": {
            "development_start": "2021-09-30",
            "development_end": "2025-05-11",
        },
        "candidates": [
            {
                "candidate_id": "C2",
                "strategy": {"content_sha256": sha},
                "sets": {
                    "S1": {"symbols": ["BTCUSDT"], "pooled": stats, "start": "a"},
                    "S5": {"symbols": ["PAXGUSDT"], "pooled": {**stats, "trades": 12}},
                },
            }
        ],
    }
    reports = tmp_path / "research-output"
    (reports / "nested").mkdir(parents=True)
    path = reports / "nested" / "synthetic-report.json"
    path.write_text(json.dumps(report), encoding="utf-8")
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    ledger = tmp_path / "ledger.jsonl"
    row = next_row(
        [],
        study_id="synthetic-study",
        protocol_id="synthetic",
        protocol_version="1",
        candidate="C2",
        strategy_id="ema-cross-1d",
        strategy_version="1",
        strategy_sha256=sha,
        market="spot",
        timeframe="1d",
        data_set="SYNTHETIC",
        run_date="2026-01-01",
        verdict="FAIL",
        report_sha256=digest,
        code_commit=None,
        counts_toward_n=True,
        source=SOURCE,
    )
    ledger.write_text(render([row]), encoding="ascii")
    return ledger, reports, digest


def test_expectations_come_from_the_recorded_report(tmp_path: Path) -> None:
    sha = "c" * 64
    ledger, reports, digest = report_files(tmp_path, sha)
    record = signal(strategy_sha256=sha)
    found = expectations(record, ledger_path=ledger, reports_dir=str(reports))
    assert found["status"] == "AVAILABLE", found
    assert (found["trades"], found["win_rate"], found["expectancy"]) == (
        40,
        "0.35",
        "0.012",
    )
    assert (found["average_win"], found["average_loss"]) == ("0.09", "-0.03")
    assert found["report_sha256"] == digest
    assert found["report_path"] == "nested/synthetic-report.json"
    assert found["set"] == "S1" and found["candidate_id"] == "C2"
    assert found["period"] == {
        "development_start": "2021-09-30",
        "development_end": "2025-05-11",
    }
    gold = expectations(
        signal(strategy_sha256=sha, symbol="PAXGUSDT"),
        ledger_path=ledger,
        reports_dir=str(reports),
    )
    assert (gold["set"], gold["trades"]) == ("S5", 12)

    def reason(record: SignalRecord = record, folder: str = str(reports)) -> str:
        return str(
            expectations(record, ledger_path=ledger, reports_dir=folder)["reason"]
        )

    assert reason(folder="") == "REPORTS_FOLDER_NOT_CONFIGURED"
    assert reason(folder=str(tmp_path / "absent")) == "REPORTS_FOLDER_NOT_FOUND"
    assert reason(signal(strategy_sha256="d" * 64)) == "NO_RECORDED_REPORT"
    assert reason(signal(strategy_sha256=sha, market="usdm")) == "NO_RECORDED_REPORT"
    assert (
        reason(signal(strategy_sha256=sha, symbol="ETHUSDT")) == "SYMBOL_NOT_IN_REPORT"
    )
    empty = tmp_path / "empty"
    empty.mkdir()
    assert reason(folder=str(empty)) == "REPORT_FILE_NOT_FOUND"


def test_a_report_changed_after_hashing_or_without_the_candidate(
    tmp_path: Path,
) -> None:
    sha = "c" * 64
    ledger, reports, _ = report_files(tmp_path, sha)
    record = signal(strategy_sha256=sha)
    path = reports / "nested" / "synthetic-report.json"
    assert (
        expectations(record, ledger_path=ledger, reports_dir=str(reports))["status"]
        == "AVAILABLE"
    )
    # Same size and modification time, different bytes: the cached hash is
    # stale, and the re-check on the parsed bytes fails closed.
    stat = path.stat()
    data = path.read_bytes()
    path.write_bytes(data.replace(b'"0.35"', b'"0.95"'))
    os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns))
    changed = expectations(record, ledger_path=ledger, reports_dir=str(reports))
    assert changed["reason"] == "REPORT_SHA256_MISMATCH"
    signal_position._HASHES.clear()
    other_ledger, other_reports, _ = report_files(tmp_path / "other", "e" * 64)
    missing = expectations(
        record, ledger_path=other_ledger, reports_dir=str(other_reports)
    )
    assert missing["reason"] == "NO_RECORDED_REPORT"
    # A ledger row for this strategy pointing at a report without it.
    lines = other_ledger.read_text(encoding="ascii").replace("e" * 64, sha)
    other_ledger.write_text(lines, encoding="ascii")
    absent = expectations(
        record, ledger_path=other_ledger, reports_dir=str(other_reports)
    )
    assert absent["reason"] == "CANDIDATE_NOT_IN_REPORT"


# ---------------------------------------------------------------------- API


def test_api_serves_the_position_locally(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from trading_platform_api import signals_api

    candles = ema_cross(64)
    fixed = now_after(candles)

    class Frozen(datetime):
        @classmethod
        def now(cls, tz: object = None) -> datetime:  # type: ignore[override]
            return fixed

    monkeypatch.setattr(signals_api, "datetime", Frozen)
    monkeypatch.setenv(signal_position.REPORTS_DIR_ENV, str(tmp_path / "absent"))
    record = buy_at(EmaCross1d(), candles, 60)
    store = FakeSignalStore([record])
    with client_for(BarsSpot(candles), allowed_origin=ORIGIN) as client:  # type: ignore[arg-type]
        client.app.state.signal_store = store  # type: ignore[attr-defined]
        client.app.state.signal_outcome_store = FakeOutcomes()  # type: ignore[attr-defined]
        response = client.get(f"/api/signals/{record.signal_id}/position")
        assert response.status_code == 200, response.text
        assert response.headers["cache-control"] == "no-store"
        body = response.json()
        assert set(body) == {
            "label",
            "notice",
            "simulation_label",
            "computed_at",
            "signal",
            "strategy",
            "position",
            "tested_expectations",
            "authority",
        }
        assert body["label"] == "SIMULATED RESEARCH EVIDENCE - NOT AN ORDER"
        assert body["notice"] == "RESEARCH — not an order"
        assert body["simulation_label"] == "SIMULATED"
        assert body["strategy"]["stopless"] is True
        assert body["strategy"]["target_defined"] is False
        assert body["strategy"]["exit_rule_text"] == EmaCross1d().exit_rule_text()
        assert body["position"]["status"] == "OPEN"
        assert body["position"]["open"]["rule_exit_reason"] == "NOT_A_PRICE_LEVEL"
        assert body["tested_expectations"]["reason"] == "REPORTS_FOLDER_NOT_FOUND"
        assert body["authority"]["execution_authorized"] is False
        missing = client.get(
            "/api/signals/00000000-0000-5000-8000-000000000000/position"
        )
        assert (missing.status_code, missing.json()["code"]) == (
            404,
            "SIGNAL_NOT_FOUND",
        )
        assert client.get("/api/signals/not-a-uuid/position").status_code == 422
        client.app.state.signal_outcome_store = None  # type: ignore[attr-defined]
        unstored = client.get(f"/api/signals/{record.signal_id}/position").json()
        assert unstored["position"]["reason"] == "OUTCOME_STORAGE_UNAVAILABLE"
