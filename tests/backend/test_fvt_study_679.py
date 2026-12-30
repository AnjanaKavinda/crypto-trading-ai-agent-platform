"""F-VT (#679) part 2: rules, sizing, book, stages, verdicts, selectivity.

Every candle, mark, funding rate, margin tier, ledger row and figure here is
a labelled SYNTHETIC fixture; nothing is real market data and no result here
is an F-VT result. A short SYNTHETIC calendar replaces the real development
and holdout dates (the real validate stage's dates are kept), so the pipeline
runs in seconds. Nothing here runs the study on real data.
"""

from __future__ import annotations

import json
import random
from dataclasses import replace
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

import pytest
from trading_platform_api.research import selectivity
from trading_platform_api.research import statistics_v2 as v2
from trading_platform_api.research import vt_study as study
from trading_platform_api.research import vt_trend as v
from trading_platform_api.research.carry_inputs import MarginSchedule, MarginTier
from trading_platform_api.research.futures_data import HOUR_MS, format_dataset
from trading_platform_api.research.report import StudyError
from trading_platform_api.research.trial_ledger import LedgerError
from trading_platform_api.research.v2_verdict_record import (
    FUTURES_VT_TREND,
    v2_verdict_from_report,
)
from trading_platform_api.research.xs_trend import Bar

D = Decimal
DAY = 24 * HOUR_MS
FETCHED = datetime(2021, 3, 10, tzinfo=UTC)
COMMIT = "b" * 40
P = replace(
    v.PROTOCOL,
    development_start="2021-01-01",
    development_end_exclusive="2021-03-01",
    holdout_start="2020-03-01",
    holdout_end_exclusive="2020-05-01",
    min_development_days=10,
    min_direction_periods=0,
    min_holdout_days=10,
    development_positive_years=0,
    tier_min_trades=3,
    random_filters=50,
)


def git(arguments):
    return COMMIT + "\n" if arguments[0] == "rev-parse" else ""


def margins() -> MarginSchedule:
    """SYNTHETIC tier table (not Binance's)."""
    start, end = datetime(2019, 1, 1, tzinfo=UTC), datetime(2027, 1, 1, tzinfo=UTC)
    tiers = tuple(
        MarginTier(s, start, end, D(0), D(10_000), D("0.0065"), D(0))
        for s in ("BTCUSDT", "ETHUSDT")
    )
    return MarginSchedule("https://example.invalid/synthetic", start, tiers, "0" * 64)


# --------------------------------------------------------------------------
# Rules and sizing


def sig(fast="2", slow="1", ret="0.1", vol="0.01") -> v.Signal:
    return v.Signal(D(fast), D(slow), D(ret), D(vol))


def test_direction_rules_on_fixed_inputs() -> None:
    ema, ts = v.rule("VT-EMA"), v.rule("VT-TS84")
    assert sig("2", "1").direction(ema) == 1
    assert sig("1", "2").direction(ema) == -1
    assert sig("1", "1").direction(ema) == 0  # equal: keeps the current direction
    assert sig(ret="0.05").direction(ts) == 1
    assert sig(ret="-0.05").direction(ts) == -1


def test_signals_use_closed_days_only_and_their_own_windows() -> None:
    closes = {v.ms("2020-01-01") + i * DAY: D(100 + i) for i in range(90)}
    out = v.signals(closes)
    last = v.ms("2020-01-01") + 89 * DAY
    s = out[last + DAY]  # the 00:00 after the last close
    assert s.return_84 == D(189) / D(105) - 1
    window = [D(100 + i) for i in range(59, 90)]
    daily = [b / a - 1 for a, b in zip(window, window[1:])]
    mean = sum(daily) / 30
    assert s.vol_daily == (sum((r - mean) ** 2 for r in daily) / 29).sqrt()
    # No look-ahead: a later close changes nothing at an earlier signal time.
    changed = dict(closes) | {last: D(1)}
    assert v.signals(changed)[last] == out[last]
    del closes[v.ms("2020-01-01") + 40 * DAY]
    with pytest.raises(StudyError, match="gap"):
        v.signals(closes)


