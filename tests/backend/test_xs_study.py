"""Focused tests for the F-XS study runner (#662): stages, fail-closed checks
and Amendment 1 verdicts.

All candles, marks, funding and margin tiers are labelled SYNTHETIC fixtures
written to a temporary directory; nothing is real market data and no result
here is an F-XS result. The real protocol's dates are replaced by a short
SYNTHETIC calendar so the pipeline runs in seconds. Nothing here runs the
study on real data.
"""

from __future__ import annotations

import json
import random
from dataclasses import replace
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

import pytest
from trading_platform_api.research import xs_study as study
from trading_platform_api.research import xs_trend as x
from trading_platform_api.research.futures_data import HOUR_MS, format_dataset
from trading_platform_api.research.provenance import ProvenanceError
from trading_platform_api.research.report import StudyError
from trading_platform_api.research.trial_ledger import LedgerError

D = Decimal
DAY = 24 * HOUR_MS
SYMBOLS = x.SYMBOLS[:6]
WARM, LAST = "2025-05-01", "2025-10-21"
P = replace(
    x.PROTOCOL,
    symbols=SYMBOLS,
    warmup_start=WARM,
    development_start="2025-09-01",
    development_end_exclusive="2025-10-06",
    holdout_start="2025-10-06",
    holdout_end_exclusive="2025-10-20",
    bootstrap_resamples=300,
    min_development_days=10,
    min_development_rebalances=3,
)
FETCHED = datetime(2025, 11, 1, tzinfo=UTC)
COMMIT = "a" * 40


def git(commit: str = COMMIT, status: str = ""):
    def run(arguments):
        return commit + "\n" if arguments[0] == "rev-parse" else status

    return run


def write_data(root: Path, *, holdout_shift: D = D(0)) -> None:
    """SYNTHETIC research-data/futures layout for six perpetuals."""
    folder = root / "um-futures"
    folder.mkdir(parents=True, exist_ok=True)
    start, end = x.ms(WARM), x.ms(LAST)
    holdout = x.ms(P.holdout_start)
    for offset, symbol in enumerate(SYMBOLS):
        rng = random.Random(100 + offset)
        price, hours = D(50 + 10 * offset), []
        for at in range(start, end, HOUR_MS):
            step = D(rng.randint(-40, 40 + offset * 4)) / D(10000)
            close = (price * (1 + step)).quantize(D("0.0001"))
            shift = holdout_shift if at >= holdout else D(0)
            o, c = price + shift, close + shift
            hours.append([at, o, max(o, c) * D("1.001"), min(o, c) * D("0.999"), c])
            price = close
        hourly = [
            [
                str(h[0]),
                *(str(v.quantize(D("0.0001"))) for v in h[1:]),
                "10",
                str(h[0] + HOUR_MS - 1),
            ]
            for h in hours
        ]
        daily = []
        for k in range(0, len(hours), 24):
            part = hours[k : k + 24]
            daily.append(
                [
                    str(part[0][0]),
                    str(part[0][1].quantize(D("0.0001"))),
                    str(max(h[2] for h in part).quantize(D("0.0001"))),
                    str(min(h[3] for h in part).quantize(D("0.0001"))),
                    str(part[-1][4].quantize(D("0.0001"))),
                    "240",
                    str(part[0][0] + DAY - 1),
                ]
            )
        extra = (
            {
                "listed_at": "2025-04-30T10:00:00Z",
                "first_candle": f"{WARM}T00:00:00Z",
                "funding_interval_source": "binance-fundingInfo",
            }
            if symbol == "DOGEUSDT"  # a listed research perpetual (E11b metadata)
            else None
        )
        for dataset, interval, rows in (
            ("klines", "1h", hourly),
            ("mark", "1h", hourly),
            ("klines", "1d", daily),
        ):
            document = format_dataset(
                rows,
                symbol=symbol,
                dataset=dataset,
                fetched_at=FETCHED,
                extra=extra,
                interval=interval,
            )
            (folder / f"{symbol}_{dataset}_{interval}.csv").write_text(
                document, encoding="utf-8", newline="\n"
            )
        funding = [[str(at), "0.0001"] for at in range(start, end, 8 * HOUR_MS)]
        document = format_dataset(
            funding,
            symbol=symbol,
            dataset="funding",
            fetched_at=FETCHED,
            snapped=(0, 0),
            extra=extra,
        )
        (folder / f"{symbol}_funding_8h.csv").write_text(
            document, encoding="utf-8", newline="\n"
        )


