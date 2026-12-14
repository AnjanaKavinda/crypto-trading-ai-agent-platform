"""#711 futures-short-term-quality-v1, part 1: base replay, features, sandbox,
idea log and selection.

All candles, marks, funding, taker volumes and screens here are SYNTHETIC
(the IF1 test generator plus invented values); nothing is real market data and
no result here is a study result.
"""

from __future__ import annotations

import json
from dataclasses import replace
from decimal import Decimal, localcontext
from hashlib import sha256
from pathlib import Path
from typing import Any

import pytest
from test_intraday_futures import FETCHED, write_data, write_margins
from test_intraday_futures import PROTOCOL as TEST_IF1
from trading_platform_api.research import intraday_futures as if1
from trading_platform_api.research import short_term as st
from trading_platform_api.research.carry_inputs import load_margin_schedule
from trading_platform_api.research.futures_data import HOUR_MS, format_dataset
from trading_platform_api.research.report import StudyError

D = Decimal
COMMIT = "c" * 40


def git(arguments: Any) -> str:
    return COMMIT if arguments[0] == "rev-parse" else ""


def add_taker(root: Path, symbol: str = "BTCUSDT") -> None:
    """Rewrite the SYNTHETIC 1h klines with taker-buy columns (#698 layout)."""
    path = if1.kline_path(root, symbol, "klines", "1h")
    lines = path.read_text("utf-8").splitlines()[2:]
    rows = []
    for index, line in enumerate(lines):
        row = line.split(",")
        volume, close = D(row[5]), D(row[4])
        base = (volume * D(3 + index % 5) / D(10)).quantize(D("0.0001"))
        rows.append([*row, str(base), str((base * close).quantize(D("0.0001")))])
    path.write_text(
        format_dataset(rows, symbol=symbol, dataset="klines", fetched_at=FETCHED),
        encoding="utf-8",
        newline="\n",
    )


def _setup(tmp_path: Path):
    write_data(tmp_path)
    margins = load_margin_schedule(write_margins(tmp_path / "m.json"), TEST_IF1.symbols)
    checks, problems = if1.preflight(tmp_path, margins, TEST_IF1)
    assert problems == []
    window = if1.SetWindow(
        "D", if1._ms(TEST_IF1.development_start), if1._ms(TEST_IF1.holdout_start)
    )
    return checks, margins, window


# ---------------------------------------------------------------- base replay


def test_costs_are_the_preregistered_round_trips() -> None:
    assert st.round_trip_cost() == D("0.0016")
    assert st.round_trip_cost(D("1.5")) == D("0.0024")


def test_base_rule_is_if1s_frozen_protocol() -> None:
    assert st.check_base_rule() == st.IF1_PROTOCOL_SHA256
    with pytest.raises(StudyError, match="base rule changed"):
        st.check_base_rule(replace(if1.PROTOCOL, breakout_bars=47))
    with pytest.raises(StudyError, match="not a study coin"):
        st.coin_protocol("DOGEUSDT")


def test_per_coin_replay_equals_if1_per_cost_level(tmp_path: Path) -> None:
    """Without a margin skip, BTCUSDT's I1-1h trades are IF1's trades exactly,
    as one list per cost level (IF1 replays each level as its own book)."""
    checks, margins, window = _setup(tmp_path)
    starts = if1.symbol_starts(checks, window.start_ms, "1h")
    with localcontext() as context:
        context.prec = 40  # IF1's run_intraday_study precision
        run = if1.replay(tmp_path, checks, starts, window, "1h", margins, TEST_IF1)
    lists = st.base_trades(tmp_path, "BTCUSDT", checks["BTCUSDT"], window, margins)
    for level, multiplier in st.LEVELS.items():
        book = run["books"][("I1", multiplier)]
        assert book.skipped_no_margin == 0
        expected = [
            (t.side, t.entry_ms, t.exit_ms, t.reason, t.net_return)
            for t in book.trades
            if t.symbol == "BTCUSDT"
        ]
        assert expected
        got = [(t.side, t.entry_ms, t.exit_ms, t.reason, t.net) for t in lists[level]]
        assert got == expected
        assert {t.cost for t in lists[level]} == {level}
    assert all(t.signal_close_ms == t.entry_ms for t in lists["1x"])
    assert st.trades_sha256(lists["1x"]) == st.trades_sha256(
        st.base_trades(tmp_path, "BTCUSDT", checks["BTCUSDT"], window, margins)["1x"]
    )


