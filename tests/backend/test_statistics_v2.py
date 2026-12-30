"""Focused tests for the V2 validation framework (#659, owner-answer:V2-design).

Every return series here is a labelled SYNTHETIC fixture (seeded random walks
and constants); no figure is a research result. Golden values for the
deflated Sharpe and MDS80 are the design's own numbers on #516.
"""

from __future__ import annotations

import json
import math
import random
from dataclasses import asdict
from decimal import Decimal
from pathlib import Path
from statistics import NormalDist

import pytest
from trading_platform_api.research import provenance as pv
from trading_platform_api.research import statistics_v2 as s
from trading_platform_api.research import trial_ledger as t

D = Decimal


def ar1(days: int, *, phi: float, drift: float, seed: int) -> list[Decimal]:
    """SYNTHETIC AR(1) daily returns (no real market data)."""
    rng = random.Random(seed)
    value, out = 0.0, []
    for _ in range(days):
        value = phi * value + rng.gauss(0, 0.01)
        out.append(D(repr(round(value + drift, 8))))
    return out


# ---------------------------------------------------------------- bootstrap


def test_bootstrap_is_deterministic_and_exact() -> None:
    series = ar1(200, phi=0.3, drift=0.0, seed=1)
    first = s.stationary_bootstrap_means(series, mean_block=10, resamples=200, seed=7)
    assert first == s.stationary_bootstrap_means(
        series, mean_block=10, resamples=200, seed=7
    )
    assert first == sorted(first) and all(type(m) is Decimal for m in first)
    assert first != s.stationary_bootstrap_means(
        series, mean_block=10, resamples=200, seed=8
    )
    flat = [D("0.0025")] * 30
    for block in (1, 10):
        assert set(
            s.stationary_bootstrap_means(flat, mean_block=block, resamples=50, seed=3)
        ) == {D("0.0025")}


def test_block_one_jumps_every_day_and_long_blocks_wrap_around() -> None:
    # L = 1: every step jumps; L huge: one block that wraps past the last day.
    days = [D(i) for i in range(5)]
    wrap = s.stationary_bootstrap_means(days, mean_block=10**9, resamples=40, seed=2)
    assert set(wrap) == {D(2)}  # every circular run of 5 days averages 2
    jumpy = s.stationary_bootstrap_means(days, mean_block=1, resamples=40, seed=2)
    assert len(set(jumpy)) > 1


def test_no_edge_and_drift_fixtures() -> None:
    q = D("0.05")
    none = ar1(400, phi=0.3, drift=0.0, seed=11)
    drift = ar1(400, phi=0.3, drift=0.004, seed=11)
    kwargs = {"mean_block": 10, "resamples": 400, "seed": 20261210, "quantile": q}
    assert s.bootstrap_lower_bound(none, **kwargs) <= 0
    assert s.bootstrap_lower_bound(drift, **kwargs) > 0
    excess = s.excess_returns(drift, drift)
    assert s.bootstrap_lower_bound(excess, **kwargs) == 0
    with pytest.raises(s.StatisticsError):
        s.excess_returns(drift, drift[:-1])


def test_design_counts_and_daily_returns() -> None:
    assert s.mean_block_length(1461) == 12 and s.mean_block_length(100, 14) == 14
    assert s.mean_block_length(200) == 10
    assert s.resample_count(D("0.05") / 3) == 20_000
    assert s.resample_count(D("0.05") / 24) == 48_000
    assert s.daily_net_returns([D(100), D(110), D(99)]) == [D("0.1"), D("-0.1")]
    for bad in ([D(100)], [D(100), D(0)], [D(100), 1.5]):
        with pytest.raises(s.StatisticsError):
            s.daily_net_returns(bad)  # type: ignore[arg-type]


# ----------------------------------------------- deflated Sharpe and MDS80


def test_expected_max_gates_and_mds80_match_the_design() -> None:
    assert s.expected_max_of_normals(1) == 0
    assert s.expected_max_of_normals(3) == D("0.852804")
    assert s.expected_max_of_normals(18) == D("1.853873")
    assert s.expected_max_of_normals(24) == D("1.979773")  # design: 1.98
    # F-XS Amendment 1 table: z_gate 3.499 / 3.625, MDS80 2.17 / 2.23.
    assert s.deflated_sharpe_z_gate(18) == D("3.498727")
    assert s.mds80(s.deflated_sharpe_z_gate(18), 1461) == D("2.169431")
    assert s.mds80(s.deflated_sharpe_z_gate(24), 1461) == D("2.232360")
    # 3A at N = 24: the design's "detected 80% of the time" 1.85.
    assert s.mds80(s.bonferroni_z_gate(24), 1461) == D("1.852806")


