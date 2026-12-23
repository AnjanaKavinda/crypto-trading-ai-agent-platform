"""Track A part 2 (futures-orderflow-a-v1): sandbox screening.

Every trade, footprint, candle, level, screen and report here is SYNTHETIC:
invented values written to temporary folders (or the IF1 test generator), not
Binance data, and no result here is a study result.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from decimal import Decimal
from hashlib import sha256
from pathlib import Path
from typing import Any

import pytest
from test_intraday_futures import PROTOCOL as TEST_IF1
from test_intraday_futures import write_data, write_margins
from trading_platform_api.research import intraday_futures as if1
from trading_platform_api.research import orderflow_reduce as of
from trading_platform_api.research import orderflow_screen as ofs
from trading_platform_api.research import short_term as st
from trading_platform_api.research.carry_inputs import load_margin_schedule
from trading_platform_api.research.futures_data import HOUR_MS
from trading_platform_api.research.report import StudyError

D = Decimal
COMMIT = "c" * 40
DAY = "2022-06-02"
S = int(datetime(2022, 6, 2, tzinfo=UTC).timestamp() * 1000)
MIN = 60_000


def git(arguments: Any) -> str:
    return COMMIT if arguments[0] == "rev-parse" else ""


def t(agg: int, price: str, qty: str, ms: int, maker: bool = False) -> of.Trade:
    return of.Trade(agg, D(price), D(qty), agg * 10, agg * 10, S + ms, maker)


def flat(buy: str = "600", sell: str = "400") -> dict[str, Any]:
    """A SYNTHETIC OK minute with side totals only (one trade each side)."""
    side = {"base": "1", "trades": 1, "buckets": ["0"] * 5, "sweeps": 0}
    return {
        "status": "OK",
        "rows": [],
        "buy": {**side, "quote": buy},
        "sell": {**side, "quote": sell},
    }


def signal_minutes() -> list[dict[str, Any]]:
    """SYNTHETIC SOLUSDT signal bar (row 0.01, L = 100) through the reducer."""
    trades = [
        t(1, "99.95", "10", 0),  # buy, band row, not beyond L
        t(2, "100.05", "4", 1_000, maker=True),  # sell, band row
        t(3, "100.10", "1", MIN),  # buy, row 100.10 straddles the band edge
        t(4, "99.89", "1", MIN + 1_000),  # buy, below the band
        t(5, "100.00", "600", 2 * MIN),  # buy 60,000: row of L, large bucket
        *[  # a buy sweep: 5 trades, 0.06 % move, 50,113 USDT
            t(6 + i, p, "100", 3 * MIN + 100 * i)
            for i, p in enumerate(["100.20", "100.21", "100.22", "100.24", "100.26"])
        ],
        t(11, "100.00", "1", 4 * MIN, maker=True),  # sell, band row
    ]
    reducer = of.reduce_day(trades, "SOLUSDT", DAY, D("0.01"))
    assert reducer.sweeps == 1
    return list(reducer.lines())[:60]


def feature_values(side: int, close: str, level: str = "100") -> dict[str, Any]:
    return ofs.features(
        signal_minutes(),
        [flat() for _ in range(1440)],
        coin="SOLUSDT",
        side=side,
        level=D(level),
        atr=D(2),
        close=D(close),
        row=D("0.01"),
    )


def test_features_long_exact_from_reduced_rows() -> None:
    got = feature_values(1, "100.5")
    buy_value = D("999.50") + D("100.10") + D("99.89") + D("60000") + D("50113")
    assert got["delta_level"] == (D(610) - D(5)) / D(615)  # 100.10 and 99.89 out
    assert got["large_share"] == D(60000) / buy_value  # >= 50k buckets (others)
    beyond = D("100.10") + D("60000") + D("50113")  # the row of L and above
    assert got["absorption"] == beyond / buy_value / D("0.25")  # (0.5 / 2)
    assert got["burst"] == D(60000) / D(1000)
    assert got["sweeps"] == 1
    value = buy_value + D("400.20") + D("100")
    assert got["trade_size"] == (value / 11) / (D(1440 * 1000) / D(1440 * 2))


def test_features_short_mirror_and_absorption_floor() -> None:
    got = feature_values(-1, "99.5")
    assert got["delta_level"] == (D(5) - D(610)) / D(615)
    assert got["large_share"] == 0  # no sell value in the large buckets
    assert got["absorption"] == D(100) / D("500.20") / D("0.25")  # rows <= L
    assert got["burst"] == D(100) / D(1000)  # largest sell - buy minute
    assert got["sweeps"] == -1
    floored = feature_values(1, "100.1")  # (0.1 / 2) = 0.05 -> floor 0.1
    assert floored["absorption"] == (
        (D("100.10") + D("60000") + D("50113"))
        / (D("999.50") + D("100.10") + D("99.89") + D("60000") + D("50113"))
        / D("0.1")
    )
    assert feature_values(1, "60", level="50")["delta_level"] is None  # no band row


# ---------------------------------------------------------------- the label


def bar(at: int, high: str, low: str) -> if1.Bar:
    return if1.Bar(at, D(100), D(high), D(low), D(100), D(1))


def test_holds_6h_label_and_level_refusal() -> None:
    bars = [bar(i * HOUR_MS, "101", "100.01") for i in range(8)]
    assert ofs.holds_6h(bars, 0, 1, D(100)) is True
    touched = [*bars[:5], bar(5 * HOUR_MS, "101", "100"), *bars[6:]]
    assert ofs.holds_6h(touched, 0, 1, D(100)) is False  # low at L in bar 6
    assert ofs.holds_6h(touched, 6, 1, D(100)) is None  # two bars left
    assert ofs.holds_6h(bars, 0, -1, D(101)) is False  # a high at L (short)
    assert ofs.holds_6h(bars, 0, -1, D("101.5")) is True
    trade = st.BaseTrade("SOLUSDT", "1x", 1, 2 * HOUR_MS, 2 * HOUR_MS, 0, "X", D(0))
    levels = {HOUR_MS: ofs.Level(D(100), D(90), D(2), D(99))}  # close below L
    with pytest.raises(StudyError, match="not beyond its 48-bar level"):
        ofs.breakout_level(trade, levels)


def test_level_is_the_one_ifs_i1_rule_used(tmp_path: Path) -> None:
    """On SYNTHETIC IF1 data every base trade's signal close is beyond L, and L
    is the extreme of the 48 bars before the signal bar."""
    write_data(tmp_path)
    margins = load_margin_schedule(write_margins(tmp_path / "m.json"), TEST_IF1.symbols)
    checks, problems = if1.preflight(tmp_path, margins, TEST_IF1)
    assert problems == []
    window = if1.SetWindow(
        "D", if1._ms(TEST_IF1.development_start), if1._ms(TEST_IF1.holdout_start)
    )
    coins = ("BTCUSDT", "DOGEUSDT")
    for coin in coins:
        trades = st.base_trades(
            tmp_path, coin, checks[coin], window, margins, coins=coins
        )["1x"]
        levels, bars = ofs.hourly(tmp_path, coin, checks[coin], window.end_ms)
        index = {b.open_ms: i for i, b in enumerate(bars)}
        assert trades
        for trade in trades:
            level = ofs.breakout_level(trade, levels)
            i = index[trade.signal_close_ms - HOUR_MS]
            prior = bars[i - 48 : i]
            expected = (
                max(b.high for b in prior)
                if trade.side > 0
                else min(b.low for b in prior)
            )
            assert (level.high if trade.side > 0 else level.low) == expected


# ------------------------------------------------- footprints and the events


def write_day(
    root: Path,
    day: str,
    first: int,
    *,
    skip_at: int | None = None,
    coin: str = "SOLUSDT",
) -> int:
    """One SYNTHETIC buy trade per minute through the reducer, with manifest
    line; ``skip_at`` jumps the ids at that minute. Returns the last id."""
    start = int(datetime.fromisoformat(day).replace(tzinfo=UTC).timestamp() * 1000)
    trades, agg = [], first
    for minute in range(1440):
        if minute == skip_at:
            agg += 5
        trades.append(
            of.Trade(agg, D("100"), D("1"), agg, agg, start + minute * MIN, False)
        )
        agg += 1
    reducer = of.reduce_day(trades, coin, day, D("0.01"))
    output = root / "footprints" / coin / f"{day}.jsonl.gz"
    digest, size = of.write_footprint(reducer, output)
    of._append(
        root,
        {
            "study": of.STUDY_ID,
            "reducer": of.REDUCER_VERSION,
            "symbol": coin,
            "day": day,
            "row": "0.01",
            "first_agg_id": reducer.first_id,
            "last_agg_id": reducer.last_id,
            "output": f"footprints/{coin}/{day}.jsonl.gz",
            "output_sha256": digest,
        },
    )
    return agg - 1


def hours_for(signal_opens: list[int], count: int = 80) -> tuple[dict, list]:
    """SYNTHETIC 1h bars from 2022-06-01 and levels at the signal bars."""
    start = S - 24 * HOUR_MS
    bars = [bar(start + i * HOUR_MS, "101", "100.5") for i in range(count)]
    levels = {at: ofs.Level(D(100), D(99), D(2), D("100.4")) for at in signal_opens}
    return levels, bars


def base_trade(signal_open: int) -> st.BaseTrade:
    close = signal_open + HOUR_MS
    return st.BaseTrade(
        "SOLUSDT", "1x", 1, close, close, close + HOUR_MS, "X", D("0.01")
    )


def test_events_gap_exclusion_boundary_jump_and_label(tmp_path: Path) -> None:
    last = write_day(tmp_path, "2022-06-01", 1)
    write_day(tmp_path, "2022-06-02", last + 1, skip_at=900)  # GAP 14:59-15:00
    flow = ofs.Footprints(tmp_path)
    good, gapped, late = S + 12 * HOUR_MS, S + 15 * HOUR_MS, S + 22 * HOUR_MS
    trades = [base_trade(good), base_trade(gapped)]
    hours = {"SOLUSDT": hours_for([good, gapped, late], count=24 + 23 + 6)}
    events, excluded = ofs.build_events(flow, {"SOLUSDT": trades}, hours)
    assert list(events) == [("SOLUSDT", good + HOUR_MS)]
    event = events[("SOLUSDT", good + HOUR_MS)]
    assert event.holds is True and event.level == D(100)
    assert event.values["sweeps"] == 0 and event.values["burst"] == D(100) / D(100)
    assert [(x["reason"], x["year"]) for x in excluded] == [("GAP", 2022)]
    # the 6-hour label needs six bars from the entry bar: LABEL_INCOMPLETE
    _, short = ofs.build_events(
        flow,
        {"SOLUSDT": [base_trade(late)]},
        {"SOLUSDT": hours_for([late], 24 + 23 + 3)},
    )
    assert [x["reason"] for x in short] == ["LABEL_INCOMPLETE"]
    assert ofs.exclusion_counts(excluded) == {"SOLUSDT": {"2022:GAP": 1}}


def test_day_boundary_id_jump_and_missing_days(tmp_path: Path) -> None:
    last = write_day(tmp_path, "2022-06-01", 1)
    write_day(tmp_path, "2022-06-02", last + 3)  # ids jump across midnight
    flow = ofs.Footprints(tmp_path)
    minutes = flow.window("SOLUSDT", S - 2 * MIN, S + 2 * MIN)
    assert [m["status"] for m in minutes] == ["OK", "GAP", "GAP", "OK"]
    assert minutes[1]["reason"] == "DAY_BOUNDARY_ID_GAP"
    with pytest.raises(StudyError, match="footprints missing.*SOLUSDT 2022-06-03"):
        ofs.build_events(
            flow,
            {"SOLUSDT": [base_trade(S + 36 * HOUR_MS)]},
            {"SOLUSDT": hours_for([S + 36 * HOUR_MS])},
        )
    path = tmp_path / "footprints" / "SOLUSDT" / "2022-06-02.jsonl.gz"
    path.write_bytes(path.read_bytes() + b"x")
    with pytest.raises(StudyError, match="changed after reduction"):
        ofs.Footprints(tmp_path).day("SOLUSDT", "2022-06-02")


def test_2024_rows_are_refused(tmp_path: Path) -> None:
    write_day(tmp_path, "2024-01-01", 1)
    with pytest.raises(StudyError, match="2024\\+ footprint"):
        ofs.Footprints(tmp_path)
    data = tmp_path / "data"
    write_data(data)  # SYNTHETIC rows dated 2025-2026
    margins = load_margin_schedule(write_margins(tmp_path / "m.json"), TEST_IF1.symbols)
    with pytest.raises(StudyError, match="holds a row at or after 2024-01-01"):
        st.sandbox_checks(data, margins, coins=("BTCUSDT", "DOGEUSDT"), taker=False)


# --------------------------------------------------------------- the screens


def test_screen_terciles_per_coin_hold_rate_and_groups() -> None:
    trades, events = [], {}
    for coin, scale in (("BTCUSDT", 1), ("SOLUSDT", 100)):
        for year in ofs.YEARS:
            for k in range(3):
                at = int(datetime(year, 3, 1 + k, tzinfo=UTC).timestamp() * 1000)
                net = D("0.01") if k == 2 else D("-0.005")
                trades.append(st.BaseTrade(coin, "1x", 1, at, at, at, "X", net))
                events[(coin, at)] = ofs.Event(
                    coin, 1, at, D(1), D(1), k == 2, {"burst": D(k * scale)}
                )
    result = ofs.screen("burst", trades, events)
    assert result["cuts"] == {"BTCUSDT": ["1", "2"], "SOLUSDT": ["100", "200"]}
    t3 = result["groups"]["T3"]
    assert t3["all"]["trades"] == 6 and t3["all"]["hold_rate"] == "1"
    assert result["groups"]["T1"]["2021:BTC+ETH"]["hold_rate"] == "0"
    assert t3["others"]["net_per_trade"] == "0.01" and t3["2023"]["win_rate"] == "1"
    assert set(result["groups"]["ALL"]) >= {"2022:others", "SOLUSDT", "BTC+ETH"}


def tiered(hold: dict[str, str], net: dict[str, str], flip: str | None = None) -> dict:
    """A SYNTHETIC screen: tier -> hold rate and net per trade (100 trades per
    cell); ``flip`` reverses T1/T3 hold rates in that year x group cell."""
    groups: dict[str, Any] = {}
    keys = ["all"] + [str(y) for y in ofs.YEARS] + ofs.cells()
    for tier in ofs.TIERS:
        groups[tier] = {}
        for key in keys:
            rate = hold[tier]
            if key == flip and tier in ("T1", "T3"):
                rate = hold["T3" if tier == "T1" else "T1"]
            groups[tier][key] = {
                "trades": 100,
                "holds": int(D(rate) * 100),
                "net_sum": str(D(net[tier]) * 100),
            }
    groups["ALL"] = {
        key: {
            "trades": 300,
            "holds": sum(groups[t][key]["holds"] for t in ofs.TIERS),
            "net_sum": str(sum(D(groups[t][key]["net_sum"]) for t in ofs.TIERS)),
        }
        for key in keys
    }
    return {"groups": groups}


def test_selection_same_sign_net_above_zero_and_filters() -> None:
    def make(feature: str, exit_: str, **kwargs: Any) -> dict:
        return {**tiered(**kwargs), "feature": feature, "exit": exit_}

    good = make(
        "burst",
        "base",
        hold={"T1": "0.1", "T2": "0.15", "T3": "0.3"},
        net={"T1": "-0.002", "T2": "0", "T3": "0.004"},
    )
    flipped = make(
        "sweeps",
        "base",
        hold={"T1": "0.5", "T2": "0.15", "T3": "0.1"},
        net={"T1": "0.01", "T2": "0", "T3": "-0.01"},
        flip="2022:others",
    )
    losing = make(  # largest hold gap, but the strong tier loses money
        "absorption",
        "base",
        hold={"T1": "0.05", "T2": "0.2", "T3": "0.6"},
        net={"T1": "0.001", "T2": "0", "T3": "-0.001"},
    )
    nothing = ofs.select({"sweeps-base": flipped, "absorption-base": losing})
    assert nothing["graduates"] is False and nothing["reason"] == "NO_IDEA_QUALIFIES"
    assert nothing["scored"]["sweeps-base"]["strong"] == "T1"
    assert nothing["scored"]["sweeps-base"]["same_sign_all_cells"] is False
    assert nothing["scored"]["absorption-base"]["same_sign_all_cells"] is True
    assert nothing["scored"]["absorption-base"]["qualifies"] is False
    other_exit = make(
        "trade_size",
        "level-1atr",
        hold={"T1": "0.1", "T2": "0.1", "T3": "0.1"},
        net={"T1": "-0.01", "T2": "0", "T3": "0"},
    )
    choice = ofs.select(
        {
            "burst-base": good,
            "sweeps-base": flipped,
            "absorption-base": losing,
            "ts-levelstop": other_exit,
        }
    )
    assert choice["graduates"] is True and choice["score"] == "burst-base"
    assert choice["scored"]["burst-base"]["difference"] == D("0.2")
    # filters: other features at the same exit, raising net in every year
    assert set(choice["filter_candidates"]) == {"sweeps-base", "absorption-base"}
    assert choice["filters"] == ["sweeps-base", "absorption-base"]


# ------------------------------------------- the sandbox and graduate stages


def write_ideas(path: Path, ideas: list[tuple[str, str]]) -> Path:
    path.write_text(
        json.dumps(
            {
                "study": ofs.STUDY_ID,
                "ideas": [
                    {
                        "name": f"i-{n}",
                        "feature": f,
                        "exit": e,
                        "description": "SYNTHETIC",
                    }
                    for n, (f, e) in enumerate(ideas)
                ],
            }
        )
    )
    return path


def test_gate_runs_first_and_its_refusal_stops_everything(tmp_path: Path) -> None:
    def gate(root: Path) -> dict[str, Any]:
        raise of.ReduceError(
            "CONSISTENCY_GATE_FAILED: the current reducer does not reproduce the"
            " manifest for BTCUSDT 2021-01-15 OUTPUT_SHA256_MISMATCH"
        )

    def no_git(arguments: Any) -> str:
        raise AssertionError("nothing may run before the gate")

    out = tmp_path / "out"
    with pytest.raises(
        StudyError, match="consistency gate refused.*BTCUSDT 2021-01-15"
    ):
        ofs.run_sandbox(
            tmp_path / "none",
            out,
            tmp_path / "none.json",
            tmp_path / "none-ideas.json",
            tmp_path / "none-report.json",
            tmp_path / "flow",
            repo=tmp_path,
            git=no_git,
            gate=gate,
        )
    assert not out.exists()


def test_identity_check_refusal_writes_nothing(tmp_path: Path) -> None:
    report = tmp_path / "if1.json"
    report.write_text("{}")  # SYNTHETIC, not IF1's recorded report
    out = tmp_path / "out"
    ideas = write_ideas(tmp_path / "ideas.json", [("burst", "base")])
    pre_study = tmp_path / "pre-study-ledger.jsonl"
    pre_study.write_text("".join(st_ledger_lines()[:-26]))  # before Track A's rows
    with pytest.raises(StudyError, match="IF1 report is not the recorded one"):
        ofs.run_sandbox(
            tmp_path / "data",
            out,
            write_margins(tmp_path / "m.json"),
            ideas,
            report,
            tmp_path / "flow",
            repo=tmp_path,
            git=git,
            ledger_path=pre_study,
            gate=lambda root: {"status": "CONSISTENT"},
        )
    assert not (out / st.SANDBOX_INPUTS).exists() and not (out / st.LOG_NAME).exists()


def test_identity_check_covers_a_non_major_coin(tmp_path: Path) -> None:
    """#711's identity check, generalised: DOGEUSDT (others' costs) too."""
    data, out = tmp_path / "data", tmp_path / "out"
    write_data(data)
    margin_path = write_margins(tmp_path / "m.json")
    if1.run_intraday_study(data, out, margin_path, TEST_IF1, stage="development")
    if1.run_intraday_study(data, out, margin_path, TEST_IF1, stage="holdout")
    report = out / "intraday-futures-v1.json"
    margins = load_margin_schedule(margin_path, TEST_IF1.symbols)
    checks, _ = if1.preflight(data, margins, TEST_IF1)
    digest = sha256(report.read_bytes()).hexdigest()
    coins = ("BTCUSDT", "DOGEUSDT")
    rows = st.identity_check(
        data, checks, margins, report, expected_sha256=digest, coins=coins, p=TEST_IF1
    )
    assert len(rows) == 8 and all(row["match"] for row in rows)
    edited = json.loads(report.read_text("utf-8"))
    edited["holdout"]["tests"]["I1-1h"]["costs_1x"]["by_symbol"]["DOGEUSDT"][
        "trades"
    ] += 1
    changed = tmp_path / "edited.json"
    changed.write_text(json.dumps(edited), encoding="utf-8")
    with pytest.raises(StudyError, match="identity check failed.*DOGEUSDT"):
        st.identity_check(
            data,
            checks,
            margins,
            changed,
            expected_sha256=sha256(changed.read_bytes()).hexdigest(),
            coins=coins,
            p=TEST_IF1,
        )


