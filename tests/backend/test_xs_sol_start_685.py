"""#685 (owner-answer:fxs-sol-start): F-XS v1 amendment 2, SOLUSDT's
recorded late start.

All candles, marks, funding and margin tiers are labelled SYNTHETIC fixtures
(test_xs_study's short calendar); nothing is real market data and no result
here is an F-XS result.
"""

from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path

from test_xs_study import FETCHED, P, git, ledger_with_if1, setup
from trading_platform_api.research import xs_study as study
from trading_platform_api.research import xs_trend as x
from trading_platform_api.research.carry_inputs import load_margin_schedule
from trading_platform_api.research.futures_data import format_dataset


def _trim(root: Path, symbol: str, start: str) -> None:
    """Rewrite one SYNTHETIC symbol's candle and mark files to begin at
    ``start``, with no listing header (as the carry-group fetch writes)."""
    folder = root / "um-futures"
    for dataset, interval in (("klines", "1h"), ("mark", "1h"), ("klines", "1d")):
        path = folder / f"{symbol}_{dataset}_{interval}.csv"
        lines = path.read_text(encoding="utf-8").splitlines()[2:]
        rows = [
            line.split(",") for line in lines if int(line.split(",")[0]) >= x.ms(start)
        ]
        path.write_text(
            format_dataset(
                rows,
                symbol=symbol,
                dataset=dataset,
                fetched_at=FETCHED,
                interval=interval,
            ),
            encoding="utf-8",
            newline="\n",
        )


def _problems(data: Path, tiers: Path, p: x.XsProtocol) -> list[str]:
    margins = load_margin_schedule(tiers, symbols=p.symbols)
    return study.preflight(data, margins, p)[1]


# SYNTHETIC calendar: development starts Monday 2025-09-01, so the first
# rebalance reads XS-84's closes back to 2025-09-01 - 2 - 84 days.
EARLIEST = "2025-06-07"


def test_earliest_read_is_the_first_rebalance_lookback() -> None:
    assert x.iso(study.earliest_read_ms(P)) == f"{EARLIEST}T00:00:00Z"
    # The real protocol: first rebalance Monday 2021-01-04, XS-84 lookback.
    assert x.iso(study.earliest_read_ms(x.PROTOCOL)) == "2020-10-10T00:00:00Z"
    assert x.PROTOCOL.late_starts == (("SOLUSDT", "2020-10-01"),)


def test_sol_from_its_recorded_start_passes_and_is_recorded(tmp_path: Path) -> None:
    data, out, tiers = setup(tmp_path)
    p = replace(P, late_starts=(("SOLUSDT", "2025-05-10"),))
    _trim(data, "SOLUSDT", "2025-05-10")
    assert _problems(data, tiers, p) == []
    report = study.run_xs_study(
        data,
        out,
        tiers,
        repo=Path("."),
        stage="development",
        p=p,
        git=git(),
        ledger_path=ledger_with_if1(tmp_path / "ledger"),
    )
    assert report["input_late_starts"] == [
        {
            "symbol": "SOLUSDT",
            "start": "2025-05-10T00:00:00Z",
            "earliest_read": f"{EARLIEST}T00:00:00Z",
            "amendment": x.PROTOCOL.amendment_2,
        }
    ]
    stored = json.loads((out / f"{study.REPORT_NAME}.json").read_text("utf-8"))
    assert stored["input_late_starts"] == report["input_late_starts"]


def test_a_start_after_the_earliest_read_is_refused(tmp_path: Path) -> None:
    data, _, tiers = setup(tmp_path)
    p = replace(P, late_starts=(("SOLUSDT", "2025-06-08"),))
    _trim(data, "SOLUSDT", "2025-06-08")
    problems = _problems(data, tiers, p)
    assert problems and all("SOLUSDT" in item for item in problems)
    assert any(
        "2025-06-08T00:00:00Z (its recorded late start), after "
        f"{EARLIEST}T00:00:00Z" in item
        for item in problems
    )