def test_notional_at_the_target_and_the_cap() -> None:
    annual = D("0.2")
    daily = annual / D(365).sqrt()
    assert v.Signal(None, None, None, daily).fraction() == D("0.5") * D("0.10") / annual
    low = D("0.05") / D(365).sqrt()  # annual 5% < 10%: the cap binds
    assert v.Signal(None, None, None, low).fraction() == D("0.5")


def test_scores() -> None:
    s = sig("1.1", "1", "0.3", "0.02")
    assert s.score(v.rule("VT-EMA")) == D("0.1") / D("0.02")
    assert s.score(v.rule("VT-TS84")) == D("0.3") / (D("0.02") * D(84).sqrt())


def test_tiers_from_scores_only() -> None:
    cut = v.tier_cutpoints([D(i) for i in range(9)])
    assert cut == (D(3), D(6))
    assert [v.tier(D(x), cut) for x in (2, 3, 5, 6, 8)] == [
        "weak",
        "moderate",
        "moderate",
        "strong",
        "strong",
    ]


# --------------------------------------------------------------------------
# The book on a SYNTHETIC path


def path_price(at: int, symbol: str, flip: bool = False) -> Decimal:
    """SYNTHETIC: a steady uptrend (both coins), optionally down after Feb."""
    day = (at - v.ms("2019-10-01")) / DAY
    drift = D("0.004") if not flip or at < v.ms("2020-04-01") else D("-0.004")
    base = D(100) if symbol == "BTCUSDT" else D(50)
    wiggle = D("0.01") if int(day) % 2 else D("-0.01")
    return (base * (1 + drift) ** int(day) * (1 + wiggle)).quantize(D("0.0001"))


def feeds(start: int, end: int, flip: bool = False) -> dict[str, v.Feed]:
    out = {}
    for symbol in ("BTCUSDT", "ETHUSDT"):
        daily = {
            t: path_price(t + DAY, symbol, flip)
            for t in range(v.ms("2019-10-01"), end, DAY)
        }

        def bars(symbol: str = symbol):
            for t in range(start, end, HOUR_MS):
                p = path_price(t, symbol, flip)
                yield Bar(t, p, p * D("1.001"), p * D("0.999"), p)

        funding = {t: D("0.0001") for t in range(start, end, 8 * HOUR_MS)}
        out[symbol] = v.Feed(daily, bars(), bars(), funding)
    return out


START, END = v.ms("2020-03-02"), v.ms("2020-04-27")  # Mondays


def test_an_always_long_rule_matches_the_benchmark_exactly() -> None:
    bench = v.run_set(feeds(START, END), margins(), START, END, rule=None)
    rule = v.run_set(feeds(START, END), margins(), START, END, rule=v.rule("VT-TS84"))
    assert bench.daily_equity == rule.daily_equity  # paired difference zero
    excess = v2.excess_returns(study._returns(rule), study._returns(bench))
    assert set(excess) == {D(0)}
    assert bench.direction_periods == 0 and bench.resets == 8  # 8 Mondays


def test_monday_resets_trade_only_the_difference() -> None:
    result = v.run_set(feeds(START, END), margins(), START, END, rule=None)
    # Traded notional: two openings, eight small Monday resizes, two closes.
    opening = D("0.5") * D(1000)  # at most 50% of equity per coin
    assert result.ledger.traded_notional < 2 * opening * 2 + D(150)
    assert len(result.coin_weeks) == 14  # 7 full weeks x 2 coins
    week = result.coin_weeks[0]
    assert week["side"] == "long" and week["notional"] > 0
    assert week["result"] == week["pnl"] / week["notional"]


def test_a_direction_change_trades_and_counts_a_period() -> None:
    result = v.run_set(
        feeds(START, END, flip=True), margins(), START, END, rule=v.rule("VT-EMA")
    )
    assert result.direction_periods >= 1
    assert any(week["side"] == "short" for week in result.coin_weeks)


def test_a_mark_gap_while_held_is_counted() -> None:
    data = feeds(START, END)
    btc = data["BTCUSDT"]
    marks = (b for b in btc.marks if b.open_ms != START + 30 * HOUR_MS)
    data["BTCUSDT"] = v.Feed(btc.daily_closes, btc.klines, marks, btc.funding)
    result = v.run_set(data, margins(), START, END, rule=None)
    assert result.unchecked_bars == 1


