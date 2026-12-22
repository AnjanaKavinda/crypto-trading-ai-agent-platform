"""futures-orderflow-full-v1 step 0: Clarification 3 (#516, issuecomment-7952853426).

Every fixture here is SYNTHETIC: made-up books, trades, klines and stored
results. No real market data, no network.
"""

from __future__ import annotations

import hashlib
import json
from datetime import date
from pathlib import Path
from typing import Any

import pytest
import test_orderflow0_516 as s0
import test_orderflow0_diagnostics_516 as d0
from trading_platform_api.research import orderflow0 as step0
from trading_platform_api.research import orderflow0_jobs as jobs
from trading_platform_api.research import orderflow0_rules as rules
from trading_platform_api.research import orderflow0_sources as sources

COIN, DAY, COMMIT = s0.COIN, s0.DAY, s0.COMMIT
small = s0.small  # the SYNTHETIC finished step 0 of the step 0 tests
# The committed text as pinned before this clarification.
PREREG_BEFORE_C3 = "dd6cc88197290347ba2f0a23175095c5507f582a6930477e5aaadb59a100352e"  # pragma: allowlist secret
BYTES_BEFORE_C3 = 36352


def report_of(root: Path) -> dict[str, Any]:
    return step0.build_report(root, COMMIT)


# ---- the constants and the committed text -------------------------------------------


def test_the_rules_are_pinned_constants_and_a_change_fails_closed(
    monkeypatch: Any,
) -> None:
    rules.check_rules()
    assert rules.C3_CONSTANTS == {
        "day_totals_tolerance": "0.001",
        "d_matched_by": "update_id",
        "study_sources": "A",
    }
    # The tolerance is the already approved 0.1 %, not a new number.
    assert rules.DAY_TOTALS_TOLERANCE == rules.T["agg_kline_tolerance"]
    # Thresholds of d) are unchanged.
    assert (rules.T["bbo_pass_min"], rules.T["bbo_limited_min"]) == (
        rules.Decimal("0.99"),
        rules.Decimal("0.95"),
    )
    monkeypatch.setitem(rules.C3_CONSTANTS, "day_totals_tolerance", "0.01")
    with pytest.raises(rules.Step0Error, match="CLARIFICATION_3_CHANGED"):
        rules.check_rules()


def test_the_clarification_is_appended_and_the_earlier_text_is_unchanged() -> None:
    root = Path(step0.__file__).resolve().parents[5]
    text = (root / rules.PREREG_PATH).read_bytes()
    assert hashlib.sha256(text).hexdigest() == rules.PREREG_SHA256
    at = text.index(b"\n# Clarification 3, 2026-12-22\n")
    assert at == BYTES_BEFORE_C3
    before = hashlib.sha256(text[:at]).hexdigest()
    assert before == PREREG_BEFORE_C3  # byte for byte what was pinned before
    added = text[at:].decode()
    assert "## Clarification 3 (2026-12-22) to the approved pre-registration" in added
    assert "issuecomment-7952853426" in added and "issuecomment-7959285689" in added
    assert "source B option 1" in added


# ---- 1: a backward file makes its day invalid ---------------------------------------


def test_a_backward_file_makes_the_day_invalid_for_that_coin_and_source(
    small: Path,
) -> None:
    s0.stored(small, "B", COIN, DAY, backward_files=2)
    report = report_of(small)
    b = report["sources"]["B"]
    assert b[COIN]["invalid_days"] == {"2025-07-01": rules.BACKWARD_DAY}
    assert b[COIN]["labels"]["a"] != "STOP"  # one day lost, not the coin
    assert report["sources"]["A"][COIN]["invalid_days"] == {}  # that source only
    assert b["ETHUSDT"]["invalid_days"] == {}  # that coin only
    listed = report["clarification_3"]["days_invalid_for_a_backward_file"]
    assert listed == {"A": {}, "B": {COIN: ["2025-07-01"]}}


def test_a_day_already_invalid_keeps_its_first_reason(small: Path) -> None:
    s0.stored(small, "A", COIN, DAY, backward_files=1, valid=False, reasons=["X"])
    assert report_of(small)["sources"]["A"][COIN]["invalid_days"] == {
        "2025-07-01": "a) X"
    }