def test_deflated_sharpe_against_an_independent_float_calculation() -> None:
    series = ar1(1000, phi=0.0, drift=0.0007, seed=4)
    stats = s.moments(series)
    values = [float(x) for x in series]
    mean = sum(values) / len(values)
    m2 = sum((x - mean) ** 2 for x in values) / len(values)
    sr = mean / math.sqrt(m2 * len(values) / (len(values) - 1))
    skew = sum((x - mean) ** 3 for x in values) / len(values) / m2**1.5
    kurt = sum((x - mean) ** 4 for x in values) / len(values) / m2**2
    assert abs(float(stats.sharpe) - sr) < 1e-12
    sr0 = 1.979773 / math.sqrt(999)
    expected = NormalDist().cdf(
        (sr - sr0) * math.sqrt(999) / math.sqrt(1 - skew * sr + (kurt - 1) / 4 * sr**2)
    )
    assert abs(float(s.deflated_sharpe(series, 24)) - expected) < 2e-6
    assert s.deflated_sharpe(series, 24) < s.deflated_sharpe(series, 3)
    with pytest.raises(s.StatisticsError):
        s.moments([D("0.01")] * 10)  # no variation: no Sharpe


# ------------------------------------------------------------------ verdict


def verdict(
    *missed: tuple[str, str],
    step5: bool = True,
    mean=D("0.001"),
    stressed=D("0.0005"),
    mds=D("2.23"),
):
    names = {
        "bars": "SAMPLE",
        "edge": "EDGE",
        "dsr": "EDGE",
        "dd": "RISK",
        "years": "OTHER",
    }
    hurdles = [s.Hurdle(n, k, (n, k) not in missed) for n, k in names.items()]
    return s.v2_verdict(
        hurdles,
        mean_net=mean,
        mean_net_stressed=stressed,
        design_mds80=mds,
        target_sharpe=D("1.0"),
        step5=step5,
    )


def test_every_verdict_branch() -> None:
    edge, dsr = ("edge", "EDGE"), ("dsr", "EDGE")
    assert verdict(("bars", "SAMPLE"), edge) == s.Verdict(
        "UNDERPOWERED", "SAMPLE_MINIMUM_NOT_MET"
    )
    assert verdict().status == "PASS_TO_FORWARD"
    assert verdict(edge, mean=D(0)).reason == "NON_POSITIVE_MEAN_AFTER_COSTS"
    assert (
        verdict(edge, stressed=D("-0.0001")).reason
        == "NON_POSITIVE_MEAN_AT_STRESSED_COSTS"
    )
    assert verdict(edge, ("dd", "RISK")).reason == "RISK_HURDLE_NOT_MET"
    # Step 5 (studies after F-XS; F-XS by Amendment 1): only edge gates missed.
    under = verdict(edge, dsr)
    assert under == s.Verdict("UNDERPOWERED", "EDGE_GATE_NOT_MET_DESIGN_UNDERPOWERED")
    assert not under.actionable
    assert verdict(edge, mds=D("0.9")).reason == "EDGE_GATE_NOT_MET"  # MDS80 <= target
    assert verdict(edge, step5=False).status == "FAIL"  # no step 5
    assert verdict(edge, ("years", "OTHER")).reason == "HURDLE_NOT_MET"
    with pytest.raises(s.StatisticsError):
        s.Hurdle("x", "LUCK", True)


# ------------------------------------------------------------------- ledger