def test_the_filter_variant_is_flat_in_weak_weeks() -> None:
    cut = (D(10**6), D(10**7))  # every score weak
    result = v.run_set(
        feeds(START, END), margins(), START, END, rule=v.rule("VT-TS84-S"), cut=cut
    )
    assert result.coin_weeks == [] and result.daily_equity[-1][1] == D(1000)
    with pytest.raises(StudyError, match="tiers"):
        v.run_set(feeds(START, END), margins(), START, END, rule=v.rule("VT-EMA-S"))


# --------------------------------------------------------------------------
# Verdicts (steps 1-5)


def hurdle(name: str, kind: str, met: bool) -> dict:
    return {"hurdle": name, "kind": kind, "met": met, "value": 0, "threshold": 0}


ALL_D = [
    hurdle("D_DAYS", "SAMPLE", True),
    hurdle("D_EDGE_LOWER_BOUND", "EDGE", True),
    hurdle("D_MAX_DRAWDOWN", "RISK", True),
    hurdle("D_ANNUALISED_SHARPE", "OTHER", True),
]
ALL_H = [hurdle("H_DAYS", "SAMPLE", True), hurdle("H_NET_RETURN", "RETURN", True)]
CLEAN = [{"liquidation_unchecked_bars": 0}]


def with_missed(hurdles: list[dict], name: str) -> list[dict]:
    return [h | {"met": False} if h["hurdle"] == name else h for h in hurdles]


def dev_status(d, mean="0.001", stressed="0.001", mds80="1.5"):
    return study.development_status(
        d,
        {"mean_daily_net_return": mean},
        {"mean_daily_net_return": stressed},
        runs=CLEAN,
        design_mds80=D(mds80),
        p=P,
    )


def test_verdict_step_by_step() -> None:
    # 1: a mark gap while held.
    gap = study.final_verdict(
        ALL_D, ALL_H, dev_status(ALL_D), runs=[{"liquidation_unchecked_bars": 2}]
    )
    assert (gap.status, gap.reason) == ("UNAVAILABLE", "MARK_GAP_WHILE_HELD")
    # 2: a sample minimum (D or H).
    short = with_missed(ALL_H, "H_DAYS")
    assert study.final_verdict(ALL_D, short, dev_status(ALL_D), runs=CLEAN).status == (
        "UNDERPOWERED"
    )
    # 3: every hurdle met.
    assert study.final_verdict(ALL_D, ALL_H, dev_status(ALL_D), runs=CLEAN).status == (
        "PASS_TO_FORWARD"
    )
    # 4: non-positive mean, or a risk hurdle.
    risk = with_missed(ALL_D, "D_MAX_DRAWDOWN")
    assert dev_status(risk).reason == "RISK_HURDLE_NOT_MET"
    assert dev_status(ALL_D, mean="0").status == "PASS_TO_FORWARD"  # all met first
    edge = with_missed(ALL_D, "D_EDGE_LOWER_BOUND")
    assert dev_status(edge, stressed="-0.001").reason == (
        "NON_POSITIVE_MEAN_AT_STRESSED_COSTS"
    )
    # 5: only the edge test missed: both sides of MDS80.
    assert (
        dev_status(edge, mds80="1.5").reason == "EDGE_GATE_NOT_MET_DESIGN_UNDERPOWERED"
    )
    assert dev_status(edge, mds80="0.9").reason == "EDGE_GATE_NOT_MET"
    assert study.qualifies(dev_status(edge, mds80="1.5"))
    assert not study.qualifies(dev_status(edge, mds80="0.9"))
    # H missed after a full D pass.
    late = with_missed(ALL_H, "H_NET_RETURN")
    assert study.final_verdict(ALL_D, late, dev_status(ALL_D), runs=CLEAN).reason == (
        "H_HURDLE_NOT_MET"
    )


def test_a_filter_needs_its_tests_to_pass() -> None:
    passed = dev_status(ALL_D)
    tier_short = {"status": "INCONCLUSIVE"}
    assert (
        study.final_verdict(
            ALL_D, ALL_H, passed, runs=CLEAN, filter_result=tier_short
        ).reason
        == "TIER_TEST_INCONCLUSIVE"
    )
    assert (
        study.final_verdict(
            ALL_D, ALL_H, passed, runs=CLEAN, filter_result={"status": "FAIL"}
        ).reason
        == "FILTER_NOT_PASSED"
    )
    assert not study.qualifies_positive({"status": "FAIL"})
    assert study.qualifies_positive({"status": "UNDERPOWERED"})