def test_another_late_symbol_without_a_listing_is_still_refused(
    tmp_path: Path,
) -> None:
    data, _, tiers = setup(tmp_path)
    p = replace(P, late_starts=(("SOLUSDT", "2025-05-10"),))
    _trim(data, "SOLUSDT", "2025-05-10")
    _trim(data, "XRPUSDT", "2025-05-10")
    problems = _problems(data, tiers, p)
    assert problems and all(item.startswith("XRPUSDT") for item in problems)
    assert any("not at its listing" in item for item in problems)
    # SOL's start is accepted only at exactly its recorded date.
    _trim(data, "SOLUSDT", "2025-05-11")
    assert any(item.startswith("SOLUSDT") for item in _problems(data, tiers, p))


def test_listing_starts_are_unchanged(tmp_path: Path) -> None:
    """DOGE, AVAX and DOT keep the existing listing rule (SYNTHETIC files whose
    header records the first candle, as the listed-research fetch writes)."""
    day = 86_400_000
    for symbol, listed in (
        ("DOGEUSDT", "2020-07-10"),
        ("AVAXUSDT", "2020-09-23"),
        ("DOTUSDT", "2020-08-19"),
    ):
        start = x.ms(listed)
        rows = [
            [str(t), "1", "1", "1", "1", "1", str(t + day - 1)]
            for t in range(start, start + 5 * day, day)
        ]
        path = tmp_path / f"{symbol}_klines_1d.csv"
        for first_candle, accepted in ((f"{listed}T00:00:00Z", True), (None, False)):
            extra = None if first_candle is None else {"first_candle": first_candle}
            path.write_text(
                format_dataset(
                    rows,
                    symbol=symbol,
                    dataset="klines",
                    fetched_at=FETCHED,
                    extra=extra,
                    interval="1d",
                ),
                encoding="utf-8",
            )
            problem = study._start_problem(path, start, symbol, "klines_1d", x.PROTOCOL)
            assert (problem is None) is accepted, (symbol, problem)


def _sol_file(path: Path, start: str) -> int:
    """A SYNTHETIC SOLUSDT 1d file from ``start``, no listing header."""
    day, first = 86_400_000, x.ms(start)
    rows = [
        [str(t), "30", "31", "29", "30", "1", str(t + day - 1)]
        for t in range(first, first + 5 * day, day)
    ]
    path.write_text(
        format_dataset(
            rows, symbol="SOLUSDT", dataset="klines", fetched_at=FETCHED, interval="1d"
        ),
        encoding="utf-8",
    )
    return first


def test_real_protocol_sol_exception_only_at_2020_10_01(tmp_path: Path) -> None:
    """claude-note:fxs-sol-start-check: the earliest read is computed from the
    real protocol (first rebalance 2021-01-04; the Sunday candle is skipped,
    so the last close used is 2021-01-02; minus XS-84's 84 days = 2020-10-10)
    and a later SOLUSDT start is refused with both timestamps named."""
    first = study.mondays(
        x.ms(x.PROTOCOL.development_start), x.ms(x.PROTOCOL.development_end_exclusive)
    )[0]
    assert x.iso(first) == "2021-01-04T00:00:00Z"
    assert x.iso(first - 2 * 86_400_000) == "2021-01-02T00:00:00Z"
    assert x.iso(study.earliest_read_ms(x.PROTOCOL)) == "2020-10-10T00:00:00Z"
    path = tmp_path / "SOLUSDT_klines_1d.csv"
    start = _sol_file(path, "2020-10-01")
    assert study._start_problem(path, start, "SOLUSDT", "klines_1d", x.PROTOCOL) is None
    # Only SOLUSDT has the exception, and only at its recorded date.
    assert dict(x.PROTOCOL.late_starts) == {"SOLUSDT": "2020-10-01"}
    later = _sol_file(path, "2020-10-02")
    assert "not at its listing" in str(
        study._start_problem(path, later, "SOLUSDT", "klines_1d", x.PROTOCOL)
    )
    # A recorded start after the computed earliest read is refused, naming both.
    late = replace(x.PROTOCOL, late_starts=(("SOLUSDT", "2020-10-11"),))
    after = _sol_file(path, "2020-10-11")
    problem = study._start_problem(path, after, "SOLUSDT", "klines_1d", late)
    assert problem is not None
    assert "2020-10-11T00:00:00Z" in problem and "2020-10-10T00:00:00Z" in problem