def test_shipped_ledger_counts_seventy_one_versions() -> None:
    rows, digest = t.load()
    assert len(rows) == 74 and t.trial_count(rows) == 71
    assert (
        digest
        == (
            "66931f0f541fe5cb6ced838fb65e38d7c65624043253054da34477341a14ca03"  # pragma: allowlist secret
        )
    )
    no_count = {row.candidate for row in rows if not row.counts_toward_n}
    assert no_count == {"C9", "C2-S5", "R1"}
    before_if1 = rows[:18]
    assert {row.protocol_id for row in before_if1}.isdisjoint(
        {"intraday-futures-v1", "futures-xs-trend"}
    )
    assert t.trial_count(before_if1) == 15
    assert all(row.code_commit is None for row in before_if1)  # never in full
    # IF1 (claude-note:if1-holdout-verdict on #516): six versions, run once.
    if1 = rows[18:24]
    assert [row.candidate for row in if1] == [
        f"{rule}-{interval}"
        for rule in ("I1", "I2", "I3")
        for interval in ("15m", "1h")
    ]
    assert {row.protocol_id for row in if1} == {"intraday-futures-v1"}
    assert {row.verdict for row in if1} == {"FAIL"}
    assert {row.code_commit for row in if1} == {
        "e879cfa1192ede5e44bd1cec2429906bfdd97746"
    }
    assert len({row.version_key for row in if1}) == 6
    # F-XS (claude-note:fxs-development-review on #516): three versions, FAIL
    # on development; holdout not run (owner-answer:fxs-holdout-rule).
    fxs = rows[24:27]
    assert [row.candidate for row in fxs] == ["XS-28", "XS-84", "XS-28v"]
    assert {row.protocol_id for row in fxs} == {"futures-xs-trend"}
    assert {row.verdict for row in fxs} == {"FAIL"}
    assert {row.code_commit for row in fxs} == {
        "e36a0c3f7cf02943765ce7520062454e2d629dbd"
    }
    assert all(row.strategy_sha256 for row in fxs)
    assert len({row.version_key for row in fxs}) == 3
    # F-VT (claude-note:fvt-final-review on #516): four versions, holdout run
    # once; VT-EMA and VT-EMA-S UNDERPOWERED, never actionable.
    fvt = rows[27:31]
    assert [row.candidate for row in fvt] == [
        "VT-EMA",
        "VT-TS84",
        "VT-EMA-S",
        "VT-TS84-S",
    ]
    assert {row.protocol_id for row in fvt} == {"futures-vt-trend"}
    assert [row.verdict for row in fvt] == [
        "UNDERPOWERED",
        "FAIL",
        "UNDERPOWERED",
        "FAIL",
    ]
    assert {row.code_commit for row in fvt} == {
        "edccb12ac52fc9a4fd81ea98450555c8d02ca9b8"
    }
    assert len({row.version_key for row in fvt}) == 4
    # #711 (claude-note:711-graduation-record on #516): ten sandbox ideas,
    # nothing graduates, sealed set unspent (owner-answer:711-close 2).
    short_term = rows[31:41]
    assert [row.candidate for row in short_term] == [
        "taker-1-base",
        "taker-4-base",
        "taker-24-base",
        "funding-base",
        "vol-regime-base",
        "htf-trend-base",
        "session-base",
        "taker-4-trail-3atr",
        "taker-4-be-2atr",
        "taker-4-levelstop",
    ]
    assert {row.protocol_id for row in short_term} == {"futures-short-term-quality-v1"}
    assert {row.verdict for row in short_term} == {"NOT_GRADUATED"}
    assert {row.report_sha256 for row in short_term} == {
        "d3f5e63613dbbbefe25c8b8ebea148f38d859c9b43c8487e2c9fb5369e290b9f"
    }
    assert {row.code_commit for row in short_term} == {
        "0877e18f78a90380a297335615be879586315961"
    }
    assert len({row.version_key for row in short_term}) == 10
    assert t.trial_count(rows[:31]) == 28
    # Track A (claude-note:orderflow-a-close on #516): six sandbox ideas, all
    # counted, no verdict; the sealed test was not run (owner decision).
    orderflow = rows[41:47]
    assert [row.candidate for row in orderflow] == [
        "delta-level-base",
        "large-share-base",
        "absorption-base",
        "burst-base",
        "sweeps-base",
        "trade-size-base",
    ]
    assert {row.protocol_id for row in orderflow} == {"futures-orderflow-a-v1"}
    assert {row.verdict for row in orderflow} == {None}
    assert all(row.counts_toward_n for row in orderflow)
    assert {row.report_sha256 for row in orderflow} == {
        "ae26576ede75be6bf80bfb378010699d3e12e8dc84d65a9730d81b6a4f1e63bc"
    }
    assert {row.code_commit for row in orderflow} == {
        "dc8a3c5a966127b06b6794b57fb43c3da37541c8"
    }
    assert len({row.version_key for row in orderflow}) == 6
    assert t.trial_count(rows[:41]) == 38
    assert t.trial_count(rows[:47]) == 44
    # claude-note:ledger-rows-48-52 on #516: sweep-and-reclaim A, B, C (FAIL on
    # development), CP-F (UNAVAILABLE, closed) and LFA (UNDERPOWERED).
    latest = rows[47:52]
    assert [(row.strategy_id, row.verdict) for row in latest] == [
        ("sweep-reclaim-a", "FAIL"),
        ("sweep-reclaim-b", "FAIL"),
        ("sweep-reclaim-c", "FAIL"),
        ("cp-f", "UNAVAILABLE"),
        ("lfa", "UNDERPOWERED"),
    ]
    assert [row.protocol_id for row in latest] == [
        "futures-sweep-reclaim-v1",
        "futures-sweep-reclaim-v1",
        "futures-sweep-reclaim-v1",
        "futures-crowded-positioning-v1",
        "futures-level-failed-aggression-v1",
    ]
    assert all(row.counts_toward_n for row in latest)
    assert t.line_sha256(rows[51].line()) == (
        "7a8216208ceb44f475aca1600c25a85a9932a5ce493ee8dd10c57c5109e24092"
    )
    assert t.trial_count(rows[:52]) == 49
    # claude-note:signal-targets-verdict on #516 (issuecomment-7977530954):
    # row 53 H1-L1 (NOT_CONFIRMED, as drafted on 2026-12-18), then
    # practice-signal-targets-v1 rules A, B, C (each NOT_WORSE). N 49 -> 50 -> 53.
    newest = rows[52:56]
    assert [(r.seq, r.strategy_id, r.verdict) for r in newest] == [
        (53, "ofi-l1", "NOT_CONFIRMED"),
        (54, "targets-a", "NOT_WORSE"),
        (55, "targets-b", "NOT_WORSE"),
        (56, "targets-c", "NOT_WORSE"),
    ]
    assert [r.protocol_id for r in newest] == [
        "futures-ofi-l1-v1",
        *["practice-signal-targets-v1"] * 3,
    ]
    assert all(r.counts_toward_n for r in newest)
    assert t.trial_count(rows[:53]) == 50
    assert (
        t.line_sha256(rows[55].line())
        == (
            "400c8d77a6359369a6990d44c3538c9cf46630b5a2ef88f23170a2cd28f5406e"  # pragma: allowlist secret
        )
    )
    assert t.trial_count(rows[:56]) == 53
    # claude-note:full-orderflow-verdict on #516 (issuecomment-8004541749):
    # the 11 trading cells of futures-orderflow-full-v1, each FAIL on its
    # development gate; the sealed window was not read. N 53 -> 64.
    cells = rows[56:67]
    assert [r.seq for r in cells] == list(range(57, 68))
    assert [r.candidate for r in cells] == [
        f"{family}-{frame}"
        for family in ("A1", "A2", "A3")
        for frame in ("15m", "1h", "4h", "1d")
        if (family, frame) != ("A3", "1d")  # not a trading cell: no row
    ]
    assert [r.strategy_id for r in cells] == [
        f"of-{r.candidate.lower()}" for r in cells
    ]
    assert {r.protocol_id for r in cells} == {"futures-orderflow-full-v1"}
    assert {r.verdict for r in cells} == {"FAIL"}
    assert all(r.counts_toward_n for r in cells)
    assert [r.timeframe for r in cells] == [r.candidate.split("-")[1] for r in cells]
    assert (
        t.line_sha256(rows[66].line())
        == (
            "8604b59a90485f443984275a1313a20579648d62c17e90ba9413b149784b3dba"  # pragma: allowlist secret
        )
    )
    assert t.trial_count(rows[:67]) == 64
    # claude-note:signal-runners-verdict on #516 (issuecomment-8020889579, the
    # row re-issued on 2026-12-24): practice-signal-runners-v1, NOT_SHOWN (the
    # gate stopped the study; no forward test). N 64 -> 65.
    last = rows[67]
    assert (last.seq, last.candidate, last.strategy_id) == (
        68,
        "score",
        "runners-score",
    )
    assert (last.protocol_id, last.verdict) == (
        "practice-signal-runners-v1",
        "NOT_SHOWN",
    )
    assert last.counts_toward_n and "XAU from 2026 only" in last.data_set
    assert (
        t.line_sha256(rows[67].line())
        == (
            "e366023b0748f4cabf076e3951bdb0256ffe2f4347109931e2807bf398ba83cf"  # pragma: allowlist secret
        )
    )
    assert t.trial_count(rows[:68]) == 65
    # claude-note:broad-sealed-results on #516 (issuecomment-8139854538): the two
    # sealed reads of broad-signal-study-v1, each read once, NOT_SHOWN. N 65 -> 67.
    reads = rows[68:70]
    assert [(r.seq, r.candidate, r.verdict) for r in reads] == [
        (69, "m6-4h-buys", "NOT_SHOWN"),
        (70, "book-l-4h", "NOT_SHOWN"),
    ]
    assert {(r.study_id, r.timeframe, r.market) for r in reads} == {
        ("broad-signal-study-v1", "4h", "usdm")
    }
    assert all(r.counts_toward_n for r in reads)
    assert {r.code_commit for r in reads} == {
        "6130666b21e3dbf346d2cad25f8fc4c1edf0b776"  # pragma: allowlist secret
    }
    assert (
        [r.report_sha256 for r in reads]
        == [
            "9d7cf0ef3f7f2e084ac6b0b0204d7f01d239acb581536def6ffd9de7341e311b",  # pragma: allowlist secret
            "00c89c9694b82faac33c127eb36e06dc2dbbce4d94e50766cbc8715a009fdd53",  # pragma: allowlist secret
        ]
    )
    assert (
        t.line_sha256(rows[69].line())
        == (
            "0bac26022a2cc633ac5a3bd4b4ac6dff60b5422e28d02f81c211159979d79d5e"  # pragma: allowlist secret
        )
    )
    assert t.trial_count(rows[:70]) == 67
    # claude-note:hand-paper-record-v1-freeze on #516 (issuecomment-8148354851): the
    # paper record of all-weather-plan-v2, counted when it starts ("68 when the
    # record starts"). It holds no result and no verdict. N 67 -> 68.
    paper = rows[70]
    assert (paper.seq, paper.study_id, paper.candidate, paper.run_date) == (
        71,
        "hand-paper-record-v1",
        "group",
        "2026-12-29",
    )
    assert paper.counts_toward_n
    assert (paper.verdict, paper.report_sha256) == (None, None)
    assert (
        t.line_sha256(paper.line())
        == (
            "c29a3171b4d1368b81bb939b0e434a5053b0a84ca162747f0969cb381cd21adb"  # pragma: allowlist secret
        )
    )
    assert t.trial_count(rows[:71]) == 68
    # one-time-six-coin-reads-results on #516 (issuecomment-8172553861): the two reads
    # of the six check coins on old years, each read once. N 68 -> 70.
    reads = rows[71:73]
    assert [(r.seq, r.study_id, r.candidate, r.verdict) for r in reads] == [
        (72, "all-weather-plan-v2", "layer-1", "NOT_SHOWN"),
        (73, "t1-check-coins-v1", "t1-4h", "PASSED"),
    ]
    assert all(r.counts_toward_n for r in reads)
    assert {r.code_commit for r in reads} == {
        "9c00ad31df58f05a00edbf31c021f6288cc157ad"  # pragma: allowlist secret
    }
    assert (
        [r.report_sha256 for r in reads]
        == [
            "c4b1c9cafed0d4c374b1236df747b4e85469f16e3abd8bba0836fdc7ecf11ecb",  # pragma: allowlist secret
            "dbb9127ab00a1e2fa89d403298d58416d853b20402b36428547d4ddfd29cd2b8",  # pragma: allowlist secret
        ]
    )
    assert t.trial_count(rows[:73]) == 70
    # t1-new-years-v1-result on #516 (issuecomment-8219308594): unchanged T1 read once
    # on 2025-01 to 2026-11. Its own strategy_id: T1 is counted again, as the plan says
    # (issuecomment-8174084196, section 6). N 70 -> 71.
    (new_years,) = rows[73:]
    assert (new_years.seq, new_years.study_id, new_years.candidate) == (
        74,
        "t1-new-years-v1",
        "t1-4h",
    )
    assert new_years.verdict == "NOT_SHOWN" and new_years.counts_toward_n
    assert new_years.version_key != rows[72].version_key
    assert (
        new_years.code_commit
        == "3398c5407460c9d3aff854535efd3e8f8c20f709"  # pragma: allowlist secret
    )
    assert (
        new_years.report_sha256
        == "0f013b083e879cf3afb799202b88cc76a32ee7f986505a39e89068df9f58f973"  # pragma: allowlist secret
    )
    assert t.require(t.LEDGER_PATH, 71)["ledger_n"] == 71
    with pytest.raises(t.LedgerError, match="expects at least 72"):
        t.require(t.LEDGER_PATH, 72)


