"""#711 part 2: the sealed stage of futures-short-term-quality-v1.

All candles, marks, funding, taker volumes, records and ledger rows here are
SYNTHETIC; nothing is real market data and no result here is a study result.
"""

from __future__ import annotations

import json
from decimal import Decimal
from hashlib import sha256
from pathlib import Path
from typing import Any

import pytest
from test_intraday_futures import PROTOCOL as TEST_IF1
from test_intraday_futures import write_data, write_margins
from test_short_term_711 import COMMIT, add_taker, git
from trading_platform_api.research import intraday_futures as if1
from trading_platform_api.research import short_term as st
from trading_platform_api.research import short_term_sealed as sm
from trading_platform_api.research import trial_ledger
from trading_platform_api.research.carry_inputs import load_margin_schedule
from trading_platform_api.research.report import StudyError

D = Decimal


def record(**overrides: Any) -> dict[str, Any]:
    """A SYNTHETIC graduation record: score taker_1 (strong T3), no filter."""
    value = {
        "study": st.STUDY_ID,
        "graduates": True,
        "ideas_screened": 3,
        "score": {
            "idea": "taker1-base",
            "feature": "taker_1",
            "exit": "base",
            "cuts": ["-0.05", "0.05"],
            "strong": "T3",
            "weak": "T1",
        },
        "filters": [],
        "regime_cuts": {"vol_regime": ["0.8", "1.2"]},
    }
    value.update(overrides)
    return value


def write_record(path: Path, **overrides: Any) -> str:
    path.write_text(json.dumps(record(**overrides)))
    return sha256(path.read_bytes()).hexdigest()