def test_identity_check_matches_if1s_report_and_refuses_a_mismatch(
    tmp_path: Path,
) -> None:
    data, out = tmp_path / "data", tmp_path / "out"
    write_data(data)
    margin_path = write_margins(tmp_path / "m.json")
    if1.run_intraday_study(data, out, margin_path, TEST_IF1, stage="development")
    if1.run_intraday_study(data, out, margin_path, TEST_IF1, stage="holdout")
    report = out / "intraday-futures-v1.json"
    margins = load_margin_schedule(margin_path, TEST_IF1.symbols)
    checks, _ = if1.preflight(data, margins, TEST_IF1)
    digest = sha256(report.read_bytes()).hexdigest()
    rows = st.identity_check(
        data,
        checks,
        margins,
        report,
        expected_sha256=digest,
        coins=("BTCUSDT",),
        p=TEST_IF1,
    )
    assert len(rows) == 4 and all(row["match"] for row in rows)  # 2 stages x 2 levels
    with pytest.raises(StudyError, match="not the recorded one"):
        st.identity_check(data, checks, margins, report, coins=("BTCUSDT",), p=TEST_IF1)
    edited = json.loads(report.read_text("utf-8"))
    by_symbol = edited["development"]["tests"]["I1-1h"]["costs_1x"]["by_symbol"]
    by_symbol["BTCUSDT"]["trades"] += 1
    changed = tmp_path / "edited.json"
    changed.write_text(json.dumps(edited), encoding="utf-8")
    with pytest.raises(StudyError, match="identity check failed"):
        st.identity_check(
            data,
            checks,
            margins,
            changed,
            expected_sha256=sha256(changed.read_bytes()).hexdigest(),
            coins=("BTCUSDT",),
            p=TEST_IF1,
        )


# ------------------------------------------------------------------- features