def test_ledger_chain_and_canonical_form_fail_closed(tmp_path: Path) -> None:
    rows, _ = t.load()
    text = t.render(rows)
    lines = text.splitlines()
    duplicate = t.next_row(
        rows,
        **{k: v for k, v in asdict(rows[0]).items() if k not in ("seq", "prev_sha256")},
    )
    assert t.trial_count([*rows, duplicate]) == 71  # a row, not a count
    edited = json.loads(lines[1])
    edited["verdict"] = "PASS_TO_FORWARD"
    broken_chain = [lines[0], t.TrialRow(**edited).line(), *lines[2:]]
    for bad, message in (
        ("\n".join(broken_chain) + "\n", "chain is broken at line 3"),
        ("\n".join([lines[1], lines[0], *lines[2:]]) + "\n", "out of sequence"),
        (text.replace('"seq":1,', '"seq": 1,', 1), "canonical"),
        (text.rstrip("\n"), "newline"),
        ("", "empty"),
    ):
        path = tmp_path / "ledger.jsonl"
        path.write_text(bad)
        with pytest.raises(t.LedgerError, match=message):
            t.load(path)
    with pytest.raises(t.LedgerError):
        t.next_row(
            rows,
            **{
                **{
                    k: v
                    for k, v in asdict(rows[0]).items()
                    if k not in ("seq", "prev_sha256")
                },
                "report_sha256": "abc",
            },
        )