def test_ideas_cap_ledger_and_first_idea_file(tmp_path: Path) -> None:
    first = ofs.load_ideas(
        Path(__file__).resolve().parents[2]
        / "docs/research/data/orderflow-a-ideas-1.json"
    )
    assert [(i.feature, i.exit) for i in first] == [(f, "base") for f in ofs.FEATURES]
    # The shipped ledger now holds Track A's own six rows (closed,
    # claude-note:orderflow-a-close), so a new screen on it is refused.
    with pytest.raises(StudyError, match="58 trials outside this study and 6 of it"):
        ofs.trials_outside()
    pre_study = tmp_path / "pre-study-ledger.jsonl"
    pre_study.write_text("".join(st_ledger_lines()[:-26]))  # before Track A's rows
    assert ofs.trials_outside(pre_study) == 38
    log = [
        {"name": f"x-{i}", "key": key, "code_commit": COMMIT}
        for i, key in enumerate([f"{f}@{e}" for e in ofs.EXITS for f in ofs.FEATURES])
    ]
    st.check_cap(log, first, COMMIT)  # 12 distinct: allowed
    extra = st.Idea("x-new", "burst", "24h", "SYNTHETIC")
    with pytest.raises(StudyError, match="cap is 12"):
        st.check_cap(log, [extra], COMMIT)
    with pytest.raises(StudyError, match="unknown exit"):
        ofs.load_ideas(write_ideas(tmp_path / "a.json", [("burst", "24h")]))
    with pytest.raises(StudyError, match="unknown feature"):
        ofs.load_ideas(write_ideas(tmp_path / "b.json", [("taker_1", "base")]))
    ledger = tmp_path / "ledger.jsonl"
    lines = st_ledger_lines()
    ledger.write_text("".join(lines[:-27]))  # one trial fewer, no Track A row
    with pytest.raises(StudyError, match="needs 38"):
        ofs.trials_outside(ledger)