@pytest.fixture
def btc_only(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(st, "COINS", ("BTCUSDT",))


def _data(tmp_path: Path):
    write_data(tmp_path)
    add_taker(tmp_path)
    margins = load_margin_schedule(write_margins(tmp_path / "m.json"), TEST_IF1.symbols)
    checks, problems = if1.preflight(tmp_path, margins, TEST_IF1)
    assert problems == []
    checks["BTCUSDT"]["klines_1h"] = if1.check_file(
        if1.kline_path(tmp_path, "BTCUSDT", "klines", "1h"), "BTCUSDT", "klines", "1h"
    )
    window = if1.SetWindow(
        "sealed", if1._ms(TEST_IF1.development_start), if1._ms(TEST_IF1.holdout_start)
    )
    return checks, margins, window


# -------------------------------------------------------------------- preflight


def test_record_must_match_the_posted_sha_and_graduate(tmp_path: Path) -> None:
    path = tmp_path / "record.json"
    digest = write_record(path)
    assert sm.load_record(path, digest)["graduates"] is True
    with pytest.raises(StudyError, match="posted on #516"):
        sm.load_record(path, "0" * 64)
    nothing = tmp_path / "nothing.json"
    with pytest.raises(StudyError, match="nothing graduated"):
        sm.load_record(nothing, write_record(nothing, graduates=False))


def pre_study_ledger(folder: Path) -> Path:
    """The shipped ledger without this study's own rows and the later Track A
    rows (the last rows, so the chain stays intact): the SYNTHETIC records here
    screen 3 ideas."""
    rows = [
        r
        for r in trial_ledger.load()[0]
        if r.protocol_id
        not in (
            st.STUDY_ID,
            "futures-orderflow-a-v1",
            "futures-sweep-reclaim-v1",
            "futures-crowded-positioning-v1",
            "futures-level-failed-aggression-v1",
            "futures-ofi-l1-v1",
            "practice-signal-targets-v1",
            "futures-orderflow-full-v1",
            "practice-signal-runners-v1",
            "broad-signal-study-v1",
            "hand-paper-record-v1",
            "all-weather-plan-v2",
            "t1-check-coins-v1",
            "t1-new-years-v1",
        )
    ]
    path = folder / "pre-study-ledger.jsonl"
    path.write_text(trial_ledger.render(rows), encoding="ascii")
    return path


def test_trials_are_ledger_plus_screened_ideas(tmp_path: Path) -> None:
    # The shipped ledger holds this study's 10 screened ideas (#711 close) and,
    # after them, Track A's 6 (claude-note:orderflow-a-close): N = 44.
    shipped, _ = trial_ledger.load()
    assert sm.ledger_trials(record(ideas_screened=10)) == 71
    with pytest.raises(StudyError, match="not the record's 3"):
        sm.ledger_trials(record())
    rows, _ = trial_ledger.load(pre_study_ledger(tmp_path))
    assert len(rows) == len(shipped) - 43
    assert (
        sm.ledger_trials(record(), pre_study_ledger(tmp_path))
        == trial_ledger.trial_count(rows) + 3
    )
    own = trial_ledger.next_row(
        rows,
        study_id=st.STUDY_ID,
        protocol_id=st.STUDY_ID,
        protocol_version="1",
        candidate="SYNTHETIC-1",
        strategy_id="synthetic-1",
        strategy_version="1",
        strategy_sha256=None,
        market="usdm",
        timeframe="1h",
        data_set="SYNTHETIC test row",
        run_date="2026-12-13",
        verdict="FAIL",
        report_sha256=None,
        code_commit=None,
        counts_toward_n=True,
        source="https://github.com/AnjanaKavinda/crypto-trading-ai-agent-platform/issues/516#issuecomment-7676986156",
        note="SYNTHETIC test row.",
    )
    path = tmp_path / "ledger.jsonl"
    path.write_text(trial_ledger.render([*rows, own]), encoding="ascii")
    with pytest.raises(StudyError, match="not the record's 3"):
        sm.ledger_trials(record(), path)  # 1 own row, 3 screened ideas
    assert (
        sm.ledger_trials(record(ideas_screened=1), path)
        == trial_ledger.trial_count(rows) + 1
    )


def test_sealed_runs_once_through_a_claim_after_the_preflight(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    data, out = tmp_path / "data", tmp_path / "out"
    data.mkdir()
    path = tmp_path / "record.json"
    digest = write_record(path)
    margins = write_margins(tmp_path / "m.json")
    monkeypatch.setattr(st, "load_margins", lambda *_: None)
    monkeypatch.setattr(sm, "sealed_checks", lambda *_: {})
    monkeypatch.setattr(st, "identity_check", lambda *a, **k: [{"match": True}])
    monkeypatch.setattr(sm, "prepare_base", lambda *a, **k: "PREPARED")
    calls = []

    def fake_evaluate(*args: Any, **kwargs: Any) -> dict[str, Any]:
        assert kwargs["prepared"] == "PREPARED"  # the pre-claim base runs are reused
        assert (data / sm.CLAIM_NAME).exists()  # claimed before any evaluation
        calls.append(args)
        return {"verdict": "UNDERPOWERED", "reasons": ["SAMPLE_MINIMUM_NOT_MET"]}

    monkeypatch.setattr(sm, "evaluate", fake_evaluate)
    report_path = tmp_path / "if1.json"
    # a record that does not match: refused, nothing claimed
    with pytest.raises(StudyError):
        sm.run_sealed(
            data,
            out,
            margins,
            path,
            "0" * 64,
            report_path,
            repo=tmp_path,
            git=git,
            ledger_path=pre_study_ledger(tmp_path),
        )
    assert not (data / sm.CLAIM_NAME).exists()
    report = sm.run_sealed(
        data,
        out,
        margins,
        path,
        digest,
        report_path,
        repo=tmp_path,
        git=git,
        ledger_path=pre_study_ledger(tmp_path),
    )
    assert report["actionable"] is False and report["code_commit"] == COMMIT
    assert json.loads((out / sm.REPORT_NAME).read_text())["verdict"] == "UNDERPOWERED"
    with pytest.raises(StudyError, match="already claimed"):
        sm.run_sealed(
            data,
            out,
            margins,
            path,
            digest,
            report_path,
            repo=tmp_path,
            git=git,
            ledger_path=pre_study_ledger(tmp_path),
        )
    assert len(calls) == 1


# ------------------------------------------------------------- book and tests


def test_book_reproduces_every_replayed_trade(tmp_path: Path, btc_only: None) -> None:
    checks, margins, window = _data(tmp_path)
    trades = st.base_trades(tmp_path, "BTCUSDT", checks["BTCUSDT"], window, margins)
    for level in st.LEVELS:
        run = sm.run_book(
            tmp_path, checks, margins, window, {"BTCUSDT": trades[level]}, level
        )
        assert [(t.entry_ms, t.exit_ms, t.net_return) for t in run.trades] == [
            (t.entry_ms, t.exit_ms, t.net) for t in trades[level]
        ]
        # one equity value per UTC day close in the window, from 1,000 USDT
        days = (window.end_ms - window.start_ms) // sm.DAY_MS
        assert run.daily_equity[0] == D(1000) and len(run.daily_equity) == days + 1
        assert len(run.returns) == days
    subset = {"BTCUSDT": trades["1x"][::2]}
    run = sm.run_book(tmp_path, checks, margins, window, subset, "1x")
    assert len(run.trades) == len(subset["BTCUSDT"])


def test_evaluate_trades_only_the_strong_tier(tmp_path: Path, btc_only: None) -> None:
    checks, margins, window = _data(tmp_path)
    result = sm.evaluate(tmp_path, checks, margins, record(), trials=31, window=window)
    base = result["base"]["1x"]["trades"]
    kept = result["filtered"]["1x"]["trades"]
    tiers = result["tier_test"]["trades"]
    assert kept == tiers["strong"] and base >= kept
    assert result["quantile"] == D("0.05") / 31
    assert result["random_filter_control"]["draws"] == 1000
    # a one-month SYNTHETIC window cannot reach the 100-trade minimum
    assert result["verdict"] == "UNDERPOWERED"
    assert result["reasons"] == ["SAMPLE_MINIMUM_NOT_MET"]
    assert set(result["by_group"]["base"]) == {"regime", "year", "coin", "side"}


def test_tier_test_outcomes() -> None:
    def tier(status: str, strong: str, weak: str, lower: str | None) -> dict[str, Any]:
        return {
            "status": status,
            "mean_result": {"strong": D(strong), "weak": D(weak)},
            "lower_bound": None if lower is None else D(lower),
        }

    assert sm.tier_outcome(tier("INCONCLUSIVE", "0.01", "0", None)) == "UNDERPOWERED"
    assert sm.tier_outcome(tier("FAIL", "0.001", "0.002", "-0.01")) == "FAIL"
    assert sm.tier_outcome(tier("FAIL", "0.003", "0.001", "-0.001")) == "UNDERPOWERED"
    assert sm.tier_outcome(tier("PASS", "0.003", "0.001", "0.0005")) == "PASS"


def good_result(**changes: Any) -> dict[str, Any]:
    one = {
        "trades": 150,
        "days": 1069,
        "mean_daily_net_return": D("0.001"),
        "expectancy": D("0.004"),
        "max_drawdown": D("0.1"),
        "liquidations": 0,
        "annualised_sharpe": D("1.9"),
    }
    value: dict[str, Any] = {
        "filtered": {"1x": dict(one), "1.5x": dict(one)},
        "random_filter_control": {"status": "PASS"},
        "paired_edge_test": {"status": "PASS"},
        "tier_test_outcome": "PASS",
        "edge_lower_bound": D("0.0001"),
    }
    for key, item in changes.items():
        if key == "one":
            value["filtered"]["1x"].update(item)
        else:
            value[key] = item
    return value


def test_verdict_order() -> None:
    assert sm.verdict(good_result()) == ("PASS_TO_FORWARD", [])
    assert (
        sm.verdict(good_result(unavailable="MARK_GAP_WHILE_HELD"))[0] == "UNAVAILABLE"
    )
    assert sm.verdict(good_result(one={"trades": 99})) == (
        "UNDERPOWERED",
        ["SAMPLE_MINIMUM_NOT_MET"],
    )
    # owner-answer:711-sealed 1: Sharpe < 0.5 with positive net is a FAIL
    assert sm.verdict(good_result(one={"annualised_sharpe": D("0.4")})) == (
        "FAIL",
        ["SHARPE_BELOW_0.5"],
    )
    assert sm.verdict(good_result(tier_test_outcome="FAIL")) == ("FAIL", ["TIER_TEST"])
    failing = good_result(
        tier_test_outcome="UNDERPOWERED", random_filter_control={"status": "FAIL"}
    )
    assert sm.verdict(failing) == ("FAIL", ["RANDOM_FILTER_CONTROL"])  # FAIL first
    assert sm.verdict(good_result(tier_test_outcome="UNDERPOWERED")) == (
        "UNDERPOWERED",
        ["TIER_TEST"],
    )
    assert sm.verdict(good_result(edge_lower_bound=D("-0.0001"))) == (
        "UNDERPOWERED",
        ["EDGE_TEST"],
    )
    assert sm.verdict(good_result(one={"max_drawdown": D("0.3"), "liquidations": 1}))[
        1
    ] == [
        "MAX_DRAWDOWN",
        "LIQUIDATION",
    ]


# ------------------------------------------------------- claude-review:716


def test_base_books_are_proven_before_the_claim_and_reused(
    tmp_path: Path, btc_only: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    checks, margins, window = _data(tmp_path)
    real = sm.run_book
    calls: list[str] = []

    def counting(*args: Any, **kwargs: Any) -> sm.BookRun:
        calls.append(args[-1])
        return real(*args, **kwargs)

    monkeypatch.setattr(sm, "run_book", counting)
    prepared = sm.prepare_base(tmp_path, checks, margins, record(), window)
    assert calls == ["1x", "1.5x"] and set(prepared.base_books) == {"1x", "1.5x"}
    sm.evaluate(tmp_path, checks, margins, record(), 31, window, prepared=prepared)
    assert len(calls) == 4  # only the two filtered books are new after the claim

    def broken(*args: Any, **kwargs: Any) -> sm.BookRun:
        raise StudyError("BTCUSDT: the book does not reproduce the replayed trade")

    monkeypatch.setattr(sm, "run_book", broken)
    with pytest.raises(StudyError, match="before the claim"):
        sm.prepare_base(tmp_path, checks, margins, record(), window)
    # wired into run_sealed before the claim: nothing is claimed
    data, out = tmp_path, tmp_path / "out"
    path = tmp_path / "record.json"
    digest = write_record(path)
    monkeypatch.setattr(st, "load_margins", lambda *_: margins)
    monkeypatch.setattr(sm, "sealed_checks", lambda *_: checks)
    monkeypatch.setattr(st, "identity_check", lambda *a, **k: [])
    monkeypatch.setattr(sm, "sealed_window", lambda: window)
    with pytest.raises(StudyError, match="before the claim"):
        sm.run_sealed(
            data,
            out,
            tmp_path / "m.json",
            path,
            digest,
            tmp_path / "if1.json",
            repo=tmp_path,
            git=git,
            ledger_path=pre_study_ledger(tmp_path),
        )
    assert not (data / sm.CLAIM_NAME).exists()


def test_a_failure_after_the_claim_is_recorded_as_unavailable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    data, out = tmp_path / "data", tmp_path / "out"
    data.mkdir()
    path = tmp_path / "record.json"
    digest = write_record(path)
    margins = write_margins(tmp_path / "m.json")
    monkeypatch.setattr(st, "load_margins", lambda *_: None)
    monkeypatch.setattr(sm, "sealed_checks", lambda *_: {})
    monkeypatch.setattr(st, "identity_check", lambda *a, **k: [])
    monkeypatch.setattr(sm, "prepare_base", lambda *a, **k: None)

    def failing(*args: Any, **kwargs: Any) -> dict[str, Any]:
        raise StudyError("ETHUSDT: the book does not reproduce the replayed trade")

    monkeypatch.setattr(sm, "evaluate", failing)
    with pytest.raises(sm.SealedRunFailed, match="recorded as UNAVAILABLE"):
        sm.run_sealed(
            data,
            out,
            margins,
            path,
            digest,
            tmp_path / "if1.json",
            repo=tmp_path,
            git=git,
            ledger_path=pre_study_ledger(tmp_path),
        )
    assert (data / sm.CLAIM_NAME).exists()  # the run is spent ...
    report = json.loads((out / sm.REPORT_NAME).read_text())  # ... and recorded
    assert report["verdict"] == "UNAVAILABLE"
    assert report["reasons"] == [
        "POST_CLAIM_ERROR: ETHUSDT: the book does not reproduce the replayed trade"
    ]
    assert report["actionable"] is False and "margin_file" in report["inputs"]