# --------------------------------------------------------------------------
# Selectivity


def weeks(results: list[tuple[str, str]]) -> list[dict]:
    return [{"tier": tier, "result": D(r), "pnl": D(r) * 100} for tier, r in results]


def test_tier_test_minimum_and_bound() -> None:
    few = weeks([("strong", "0.02")] * 2 + [("weak", "-0.01")] * 5)
    assert (
        selectivity.tier_test(few, minimum=3, quantile=D("0.05"), seed=1)["status"]
        == "INCONCLUSIVE"
    )
    rng = random.Random(7)
    data = weeks(
        [("strong", str(D("0.03") + D(rng.randint(-5, 5)) / 1000)) for _ in range(40)]
        + [("weak", str(D("-0.02") + D(rng.randint(-5, 5)) / 1000)) for _ in range(40)]
    )
    result = selectivity.tier_test(data, minimum=30, quantile=D("0.05"), seed=1)
    assert result["status"] == "PASS" and result["lower_bound"] > 0


def test_random_control_is_reproducible_from_its_seed() -> None:
    pnl = [D(x) for x in (5, -3, 2, -4, 1, 6, -2, -1)]
    kept = [True, False, True, False, True, True, False, True]
    a = selectivity.random_filter_control(
        pnl, kept, draws=200, seed=20261212, beat_share=D("0.95")
    )
    b = selectivity.random_filter_control(
        pnl, kept, draws=200, seed=20261212, beat_share=D("0.95")
    )
    assert a == b and a["dropped_trades"] == 3 and a["filter_net_pnl"] == D(13)
    assert a["status"] == "PASS"  # dropping exactly the three biggest losers wins


def test_winners_kept_and_losers_avoided_by_hand() -> None:
    base = [{"pnl": D(x)} for x in (5, -3, 2, -4, 1)]
    kept = [True, False, False, True, True]
    figures = selectivity.kept_and_avoided(base, kept)
    assert figures["winners_kept_share"] == D(2) / D(3)  # kept 5 and 1, dropped 2
    assert figures["losers_avoided_share"] == D(1) / D(2)  # dropped -3, kept -4
    assert figures["trades_kept"] == 3


def test_paired_edge_test() -> None:
    base = [D("0.001"), D("-0.001")] * 20
    better = [x + D("0.002") for x in base]
    result = selectivity.paired_edge_test(
        better, base, mean_block=13, quantile=D("0.05"), seed=1
    )
    assert result["status"] == "PASS" and result["mean_daily_difference"] == D("0.002")


# --------------------------------------------------------------------------
# Stages on SYNTHETIC files