def write_margins(path: Path) -> Path:
    """SYNTHETIC carry-format tier file (not Binance's values)."""
    path.write_text(
        json.dumps(
            {
                "source": "https://example.invalid/synthetic-margin-tiers",
                "retrieved_at": "2025-11-01T00:00:00Z",
                "tiers": [
                    {
                        "symbol": symbol,
                        "effective_from": "2025-01-01T00:00:00Z",
                        "effective_until": "2027-01-01T00:00:00Z",
                        "notional_floor": "0",
                        "notional_cap": "50000",
                        "maintenance_rate": "0.0065",
                        "maintenance_amount": "0",
                    }
                    for symbol in SYMBOLS
                ],
            }
        ),
        encoding="utf-8",
    )
    return path


def setup(tmp_path: Path, **kwargs) -> tuple[Path, Path, Path]:
    data, out = tmp_path / "data", tmp_path / "out"
    write_data(data, **kwargs)
    return data, out, write_margins(tmp_path / "tiers.json")


def ledger_with_if1(folder: Path, versions: int = 6) -> Path:
    """The shipped ledger WITHOUT its IF1, F-XS, F-VT and #711 rows, plus ``versions``
    SYNTHETIC IF1 rows (not IF1's result), so each test controls the owner's
    gate (IF1 recorded before F-XS runs). Those rows are the shipped
    ledger's last rows, so the remaining chain is intact."""
    from trading_platform_api.research import trial_ledger

    shipped, _ = trial_ledger.load()
    rows = [
        row
        for row in shipped
        if row.protocol_id
        not in (
            "intraday-futures-v1",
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
    tests = [(r, i) for r in ("I1", "I2", "I3") for i in ("15m", "1h")][:versions]
    for rule, interval in tests:
        rows.append(
            trial_ledger.next_row(
                rows,
                study_id="intraday-futures-v1-synthetic",
                protocol_id="intraday-futures-v1",
                protocol_version="1",
                candidate=f"{rule}-{interval}",
                strategy_id=f"synthetic-{rule.lower()}-{interval}",
                strategy_version="1",
                strategy_sha256=None,
                market="usdm",
                timeframe=interval,
                data_set="SYNTHETIC test row",
                run_date="2026-12-11",
                verdict="FAIL",
                report_sha256=None,
                code_commit=None,
                counts_toward_n=True,
                source="https://github.com/AnjanaKavinda/crypto-trading-ai-agent-platform/issues/516#issuecomment-7441185088",
                note="SYNTHETIC test row, not an IF1 result.",
            )
        )
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / "ledger.jsonl"
    path.write_text(trial_ledger.render(rows), encoding="ascii")
    return path


def run(data: Path, out: Path, tiers: Path, stage: str, **kwargs):
    kwargs.setdefault("git", git())
    kwargs.setdefault("ledger_path", ledger_with_if1(data.parent / "ledger"))
    return study.run_xs_study(
        data, out, tiers, repo=Path("."), stage=stage, p=P, **kwargs
    )


# ------------------------------------------------------------------ stages


def test_development_then_one_claimed_holdout(tmp_path: Path) -> None:
    data, out, tiers = setup(tmp_path)
    dev = run(data, out, tiers, "development")
    assert dev["verdicts"] == {} and dev["holdout"]["status"] == "NOT_RUN"
    block = dev["provenance"]
    assert block["code_commit"] == COMMIT and block["dirty"] is False
    assert len(block["inputs"]) == len(SYMBOLS) * 4 + 1  # 4 files each + margins
    # N read from the ledger at run time: 15 shipped + 6 IF1 rows, plus F-XS's 3.
    assert (block["ledger_n"], dev["deflated_sharpe_trials"]) == (21, 24)
    assert set(dev["development"]["candidates"]) == {"XS-28", "XS-84", "XS-28v"}
    sample = dev["development"]["candidates"]["XS-28"]["costs_1x"]
    assert sample["rebalances"] == 5 and sample["days"] == 35
    assert "bootstrap_lower_bound" in sample and "deflated_sharpe" in sample
    # owner-answer:fxs-build-details (a): shown, information only, never a hurdle.
    assert sample["max_drawdown_1h_mark_information_only"] >= sample["max_drawdown"]
    assert (out / "futures-xs-trend-v1.md").exists()
    with pytest.raises(StudyError, match="written once"):
        run(data, out, tiers, "development")
    copy = tmp_path / "copy"
    copy.mkdir()
    (copy / "futures-xs-trend-v1.json").write_text(
        (out / "futures-xs-trend-v1.json").read_text("utf-8"), encoding="utf-8"
    )
    final = run(data, out, tiers, "holdout")
    assert (data / study.CLAIM_NAME).exists()
    assert set(final["verdicts"]) == {"XS-28", "XS-84", "XS-28v"}
    for item in final["verdicts"].values():
        assert item["status"] in (
            "PASS_TO_FORWARD",
            "FAIL",
            "UNDERPOWERED",
            "UNAVAILABLE",
        )
        assert item["actionable"] is False and len(item["hurdles"]) == 11
    with pytest.raises(StudyError, match="Holdout refused"):
        run(data, out, tiers, "holdout")  # this report already holds H
    with pytest.raises(StudyError, match="already claimed"):
        run(data, copy, tiers, "holdout")  # the claim file stops any rerun


def test_development_never_reads_the_holdout(tmp_path: Path) -> None:
    first = run(*setup(tmp_path / "a"), "development")
    second = run(*setup(tmp_path / "b", holdout_shift=D(7)), "development")
    assert first["development_sha256"] == second["development_sha256"]


def test_fails_closed_before_anything_is_computed(tmp_path: Path) -> None:
    data, out, tiers = setup(tmp_path)
    with pytest.raises(ProvenanceError, match="tracked file is modified"):
        run(data, out, tiers, "development", git=git(status=" M apps/x.py\n"))
    with pytest.raises(LedgerError, match="expects at least 99"):
        study.run_xs_study(
            data,
            out,
            tiers,
            repo=Path("."),
            stage="development",
            git=git(),
            ledger_path=ledger_with_if1(tmp_path / "l99"),
            p=replace(P, ledger_minimum_n=99),
        )
    # owner-answer:fxs-build-details (b): a ledger without IF1 is refused.
    with pytest.raises(LedgerError, match="intraday-futures-v1 is not recorded"):
        study.run_xs_study(
            data,
            out,
            tiers,
            repo=Path("."),
            stage="development",
            git=git(),
            p=P,
            ledger_path=ledger_with_if1(tmp_path / "l0", versions=0),
        )
    # Codex on #664: a partial IF1 append (5 of its 6 versions) is refused too.
    with pytest.raises(LedgerError, match="5 of its 6 strategy versions"):
        study.run_xs_study(
            data,
            out,
            tiers,
            repo=Path("."),
            stage="development",
            git=git(),
            p=P,
            ledger_path=ledger_with_if1(tmp_path / "l5", versions=5),
        )
    with pytest.raises(ProvenanceError, match="not running from the given repository"):
        study.run_xs_study(
            data,
            out,
            tiers,
            repo=tmp_path,
            stage="development",
            p=P,
            ledger_path=ledger_with_if1(tmp_path / "lrepo"),
        )
    (data / "um-futures" / "SOLUSDT_klines_1d.csv").unlink()
    with pytest.raises(StudyError, match="Input preflight failed"):
        run(data, out, tiers, "development")
    assert not out.exists()


def test_holdout_refuses_a_different_commit_without_claiming(tmp_path: Path) -> None:
    data, out, tiers = setup(tmp_path)
    run(data, out, tiers, "development")
    with pytest.raises(StudyError, match="Holdout refused"):
        run(data, out, tiers, "holdout", git=git(commit="b" * 40))
    assert not (data / study.CLAIM_NAME).exists()


# ---------------------------------------------------------------- verdicts


def summary(**changes):
    base = {
        "days": 1461,
        "rebalances": 209,
        "net_return": D("0.3"),
        "mean_daily_net_return": D("0.0003"),
        "annualised_sharpe": D("0.9"),
        "max_drawdown": D("0.12"),
        "yearly_net_return": {
            "2021": D("0.1"),
            "2022": D("0.05"),
            "2023": D("-0.01"),
            "2024": D("0.1"),
        },
        "liquidations": 0,
        "liquidation_unchecked_bars": 0,
        "bootstrap_lower_bound": D("0.0001"),
        "deflated_sharpe": D("0.97"),
    }
    return base | changes


def decide(dev=None, stressed=None, hold=None, mds=D("2.17")):
    dev, stressed, hold = dev or summary(), stressed or summary(), hold or summary()
    return study.verdict(
        study.development_hurdles(dev, stressed),
        study.holdout_hurdles(hold),
        dev=dev,
        stressed=stressed,
        design_mds80=mds,
    )


def test_amendment_1_verdict_order() -> None:
    assert decide().status == "PASS_TO_FORWARD"
    short = decide(summary(days=400))
    assert (short.status, short.reason) == ("UNDERPOWERED", "SAMPLE_MINIMUM_NOT_MET")
    edge_only = decide(
        summary(bootstrap_lower_bound=D("-0.0001"), deflated_sharpe=D("0.6"))
    )
    assert (edge_only.status, edge_only.reason) == (
        "UNDERPOWERED",
        "EDGE_GATE_NOT_MET_DESIGN_UNDERPOWERED",
    )
    assert not edge_only.actionable
    # Step 3 is about D only: a missed H hurdle does not turn it into FAIL.
    assert (
        decide(
            summary(deflated_sharpe=D("0.6")), hold=summary(net_return=D("-0.1"))
        ).status
        == "UNDERPOWERED"
    )
    assert decide(summary(deflated_sharpe=D("0.6"), liquidations=1)).status == "FAIL"
    assert (
        decide(summary(deflated_sharpe=D("0.6"), annualised_sharpe=D("0.4"))).status
        == "FAIL"
    )
    assert (
        decide(
            summary(deflated_sharpe=D("0.6")),
            stressed=summary(mean_daily_net_return=D(0)),
        ).status
        == "FAIL"
    )
    assert (
        decide(summary(deflated_sharpe=D("0.6"), max_drawdown=D("0.3"))).status
        == "FAIL"
    )
    assert decide(summary(deflated_sharpe=D("0.6")), mds=D("0.9")).status == "FAIL"
    only_h = decide(hold=summary(annualised_sharpe=D("0.2")))
    assert (only_h.status, only_h.reason) == ("FAIL", "H_HURDLE_NOT_MET")


def test_a_mark_gap_while_held_gives_no_verdict() -> None:
    """owner-answer:fxs-mark-gaps: UNAVAILABLE, never PASS, never FAIL."""
    clean = summary()

    def judge(*runs):
        return study.candidate_verdict(
            study.development_hurdles(clean, clean),
            study.holdout_hurdles(clean),
            runs=runs,
            dev=clean,
            stressed=clean,
            design_mds80=D("2.17"),
        )

    assert judge(clean, clean, clean, clean).status == "PASS_TO_FORWARD"
    gap = summary(liquidation_unchecked_bars=1)
    for position in range(4):  # D 1x, D 1.5x, H 1x, H 1.5x
        runs = [clean] * 4
        runs[position] = gap
        assert judge(*runs) == study.v2.Verdict("UNAVAILABLE", "MARK_GAP_WHILE_HELD")