# ---- 2: day totals replace the minute-level check -----------------------------------


@pytest.mark.parametrize(
    ("agg", "kline", "agg_buy", "kline_buy", "agrees"),
    [
        (1_000_000, 1_000_000, 500_000, 500_000, True),
        (1_001_000, 1_000_000, 500_000, 500_000, True),  # exactly 0.1 %
        (1_001_001, 1_000_000, 500_000, 500_000, False),  # volume just outside
        (1_000_000, 1_000_000, 499_499, 500_000, False),  # taker-buy outside
        (0, 0, 0, 0, True),
    ],
)
def test_day_totals_at_the_approved_tolerance(
    agg: int, kline: int, agg_buy: int, kline_buy: int, agrees: bool
) -> None:
    assert rules.day_totals_agree(agg, kline, agg_buy, kline_buy) is agrees


def test_a_new_source_a_day_carries_its_day_totals(tmp_path: Path) -> None:
    result = s0.one(s0.Fake(), tmp_path, "A")
    totals = result["agg_kline"]["day_totals"]
    assert totals["passes"] and totals["agg_volume"] == totals["kline_volume"]


def test_step_1s_day_check_gives_the_reasons_a_day_is_invalid(tmp_path: Path) -> None:
    # SYNTHETIC trades and klines, read once through job A's own readers.
    seen: list[tuple[jobs.Trades, jobs.Klines]] = []
    original = jobs.agg_against_klines

    def keep(trades: jobs.Trades, klines: jobs.Klines) -> dict[str, Any]:
        seen.append((trades, klines))
        return original(trades, klines)

    jobs.agg_against_klines = keep
    try:
        s0.one(s0.Fake(), tmp_path, "A")
    finally:
        jobs.agg_against_klines = original
    trades, klines = seen[0]
    assert jobs.step1_day_check(trades, klines, 0) == []
    assert jobs.step1_day_check(trades, klines, 1) == [rules.BACKWARD_DAY]
    trades.minutes.buy[0] += max(1, sum(trades.minutes.buy) // 100)  # 1 % more
    assert jobs.step1_day_check(trades, klines, 1) == [
        rules.BACKWARD_DAY,
        rules.DAY_TOTALS_DAY,
    ]


def test_day_totals_outside_the_tolerance_make_the_day_invalid_for_a(
    small: Path,
) -> None:
    minute_fails = {"minutes": 1440, "volume_agrees": 1, "price_inside": 1440}
    minute_fails["passes"] = False
    totals = {"agg_volume": 1000, "kline_volume": 1000, "agg_taker_buy": 500}
    totals |= {"kline_taker_buy": 500, "passes": True}
    # The minute check fails, the day totals agree: the day is valid again.
    s0.stored(small, "A", COIN, DAY, agg_kline={**minute_fails, "day_totals": totals})
    report = report_of(small)
    assert report["sources"]["A"][COIN]["invalid_days"] == {}
    c3 = report["clarification_3"]
    assert c3["sampled_days_the_minute_check_had_failed"] == {COIN: 1}
    # The day totals fail: invalid, for source A only.
    bad = {**totals, "agg_volume": 1002, "passes": False}
    s0.stored(small, "A", COIN, DAY, agg_kline={**minute_fails, "day_totals": bad})
    report = report_of(small)
    assert report["sources"]["A"][COIN]["invalid_days"] == {
        "2025-07-01": rules.DAY_TOTALS_DAY
    }
    assert report["sources"]["B"][COIN]["invalid_days"] == {}
    assert report["clarification_3"]["days_invalid_for_day_totals"] == {
        COIN: ["2025-07-01"]
    }


# ---- 3: check d) at the same exchange update id -------------------------------------


def test_job_d_matches_the_two_books_at_the_same_update_id(tmp_path: Path) -> None:
    archive = s0.recorder_archive(tmp_path / "rec")
    before = s0.files_of(archive)
    fake = s0.Fake()
    d0.id_hours(fake)  # SYNTHETIC source B hours on the recorder's update ids
    result = s0.one(fake, tmp_path / "data", "D", s0.REC_DAY, archive=archive)
    assert result["matched_by"] == "update_id"
    assert result["same_update_id"] == result["compared"] == 144
    assert result["best_equal"] == result["best_compared"] == 144
    assert set(result["differences"]) == set(step0.D_SIZES)
    assert all(set(h) == {"0"} for h in result["differences"].values())
    assert s0.files_of(archive) == before  # the recorder archive is only read
    assert not s0.raw_left(tmp_path / "data")
    assert s0.manifest(tmp_path / "data")  # the files read are in the manifest


def old_result(root: Path, coin: str, day: date) -> None:
    """A SYNTHETIC day result of the withdrawn kind: matched by the second."""
    sizes = {name: {"500": 1000} for name in step0.D_SIZES}
    s0.stored(root, "D", coin, day, matched_seconds=1000, best_equal=10)
    path = jobs.result_path(root, "D", coin, day)
    found = json.loads(path.read_text("utf-8"))
    for key in ("matched_by", "best_compared"):
        del found[key]
    sources.write_json(path, {**found, "differences": sizes})


def check_4(root: Path, days: list[dict[str, Any]]) -> None:
    sources.write_json(root / step0.CHECK_4, {"days": days})


def check_4_day(
    coin: str, day: str, equal: int = 1000, agrees: bool = True, compared: int = 1000
) -> dict[str, Any]:
    """One SYNTHETIC day as diagnostic check 4 stored it (summaries only)."""
    summary = {"n": compared, "median_difference": "0", "share_within_10pct": "1"}
    return {
        "coin": coin,
        "day": day,
        "compared": compared,
        "identical": {"best": {"equal": equal, "compared": compared}},
        "size_differences": {
            f"{name} sum": {**summary, "agrees": agrees or name != "band ask"}
            for name in step0.D_SIZES
        },
    }


def only_old_results(root: Path) -> None:
    for coin in rules.RECORDER_COINS:
        for n in (12, 13, 14):
            old_result(root, coin, date(2026, 12, n))


def test_results_matched_by_the_second_are_shown_and_never_judged(small: Path) -> None:
    only_old_results(small)
    report = report_of(small)
    truth = report["ground_truth"]
    assert not truth["has_run"] and truth["checked_coins"] == []
    assert truth["label"] == "LIMITED"  # d) has not run: source B at best LIMITED
    assert not truth["drops_source_b"]  # 1 % agreement by the second decides nothing
    for entry in truth["coins"].values():
        assert entry["label"] == "NOT_CHECKED"
        assert entry["days_matched_by_the_second_not_judged"] == 3
    assert {e["labels"]["d"] for e in report["sources"]["B"].values()} == {"LIMITED"}
    step0.to_markdown(report, "0" * 64)


def test_d_is_judged_on_diagnostic_check_4_when_no_day_result_has_the_ids(
    small: Path,
) -> None:
    only_old_results(small)
    days = [f"2026-12-{n}" for n in (12, 13, 14)]
    check_4(small, [check_4_day(COIN, day) for day in days])
    truth = report_of(small)["ground_truth"]
    assert truth["checked_coins"] == [COIN] and truth["label"] == "PASS"
    assert truth["coins"][COIN]["from"] == "diagnostic check 4"
    assert truth["coins"]["ETHUSDT"]["label"] == "NOT_CHECKED"  # sets no label
    # Thresholds unchanged: 99 % PASS, 95 % LIMITED, below FAIL (pooled days).
    for equal, label in ((990, "PASS"), (989, "LIMITED"), (950, "LIMITED")):
        check_4(small, [check_4_day(COIN, day, equal) for day in days])
        assert report_of(small)["ground_truth"]["label"] == label, equal
    check_4(small, [check_4_day(COIN, day, 949) for day in days])
    assert report_of(small)["ground_truth"]["label"] == "FAIL"
    # A size threshold missed on one day: LIMITED, with the measure named.
    mixed = [check_4_day(COIN, days[0], agrees=False), *map(d0_day, days[1:])]
    check_4(small, mixed)
    entry = report_of(small)["ground_truth"]["coins"][COIN]
    assert entry["label"] == "LIMITED"
    assert entry["reasons"] == ["sizes differ (LIMITED): band ask"]
    # Fewer than 3 days is still STOP; a day with nothing compared is no day.
    check_4(small, [*map(d0_day, days[:2]), check_4_day(COIN, days[2], compared=0)])
    entry = report_of(small)["ground_truth"]["coins"][COIN]
    assert entry["label"] == "STOP" and entry["reasons"] == [
        "2 recorder days, 3 needed"
    ]
    step0.to_markdown(report_of(small), "0" * 64)


def d0_day(day: str) -> dict[str, Any]:
    return check_4_day(COIN, day)


def test_day_results_at_the_same_update_id_come_before_check_4(small: Path) -> None:
    days = [f"2026-12-{n}" for n in (12, 13, 14)]
    check_4(small, [check_4_day(COIN, day, 0) for day in days])
    # The step 0 fixture's own D results are matched at the same update id.
    entry = report_of(small)["ground_truth"]["coins"][COIN]
    assert entry["from"] == "step 0 day results" and entry["label"] == "PASS"
    assert entry["sizes_pooled_over_days"]


def test_an_unreadable_check_4_file_stops_the_report(small: Path) -> None:
    only_old_results(small)
    check_4(small, [{"coin": COIN, "compared": 5}])
    with pytest.raises(rules.Step0Error, match="check 4"):
        report_of(small)


def test_the_d_label_rules() -> None:
    assert rules.d_coin_label(0, "STOP", []) == "NOT_CHECKED"
    assert rules.d_coin_label(2, "PASS", []) == "STOP"
    assert rules.d_coin_label(3, "PASS", []) == "PASS"
    assert rules.d_coin_label(3, "PASS", ["band bid"]) == "LIMITED"
    assert rules.d_coin_label(3, "FAIL", ["band bid"]) == "FAIL"
    assert rules.d_label(["NOT_CHECKED", "PASS", "LIMITED"]) == "LIMITED"
    assert rules.d_label(["NOT_CHECKED", "NOT_CHECKED"]) == "LIMITED"
    assert rules.d_label(["PASS", "NOT_CHECKED"]) == "PASS"


# ---- 4 and 5: check c) ---------------------------------------------------------------


def test_the_one_percent_band_still_decides_for_source_a(small: Path) -> None:
    for day in rules.sample_days(COIN):
        disagrees = s0.c1_result(one_percent_agrees=False)
        s0.stored(small, "B", COIN, day, bands_c1=disagrees)
    report = report_of(small)
    assert report["sources"]["A"][COIN]["outcome"] == "FAIL"  # stands as computed
    assert COIN in report["clarification_3"]["dropped_coins_source_a"]


def test_a_far_band_missed_with_b_higher_sets_no_label(small: Path) -> None:
    s0.stored(small, "B", COIN, DAY, bands_c1=s0.c1_result(far_missed_other=[5]))
    entry = report_of(small)["sources"]["B"][COIN]
    assert entry["labels"]["c"] == "PASS"
    assert entry["cross_source_c1"]["far_band_missed_b_higher_days"] == ["2025-07-01"]


# ---- 6: source B is dropped from the study ------------------------------------------


def test_source_b_is_not_run_after_step_0_and_stays_the_reference_in_it() -> None:
    assert rules.sources_for_step(0) == ("A", "B")
    for step in (1, 2, 3, 4):
        assert rules.sources_for_step(step) == ("A",)
    assert rules.STUDY_SOURCES == ("A",)


def test_the_report_gives_source_as_final_labels(small: Path) -> None:
    s0.stored(small, "A", COIN, DAY, backward_files=1)
    report = report_of(small)
    c3 = report["clarification_3"]
    assert c3["study_sources"] == ["A"]
    assert c3["final_labels_source_a"] == report["outcomes"]["A"]
    assert c3["final_labels_source_a"][COIN] == "LIMITED"
    assert len(c3["usable_coins_source_a"]) == 10
    assert report["sources"]["B"]  # the reference is still reported
    text = step0.to_markdown(report, "0" * 64)
    assert "Final labels after Clarification 3" in text
    assert "**Usable coins: 10**" in text
    assert "A BTCUSDT 2025-07-01" in text