# --------------------------------------------------------------- provenance


def fake_git(commit: str = "a" * 40, status: str = ""):
    def git(arguments):
        return commit + "\n" if arguments[0] == "rev-parse" else status

    return git


def test_provenance_records_commit_and_inputs_and_fails_closed(tmp_path: Path) -> None:
    data = tmp_path / "klines.csv"
    data.write_text("SYNTHETIC\n")
    arguments = {
        "protocol_sha256": "b" * 64,
        "strategy_sha256": {"XS-28": "c" * 64},
        "inputs": {"klines": data},
        "ledger_sha256": "d" * 64,
        "ledger_n": 15,
    }
    block = pv.provenance(
        git=fake_git(status="?? research-output/x.json\n"), **arguments
    )
    assert block["code_commit"] == "a" * 40 and block["dirty"] is False
    assert block["inputs"]["klines"] == pv.file_sha256(data)
    pv.check_report_provenance({"provenance": block})
    for git, message in (
        (fake_git(commit="abc1234"), "40-hex"),
        (fake_git(status=" M apps/api/src/x.py\n"), "tracked file is modified"),
        (
            fake_git(status="?? apps/api/src/trading_platform_api/new.py\n"),
            "untracked source",
        ),
    ):
        with pytest.raises(pv.ProvenanceError, match=message):
            pv.provenance(git=git, **arguments)
    with pytest.raises(pv.ProvenanceError, match="git"):
        pv.code_commit(pv.run_git(tmp_path / "not-a-repo"))
    with pytest.raises(pv.ProvenanceError, match="cannot be read"):
        pv.provenance(
            git=fake_git(), **{**arguments, "inputs": {"x": tmp_path / "missing"}}
        )
    for report in (
        {},
        {"provenance": {**block, "code_commit": None}},
        {"provenance": {**block, "dirty": True}},
        # Codex on #661: every provenance field is checked on import.
        {"provenance": {k: v for k, v in block.items() if k != "protocol_sha256"}},
        {"provenance": {**block, "ledger_sha256": "short"}},
        {"provenance": {**block, "strategy_sha256": {}}},
        {"provenance": {**block, "inputs": {"klines": "not-a-digest"}}},
        {"provenance": {**block, "ledger_n": 0}},
    ):
        with pytest.raises(pv.ProvenanceError):
            pv.check_report_provenance(report)