def write_files(root: Path, *, crash: bool = False) -> tuple[Path, Path, Path]:
    """SYNTHETIC two-folder layout (#679) covering the real validate range."""
    daily_root, hourly_root = root / "fvt" / "daily", root / "fvt" / "hourly"
    first_day, first_hour, end = (
        v.ms("2019-12-01"),
        v.ms("2020-02-28"),
        v.ms("2021-03-03"),
    )
    for offset, symbol in enumerate(("BTCUSDT", "ETHUSDT")):
        rng = random.Random(10 + offset)
        price, hours = D(100 + 50 * offset), []
        for at in range(first_day, end, HOUR_MS):
            trend = D("0.0004") if (at // (40 * DAY)) % 2 else D("-0.0004")
            if crash and at >= v.ms("2021-01-01"):
                trend = D("-0.003")
            step = trend + D(rng.randint(-30, 30)) / D(10000)
            close = (price * (1 + step)).quantize(D("0.0001"))
            hours.append((at, price, close))
            price = close
        rows = [
            [
                str(at),
                str(o),
                str(max(o, c) * D("1.001")),
                str(min(o, c) * D("0.999")),
                str(c),
                "10",
                str(at + HOUR_MS - 1),
            ]
            for at, o, c in hours
            if at >= first_hour
        ]
        daily = []
        for k in range(0, len(hours), 24):
            part = hours[k : k + 24]
            o, c = part[0][1], part[-1][2]
            hi = max(max(x[1], x[2]) for x in part) * D("1.001")
            lo = min(min(x[1], x[2]) for x in part) * D("0.999")
            daily.append(
                [
                    str(part[0][0]),
                    str(o),
                    str(hi),
                    str(lo),
                    str(c),
                    "240",
                    str(part[0][0] + DAY - 1),
                ]
            )
        for folder, dataset, interval, body in (
            (daily_root, "klines", "1d", daily),
            (hourly_root, "klines", "1h", rows),
            (hourly_root, "mark", "1h", rows),
        ):
            target = folder / "um-futures"
            target.mkdir(parents=True, exist_ok=True)
            (target / f"{symbol}_{dataset}_{interval}.csv").write_text(
                format_dataset(
                    body,
                    symbol=symbol,
                    dataset=dataset,
                    fetched_at=FETCHED,
                    interval=interval,
                ),
                encoding="utf-8",
                newline="\n",
            )
        funding = [
            [str(at), "0.0001"] for at in range(first_hour, end - HOUR_MS, 8 * HOUR_MS)
        ]
        (hourly_root / "um-futures" / f"{symbol}_funding_8h.csv").write_text(
            format_dataset(
                funding,
                symbol=symbol,
                dataset="funding",
                fetched_at=FETCHED,
                snapped=(0, 0),
            ),
            encoding="utf-8",
            newline="\n",
        )
    tiers = root / "tiers.json"
    tiers.write_text(
        json.dumps(
            {
                "source": "https://example.invalid/synthetic-margin-tiers",
                "retrieved_at": "2021-03-01T00:00:00Z",
                "tiers": [
                    {
                        "symbol": symbol,
                        "effective_from": "2019-01-01T00:00:00Z",
                        "effective_until": "2027-01-01T00:00:00Z",
                        "notional_floor": "0",
                        "notional_cap": "10000",
                        "maintenance_rate": "0.0065",
                        "maintenance_amount": "0",
                    }
                    for symbol in ("BTCUSDT", "ETHUSDT")
                ],
            }
        ),
        encoding="utf-8",
    )
    return daily_root, hourly_root, tiers


def ledger(
    folder: Path, fxs_versions: int = 3, drop_to: int | None = None, filler: int = 0
) -> Path:
    """The shipped ledger without its F-XS, F-VT and #711 rows (its last rows, so the
    chain stays intact), plus SYNTHETIC F-XS rows."""
    from trading_platform_api.research import trial_ledger

    shipped, _ = trial_ledger.load()
    rows = [
        r
        for r in shipped
        if r.protocol_id
        not in (
            "futures-xs-trend",
            "futures-vt-trend",
            "futures-short-term-quality-v1",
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
    if drop_to is not None:
        rows = rows[:drop_to]
    names = [("futures-xs-trend", f"XS-{i}") for i in range(fxs_versions)]
    names += [("synthetic-filler", f"F-{i}") for i in range(filler)]
    for i, (protocol, candidate) in enumerate(names):
        rows.append(
            trial_ledger.next_row(
                rows,
                study_id="futures-xs-trend-v1-synthetic",
                protocol_id=protocol,
                protocol_version="1",
                candidate=candidate,
                strategy_id=f"synthetic-{candidate.lower()}",
                strategy_version="1",
                strategy_sha256=None,
                market="usdm",
                timeframe="1d",
                data_set="SYNTHETIC test row",
                run_date="2026-12-13",
                verdict="FAIL",
                report_sha256=None,
                code_commit=None,
                counts_toward_n=True,
                source="https://github.com/AnjanaKavinda/crypto-trading-ai-agent-platform/issues/516#issuecomment-7441185088",
                note="SYNTHETIC test row, not an F-XS result.",
            )
        )
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / "ledger.jsonl"
    path.write_text(trial_ledger.render(rows), encoding="ascii")
    return path


def run(daily, hourly, tiers, out, stage, **kwargs):
    kwargs.setdefault("ledger_path", ledger(out.parent / "ledger"))
    return study.run_vt_study(
        daily, hourly, out, tiers, repo=Path("."), stage=stage, git=git, p=P, **kwargs
    )


def test_ledger_gate_stops_before_any_computation(tmp_path) -> None:
    daily, hourly, tiers = write_files(tmp_path)
    out = tmp_path / "out"
    with pytest.raises(LedgerError, match="futures-xs-trend is not recorded"):
        run(
            daily,
            hourly,
            tiers,
            out,
            "development",
            ledger_path=ledger(tmp_path / "a", fxs_versions=2, filler=1),
        )
    with pytest.raises(LedgerError, match="at least 24"):
        run(
            daily,
            hourly,
            tiers,
            out,
            "development",
            ledger_path=ledger(tmp_path / "b", drop_to=10),
        )
    assert not out.exists()


def test_development_then_the_holdout_rules(tmp_path, monkeypatch) -> None:
    daily, hourly, tiers = write_files(tmp_path)
    out = tmp_path / "out"
    # Force "no base qualifies" (the SYNTHETIC path's result is not the point).
    monkeypatch.setattr(study, "qualifies", lambda status: False)
    report = run(daily, hourly, tiers, out, "development")
    dev = report["development"]
    assert report["report_type"] == FUTURES_VT_TREND
    assert report["deflated_sharpe_trials"] == 28  # 24 in the ledger + F-VT's 4
    assert dev["candidates"]["VT-EMA"]["costs_1x"]["daily_equity"][0][0] == (
        "2021-01-01T00:00:00Z"
    ), "no development day before 2021-01-01"
    assert set(dev["tiers"]) == {"VT-EMA", "VT-TS84"}
    with pytest.raises(StudyError, match="written once"):
        run(daily, hourly, tiers, out, "development")
    # No base qualified: the development statuses are final, H stays unseen.
    assert report["holdout"]["status"] == "NOT_ALLOWED"
    assert set(report["verdicts"]) == set(v.PROTOCOL.candidates)
    assert report["report_sha256"]
    study.run_validate(daily, hourly, out, repo=Path("."), git=git)
    with pytest.raises(StudyError, match="conditional holdout"):
        run(daily, hourly, tiers, out, "holdout")
    assert not (hourly / study.CLAIM_NAME).exists()


def test_a_filter_is_not_tested_when_its_base_is_not_positive(tmp_path, monkeypatch):
    daily, hourly, tiers = write_files(tmp_path)
    out = tmp_path / "out"
    monkeypatch.setattr(study, "qualifies_positive", lambda status: False)
    report = run(daily, hourly, tiers, out, "development")
    for cid in ("VT-EMA-S", "VT-TS84-S"):
        assert report["development"]["candidates"][cid] == {
            "tested": False,
            "reason": "NOT_TESTED_BASE_NOT_POSITIVE",
        }


def test_the_holdout_needs_validate_and_runs_once(tmp_path, monkeypatch) -> None:
    daily, hourly, tiers = write_files(tmp_path)
    out = tmp_path / "out"
    # Force the conditional rule open (the SYNTHETIC path need not qualify).
    monkeypatch.setattr(study, "qualifies", lambda status: True)
    report = run(daily, hourly, tiers, out, "development")
    assert report["holdout"]["status"] == "NOT_RUN" and report["verdicts"] == {}
    with pytest.raises(StudyError, match="run --stage validate first"):
        run(daily, hourly, tiers, out, "holdout")
    study.run_validate(daily, hourly, out, repo=Path("."), git=git)
    changed = daily / "um-futures" / "ETHUSDT_klines_1d.csv"
    original = changed.read_bytes()
    changed.write_bytes(original + b"\n")
    with pytest.raises(StudyError, match="daily/ETHUSDT/klines_1d"):
        run(daily, hourly, tiers, out, "holdout")
    changed.write_bytes(original)
    held = run(daily, hourly, tiers, out, "holdout")
    assert set(held["verdicts"]) == set(v.PROTOCOL.candidates)
    assert all(item["actionable"] is False for item in held["verdicts"].values())
    assert (
        held["holdout"]["fxs_correlation_information_only"]["status"] == "UNAVAILABLE"
    )
    for cid, item in held["holdout"]["check_b_information_only"].items():
        assert set(item) == {
            "candidate",
            "benchmark",
            "mean_daily_difference",
            "lower_bound",
        }
    assert held["report_sha256"]
    with pytest.raises(StudyError, match="already ran|already claimed"):
        run(daily, hourly, tiers, out, "holdout")


def test_import_refuses_an_altered_or_unrun_report() -> None:
    report = {"report_type": FUTURES_VT_TREND, "provenance": {}}
    with pytest.raises(ValueError):
        v2_verdict_from_report(
            report, report_sha256="0" * 64, recorded_at=datetime.now(UTC)
        )


def test_cli_development_needs_margin_tiers(capsys) -> None:
    from trading_platform_api.research.__main__ import main

    command = [
        "futures-vt",
        "--protocol",
        "futures-vt-trend-v1",
        "--stage",
        "development",
    ]
    assert main(command) == 2
    assert "--margin-tiers is required" in capsys.readouterr().err


def test_import_accepts_a_final_development_report(tmp_path, monkeypatch) -> None:
    """A NOT_ALLOWED report is final and importable (C-109v4, FUTURES_VT_TREND).
    The SYNTHETIC calendar's protocol is swapped for the real one's digest so
    the import's digest checks apply; no real result is involved."""
    from trading_platform_api.research.carry import digest

    daily, hourly, tiers = write_files(tmp_path)
    monkeypatch.setattr(study, "qualifies", lambda status: False)
    report = json.loads(
        json.dumps(
            run(daily, hourly, tiers, tmp_path / "out", "development"), default=str
        )
    )
    report["protocol"] = json.loads(json.dumps(v.PROTOCOL.describe(), default=str))
    report["protocol_sha256"] = v.PROTOCOL.content_sha256
    report["provenance"]["protocol_sha256"] = v.PROTOCOL.content_sha256
    report.pop("report_sha256")
    report["report_sha256"] = digest(report)
    record = v2_verdict_from_report(
        report, report_sha256="1" * 64, recorded_at=datetime.now(UTC)
    )
    assert record.report_kind == FUTURES_VT_TREND
    assert [c.candidate_id for c in record.candidates] == list(v.PROTOCOL.candidates)
    assert record.deflated_sharpe_trials == 28
    report["verdicts"]["VT-EMA"]["status"] = "PASS_TO_FORWARD"
    with pytest.raises(ValueError, match="report_sha256"):
        v2_verdict_from_report(
            report, report_sha256="1" * 64, recorded_at=datetime.now(UTC)
        )
    report["holdout"] = {"status": "NOT_RUN"}
    report.pop("report_sha256")
    report["report_sha256"] = digest(report)
    with pytest.raises(ValueError, match="holdout was not run"):
        v2_verdict_from_report(
            report, report_sha256="1" * 64, recorded_at=datetime.now(UTC)
        )


def test_an_underpowered_development_fails_on_a_missed_holdout_hurdle() -> None:
    """Codex #697: step 5 needs the edge test to be the only miss over D and H."""
    edge = with_missed(ALL_D, "D_EDGE_LOWER_BOUND")
    status = dev_status(edge, mds80="1.5")
    assert status.status == "UNDERPOWERED"
    risk_h = ALL_H + [hurdle("H_MAX_DRAWDOWN", "RISK", False)]
    assert study.final_verdict(edge, risk_h, status, runs=CLEAN).reason == (
        "RISK_HURDLE_NOT_MET"
    )
    other_h = with_missed(ALL_H, "H_NET_RETURN")
    assert study.final_verdict(edge, other_h, status, runs=CLEAN).reason == (
        "H_HURDLE_NOT_MET"
    )
    assert study.final_verdict(edge, ALL_H, status, runs=CLEAN).reason == (
        "EDGE_GATE_NOT_MET_DESIGN_UNDERPOWERED"
    )


def test_an_unusable_fxs_report_is_unavailable_not_an_error(tmp_path) -> None:
    """Codex #697: computed before the claim, and never raises."""
    bad = tmp_path / "fxs.json"
    bad.write_text("{not json", encoding="utf-8")
    assert study._fxs_correlation(bad, {"candidates": {}}, P)["status"] == "UNAVAILABLE"
    bad.write_text(json.dumps({"development": {}}), encoding="utf-8")
    assert study._fxs_correlation(bad, {"candidates": {}}, P)["status"] == "UNAVAILABLE"