def test_no_feature_uses_data_at_or_after_the_signal_close(tmp_path: Path) -> None:
    checks, margins, window = _setup(tmp_path)
    add_taker(tmp_path)
    files = dict(checks["BTCUSDT"])
    files["klines_1h"] = if1.check_file(
        if1.kline_path(tmp_path, "BTCUSDT", "klines", "1h"), "BTCUSDT", "klines", "1h"
    )
    trades = st.base_trades(tmp_path, "BTCUSDT", files, window, margins)["1x"]
    target = trades[len(trades) // 2]
    wanted = {target.signal_close_ms: target.side}
    before = st.features_at(tmp_path, "BTCUSDT", files, window.end_ms, wanted)
    # Change every bar that opens at or after the signal close, and the funding
    # after it: no feature may move.
    path = if1.kline_path(tmp_path, "BTCUSDT", "klines", "1h")
    lines = path.read_text("utf-8").splitlines()[2:]
    rows = []
    for line in lines:
        row = line.split(",")
        if int(row[0]) >= target.signal_close_ms:
            row[4] = row[3]  # close moved to the low (still a valid candle)
            row[5] = str(D(row[5]) * 3)
            row[7] = "0"
        rows.append(row)
    path.write_text(
        format_dataset(rows, symbol="BTCUSDT", dataset="klines", fetched_at=FETCHED),
        encoding="utf-8",
        newline="\n",
    )
    files["klines_1h"] = if1.check_file(path, "BTCUSDT", "klines", "1h")
    after = st.features_at(tmp_path, "BTCUSDT", files, window.end_ms, wanted)
    assert before == after
    row = before[target.signal_close_ms]
    assert set(row) == set(st.FEATURES)
    assert row["taker_1"] is not None and row["session"] in st.SESSIONS


# ---------------------------------------------------------------- time exits


def test_time_exit_keeps_the_stop_and_skips_overlaps(tmp_path: Path) -> None:
    checks, margins, window = _setup(tmp_path)
    base = st.base_trades(tmp_path, "BTCUSDT", checks["BTCUSDT"], window, margins)["1x"]
    hold = 24 * HOUR_MS
    timed = st.time_exit_trades(
        tmp_path, "BTCUSDT", checks["BTCUSDT"], window, margins, base, hold
    )
    entries = {t.entry_ms for t in base}
    assert timed and {t.entry_ms for t in timed} <= entries
    for trade in timed:
        assert trade.reason in {
            "TIME_EXIT",
            "STOP",
            "STOP_GAP",
            "LIQUIDATION",
            "END_OF_SET",
        }
        if trade.reason == "TIME_EXIT":
            assert hold <= trade.exit_ms - trade.entry_ms < hold + 2 * HOUR_MS
        else:
            assert trade.exit_ms - trade.entry_ms <= hold + HOUR_MS
    for first, second in zip(timed, timed[1:], strict=False):
        assert second.entry_ms >= first.exit_ms  # never two positions on one coin
    skipped = [
        t.entry_ms
        for t in base
        if any(o.entry_ms < t.entry_ms < o.exit_ms for o in timed)
    ]
    assert all(at not in {t.entry_ms for t in timed} for at in skipped)


# ------------------------------------------------------------------- sandbox


def test_sandbox_refuses_2024_rows_and_cut_copies_read_timestamps_only(
    tmp_path: Path,
) -> None:
    write_data(tmp_path)
    add_taker(tmp_path)
    margins = load_margin_schedule(write_margins(tmp_path / "m.json"), TEST_IF1.symbols)
    with pytest.raises(StudyError, match="holds a row at or after 2024-01-01"):
        st.sandbox_checks(tmp_path, margins)  # SYNTHETIC rows are dated 2025-2026
    source = if1.kline_path(tmp_path, "BTCUSDT", "klines", "1h")
    before = source.read_bytes()
    end = if1._ms(TEST_IF1.holdout_start)
    target = tmp_path / "cut" / "um-futures" / source.name
    record = st.cut_copy(source, target, end)
    assert source.read_bytes() == before  # the source is never modified
    assert record["source_sha256"] == sha256(before).hexdigest()
    check = if1.check_file(target, "BTCUSDT", "klines", "1h")  # IF1's reader accepts it
    assert check.last_ms < end and check.rows == record["rows"] > 0
    assert target.read_text("utf-8").splitlines()[1].count(",") == 8  # taker kept


def test_idea_file_cap_and_log(tmp_path: Path) -> None:
    ideas_path = tmp_path / "ideas.json"
    ideas = [
        {"name": f"idea-{i}", "feature": f, "exit": e, "description": f"{f} at {e}"}
        for i, (f, e) in enumerate(
            [(f, e) for e in ("base", "24h") for f in st.FEATURES][:12]
        )
    ]
    ideas_path.write_text(json.dumps({"study": st.STUDY_ID, "ideas": ideas}))
    loaded = st.load_ideas(ideas_path)
    st.check_cap([], loaded, COMMIT)  # 12 is allowed
    log = [
        {"name": i.name, "key": i.key, "code_commit": COMMIT, "prev_sha256": ""}
        for i in loaded
    ]
    extra = st.Idea("idea-new", "funding", "48h", "a thirteenth idea")
    with pytest.raises(StudyError, match="cap is 12"):
        st.check_cap(log, [extra], COMMIT)
    renamed = st.Idea("idea-0", "funding", "48h", "same name, new variant")
    with pytest.raises(StudyError, match="new name"):
        st.check_cap(log[:1], [renamed], COMMIT)
    st.check_cap(log, [loaded[0]], COMMIT)  # screening again adds nothing
    out = tmp_path / "out"
    out.mkdir()
    st.append_log(out, {"name": "a", "key": "funding@base"})
    st.append_log(out, {"name": "b", "key": "session@base"})
    assert [row["name"] for row in st.read_log(out)] == ["a", "b"]
    lines = (out / st.LOG_NAME).read_text().splitlines()
    (out / st.LOG_NAME).write_text(lines[1] + "\n")
    with pytest.raises(StudyError, match="chain broken"):
        st.read_log(out)
    bad = tmp_path / "bad.json"
    bad.write_text(json.dumps({"study": st.STUDY_ID, "ideas": [ideas[0], ideas[0]]}))
    with pytest.raises(StudyError, match="twice"):
        st.load_ideas(bad)


# ------------------------------------------------------------------ selection


def fake_screen(
    feature: str, exit_: str, tiers: dict[str, dict[str, str]]
) -> dict[str, Any]:
    """A SYNTHETIC screen: tier -> cell key -> mean net return (10 trades each)."""
    groups: dict[str, Any] = {}
    for tier, cells in tiers.items():
        groups[tier] = {
            key: {"trades": 10, "net_sum": str(D(mean) * 10)}
            for key, mean in cells.items()
        }
    everything: dict[str, Any] = {}
    for cells in groups.values():
        for key, cell in cells.items():
            slot = everything.setdefault(key, {"trades": 0, "net_sum": "0"})
            slot["trades"] += cell["trades"]
            slot["net_sum"] = str(D(slot["net_sum"]) + D(cell["net_sum"]))
    groups["ALL"] = everything
    return {
        "feature": feature,
        "family": st.FEATURES[feature],
        "exit": exit_,
        "cuts": ["0", "1"] if feature in st.CONTINUOUS else None,
        "groups": groups,
    }


def cells(value: str, flip: str | None = None) -> dict[str, str]:
    out = {"all": value}
    for year in st.YEARS:
        out[str(year)] = value
        for coin in st.COINS:
            key = f"{year}:{coin}"
            out[key] = flip if flip and key == "2022:ETHUSDT" else value
    return out


def test_selection_rule_score_filters_and_nothing_graduates() -> None:
    consistent = fake_screen(
        "taker_4",
        "base",
        {"T1": cells("-0.002"), "T2": cells("0"), "T3": cells("0.003")},
    )
    one_cell_wrong = fake_screen(
        "funding",
        "base",
        {"T1": cells("0.004", flip="-0.01"), "T2": cells("0"), "T3": cells("-0.004")},
    )
    nothing = st.select({"funding-base": one_cell_wrong})
    assert nothing["graduates"] is False and nothing["reason"] == "NO_FEATURE_QUALIFIES"
    # the funding idea's strong end is T1 (the better end), but one cell flips
    assert nothing["scored"]["funding-base"]["strong"] == "T1"
    trend = fake_screen(
        "htf_trend", "base", {"with": cells("0.001"), "against": cells("-0.003")}
    )
    session = fake_screen(
        "session",
        "base",
        {"00-07": cells("0.001"), "08-15": cells("0.0005"), "16-23": cells("-0.001")},
    )
    same_family = fake_screen(
        "taker_24", "base", {"T1": cells("-0.001"), "T2": cells("0"), "T3": cells("0")}
    )
    other_exit = fake_screen(
        "vol_regime", "24h", {"T1": cells("-0.001"), "T2": cells("0"), "T3": cells("0")}
    )
    choice = st.select(
        {
            "taker4-base": consistent,
            "funding-base": one_cell_wrong,
            "trend-base": trend,
            "session-base": session,
            "taker24-base": same_family,
            "vol-24h": other_exit,
        }
    )
    assert choice["graduates"] is True
    assert choice["score"] == "taker4-base"  # largest consistent difference
    # filters: other families at the same exit only, two largest improvements
    assert set(choice["filter_candidates"]) == {
        "funding-base",
        "trend-base",
        "session-base",
    }
    # funding and trend both improve by 0.002 (a tie, broken by name)
    assert choice["filters"] == ["funding-base", "trend-base"]


def test_graduation_record_is_written_once_with_its_digest(tmp_path: Path) -> None:
    out = tmp_path / "out"
    (out / "screens").mkdir(parents=True)
    (out / st.BASE_TRADES_NAME).write_text(
        json.dumps({"code_commit": COMMIT, "inputs_sha256": "i" * 64})
    )
    screen = {
        **fake_screen(
            "taker_1",
            "base",
            {"T1": cells("-0.001"), "T2": cells("0"), "T3": cells("0.002")},
        ),
        "idea": {"name": "taker1-base"},
    }
    text = json.dumps(screen)
    (out / "screens" / "taker1-base.json").write_text(text)
    st.append_log(
        out,
        {
            "name": "taker1-base",
            "key": "taker_1@base",
            "code_commit": COMMIT,
            "inputs_sha256": "i" * 64,
            "description": "SYNTHETIC",
            "screen_file": "screens/taker1-base.json",
            "screen_sha256": sha256(text.encode()).hexdigest(),
        },
    )
    record, digest = st.run_graduate(out, repo=tmp_path, git=git)
    assert record["graduates"] is True and record["score"]["strong"] == "T3"
    assert record["ideas_screened"] == 1 and record["code_commit"] == COMMIT
    assert digest == sha256((out / st.GRADUATION_NAME).read_bytes()).hexdigest()
    with pytest.raises(StudyError, match="written once"):
        st.run_graduate(out, repo=tmp_path, git=git)


# ----------------------------------------------- claude-review:712 changes


def test_htf_trend_with_is_always_strong() -> None:
    """Answer 4: with = strong, against = weak, even when against did better."""
    better_against = fake_screen(
        "htf_trend", "base", {"with": cells("-0.002"), "against": cells("0.003")}
    )
    assert st.strong_and_weak(better_against) == (
        "with",
        "against",
        ["with", "against"],
    )
    scored = st.score_candidate(better_against)
    assert scored is not None and scored["qualifies"] is False  # with - against < 0


def test_at_most_one_filter_per_family() -> None:
    score = fake_screen(
        "funding",
        "base",
        {"T1": cells("-0.01"), "T2": cells("0"), "T3": cells("0.01")},
    )
    taker_a = fake_screen(
        "taker_1", "base", {"T1": cells("-0.009"), "T2": cells("0"), "T3": cells("0")}
    )
    taker_b = fake_screen(
        "taker_24", "base", {"T1": cells("-0.008"), "T2": cells("0"), "T3": cells("0")}
    )
    trend = fake_screen(
        "htf_trend", "base", {"with": cells("0.0005"), "against": cells("-0.0006")}
    )
    choice = st.select(
        {"funding-base": score, "t1": taker_a, "t24": taker_b, "trend-base": trend}
    )
    assert choice["score"] == "funding-base"
    # both taker variants qualify and rank above trend; only the better one is kept
    assert choice["filters"] == ["t1", "trend-base"]


def test_rescreen_only_at_the_same_commit_and_graduate_refuses_mixed(
    tmp_path: Path,
) -> None:
    log = [{"name": "f", "key": "funding@base", "code_commit": COMMIT}]
    idea = st.Idea("f", "funding", "base", "SYNTHETIC")
    st.check_cap(log, [idea], COMMIT)  # same commit: allowed, not a new idea
    with pytest.raises(StudyError, match="changed variant, which is a new idea"):
        st.check_cap(log, [idea], "d" * 40)
    out = tmp_path / "out"
    (out / "screens").mkdir(parents=True)
    (out / st.BASE_TRADES_NAME).write_text(
        json.dumps({"code_commit": "d" * 40, "inputs_sha256": "i" * 64})
    )
    text = json.dumps(
        fake_screen(
            "taker_1",
            "base",
            {"T1": cells("-0.001"), "T2": cells("0"), "T3": cells("0.002")},
        )
    )
    (out / "screens" / "t.json").write_text(text)
    st.append_log(
        out,
        {
            "name": "t",
            "key": "taker_1@base",
            "code_commit": COMMIT,
            "inputs_sha256": "i" * 64,
            "description": "SYNTHETIC",
            "screen_file": "screens/t.json",
            "screen_sha256": sha256(text.encode()).hexdigest(),
        },
    )
    with pytest.raises(StudyError, match="different code commits"):
        st.run_graduate(out, repo=tmp_path, git=git)
    assert not (out / st.GRADUATION_NAME).exists()


# ------------------------------------------------------------- Codex #712


def test_screens_are_immutable_and_graduate_refuses_mixed_inputs(
    tmp_path: Path,
) -> None:
    folder = tmp_path / "screens"
    folder.mkdir()
    first, one = st.write_screen(folder, "idea", '{"a": 1}')
    second, two = st.write_screen(folder, "idea", '{"a": 2}')  # a re-screen
    assert first != second and first.read_text() == '{"a": 1}'  # never overwritten
    assert st.write_screen(folder, "idea", '{"a": 1}') == (first, one)  # identical
    out = tmp_path / "out"
    (out / "screens").mkdir(parents=True)
    (out / st.BASE_TRADES_NAME).write_text(
        json.dumps({"code_commit": COMMIT, "inputs_sha256": "j" * 64})
    )
    text = json.dumps(
        fake_screen(
            "taker_1",
            "base",
            {"T1": cells("-0.001"), "T2": cells("0"), "T3": cells("0.002")},
        )
    )
    path, digest = st.write_screen(out / "screens", "t", text)
    st.append_log(
        out,
        {
            "name": "t",
            "key": "taker_1@base",
            "code_commit": COMMIT,
            "inputs_sha256": "i" * 64,  # screened on other inputs (or margin file)
            "description": "SYNTHETIC",
            "screen_file": f"screens/{path.name}",
            "screen_sha256": digest,
        },
    )
    with pytest.raises(StudyError, match="different inputs"):
        st.run_graduate(out, repo=tmp_path, git=git)
    assert not (out / st.GRADUATION_NAME).exists()


def _margin_file(path: Path, symbols: tuple[str, ...]) -> Path:
    """SYNTHETIC tier file (not Binance's values), one tier per symbol."""
    path.write_text(
        json.dumps(
            {
                "source": "https://example.invalid/synthetic-margin-tiers",
                "retrieved_at": "2026-01-30T00:00:00Z",
                "tiers": [
                    {
                        "symbol": symbol,
                        "effective_from": "2019-12-01T00:00:00Z",
                        "effective_until": "2027-01-01T00:00:00Z",
                        "notional_floor": "0",
                        "notional_cap": "10000",
                        "maintenance_rate": "0.0065",
                        "maintenance_amount": "0",
                    }
                    for symbol in symbols
                ],
            }
        ),
        encoding="utf-8",
    )
    return path


def test_margin_file_with_all_if1_symbols_loads(tmp_path: Path) -> None:
    """IF1's margin file holds tiers for all 13 IF1 symbols; the study reads it
    with IF1's list (the operator's sandbox refused it as an invalid tier)."""
    path = _margin_file(tmp_path / "m.json", if1.PROTOCOL.symbols)
    margins = st.load_margins(path)
    assert {tier.symbol for tier in margins.tiers} == set(if1.PROTOCOL.symbols)
    assert set(st.COINS) <= {tier.symbol for tier in margins.tiers}


def test_margin_tier_outside_if1_symbols_still_refused(tmp_path: Path) -> None:
    path = _margin_file(tmp_path / "m.json", (*st.COINS, "NOTACOINUSDT"))
    with pytest.raises(StudyError, match="Invalid maintenance-margin tier"):
        st.load_margins(path)