def st_ledger_lines() -> list[str]:
    from trading_platform_api.research import trial_ledger

    return trial_ledger.LEDGER_PATH.read_text("utf-8").splitlines(keepends=True)


def test_graduation_record_gates_2024_downloads(tmp_path: Path) -> None:
    out = tmp_path / "out"
    (out / "screens").mkdir(parents=True)
    (out / ofs.BASE_TRADES_NAME).write_text(
        json.dumps({"code_commit": COMMIT, "inputs_sha256": "i" * 64})
    )
    screen = {
        **tiered(
            hold={"T1": "0.5", "T2": "0.15", "T3": "0.1"},
            net={"T1": "0.01", "T2": "0", "T3": "-0.01"},
            flip="2023:BTC+ETH",
        ),
        "feature": "sweeps",
        "exit": "base",
        "study": ofs.STUDY_ID,
    }
    text = json.dumps(screen)
    (out / "screens" / "sweeps-base.json").write_text(text)
    st.append_log(
        out,
        {
            "name": "sweeps-base",
            "key": "sweeps@base",
            "code_commit": COMMIT,
            "inputs_sha256": "i" * 64,
            "description": "SYNTHETIC",
            "screen_file": "screens/sweeps-base.json",
            "screen_sha256": sha256(text.encode()).hexdigest(),
        },
    )
    record, digest = ofs.run_graduate(out, repo=tmp_path, git=git)
    assert record["graduates"] is False and record["trials_n"] == 39
    path = out / ofs.GRADUATION_NAME
    assert digest == sha256(path.read_bytes()).hexdigest()
    with pytest.raises(of.ReduceError, match="not a graduating record"):
        of.check_sealed("2024-01-01", path, digest)  # nothing graduated: sealed
    with pytest.raises(StudyError, match="written once"):
        ofs.run_graduate(out, repo=tmp_path, git=git)
