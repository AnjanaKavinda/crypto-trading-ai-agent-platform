"""``futures-short-term-quality-v1`` sealed stage (#711 part 2).

Runs **once**, on 2024-01-01 -> 2026-12-04, through an exclusive claim file,
and only with the graduation record whose sha256 the owner posted on #516.
Pre-registration ``claude-question:short-term-prereg`` sections f-i, with the
answers in ``owner-answer:711-ambiguities`` and ``owner-answer:711-sealed``.
Research only: a PASS_TO_FORWARD is never actionable; forward confirmation in
the signal lab is required first.

Preflight, before the claim and before any 2024+ feature or score is
computed: a clean code commit, the record (sha256, ``graduates``), the trial
ledger N (ledger rows outside this study plus the record's screened-idea
count), full-file checks through 2026-12-05 (taker columns, settlements,
margin coverage), and the identity check against IF1's report.

The tested strategy trades the base trades (at the score's exit) whose score
is in the strong tier and that are in no filter's dropped tier, in one book:
50 % of equity per coin (IF1's ``Book`` with two slots), 1x isolated, 1,000
USDT, funding as settled, liquidation on the 1h mark. Every simulated trade
must reproduce its replayed net return exactly, or the run stops.
"""

from __future__ import annotations

import heapq
import json
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from decimal import Decimal, localcontext
from hashlib import sha256
from pathlib import Path
from typing import Any

from trading_platform_api.research import intraday_futures as if1
from trading_platform_api.research import selectivity, trial_ledger
from trading_platform_api.research import short_term as st
from trading_platform_api.research import statistics_v2 as v2
from trading_platform_api.research.carry_inputs import MarginSchedule
from trading_platform_api.research.futures_data import HOUR_MS
from trading_platform_api.research.provenance import Git, code_commit, run_git
from trading_platform_api.research.report import StudyError, _jsonable

D = Decimal
DAY_MS = 24 * HOUR_MS
CLAIM_NAME = f".{st.STUDY_ID}-sealed.claim.json"
REPORT_NAME = f"{st.STUDY_ID}-sealed.json"
LABEL = (
    "RESEARCH_SIMULATION_ONLY - sealed test; never actionable; a pass needs"
    " forward confirmation in the signal lab"
)
CAPITAL = D("1000")
MIN_STRONG_TRADES = 100
MIN_DAYS = 500
MIN_TIER_TRADES = 30
SHARPE_MIN = D("0.5")
MAX_DRAWDOWN = D("0.25")
FAMILY_ALPHA = D("0.05")
SEED = 20261213
MEAN_BLOCK_DAYS = 10
TIER_MEAN_BLOCK = 2
RANDOM_DRAWS = 1000
BEAT_SHARE = D("0.95")
OPEN_EXITS = ("SIGNAL_EXIT", "TIME_EXIT")


def sealed_window() -> if1.SetWindow:
    return if1.SetWindow(
        "sealed", st._ms(st.SEALED_START), st._ms(st.SEALED_END_EXCLUSIVE)
    )


# --------------------------------------------------------------------------
# Preflight


def load_record(path: Path, expected_sha256: str) -> dict[str, Any]:
    raw = path.read_bytes()
    if sha256(raw).hexdigest() != expected_sha256:
        raise StudyError(
            "the graduation record does not match the sha256 posted on #516;"
            " nothing was claimed"
        )
    record = json.loads(raw)
    if record.get("study") != st.STUDY_ID:
        raise StudyError("not a graduation record of this study; nothing was claimed")
    if record.get("graduates") is not True:
        raise StudyError("nothing graduated, so there is no sealed test to run")
    if type(record.get("ideas_screened")) is not int or record["ideas_screened"] < 1:
        raise StudyError("the record has no screened-idea count")
    return record


def ledger_trials(record: dict[str, Any], path: Path = trial_ledger.LEDGER_PATH) -> int:
    """N = trial versions outside this study + the record's screened ideas; if the
    ledger already holds this study's rows, their count must equal the record's."""
    rows, _digest = trial_ledger.load(path)
    own = [r for r in rows if r.protocol_id == st.STUDY_ID]
    others = [r for r in rows if r.protocol_id != st.STUDY_ID]
    ideas = record["ideas_screened"]
    if own and trial_ledger.trial_count(own) != ideas:
        raise StudyError(
            f"the ledger holds {trial_ledger.trial_count(own)} rows of this study,"
            f" not the record's {ideas}; nothing was claimed"
        )
    return trial_ledger.trial_count(others) + ideas


def sealed_checks(
    root: Path,
    margins: MarginSchedule,
    *,
    coins: tuple[str, ...] | None = None,
    taker: bool = True,
) -> dict[str, dict[str, if1.FileCheck]]:
    """IF1's reader on the full files through the sealed end (taker columns
    when ``taker``, warm-up, settlements, margin coverage); fails closed
    before any claim."""
    end = st._ms(st.SEALED_END_EXCLUSIVE)
    checks: dict[str, dict[str, if1.FileCheck]] = {}
    problems: list[str] = []
    coins = st.COINS if coins is None else coins
    for coin in coins:
        try:
            paths = st._source_files(root, coin)
            hours = paths["funding"].stem.rsplit("_", 1)[1]
            files = {
                "funding": if1.check_file(
                    paths["funding"], coin, "funding", "1h", hours
                ),
                "klines_1h": if1.check_file(paths["klines_1h"], coin, "klines", "1h"),
                "mark_1h": if1.check_file(paths["mark_1h"], coin, "mark", "1h"),
            }
        except (StudyError, ValueError, OSError, IndexError) as exc:
            problems.append(f"{coin}: {exc}")
            continue
        for name in ("klines_1h", "mark_1h"):
            if files[name].last_ms < end - HOUR_MS:
                problems.append(f"{coin} {name}: ends before the sealed end")
        if files["funding"].last_ms < end - int(hours.removesuffix("h")) * HOUR_MS:
            problems.append(f"{coin} funding: ends before the sealed end")
        with paths["klines_1h"].open("r", encoding="utf-8") as handle:
            handle.readline()
            if taker and handle.readline().strip().count(",") != 8:
                problems.append(f"{coin} klines_1h: no taker-buy columns")
        start = if1.start_check(
            paths["klines_1h"], files["klines_1h"].first_ms, if1.PROTOCOL
        )
        if start:
            problems.append(f"{coin} klines_1h: {start}")
        problems += if1.settlement_problems(
            root,
            coin,
            files,
            files["klines_1h"].first_ms,
            end,
            st.coin_protocol(coin, coins),
        )
        try:
            if1._check_margin_coverage(
                margins,
                coin,
                datetime.fromtimestamp(st._ms(if1.PROTOCOL.warmup_start) / 1000, UTC),
                datetime.fromtimestamp(end / 1000, UTC),
                if1.PROTOCOL.capital_usdt * 4,
            )
        except StudyError as exc:
            problems.append(str(exc))
        checks[coin] = files
    if problems:
        raise StudyError(
            "sealed inputs refused (nothing claimed): " + "; ".join(problems)
        )
    return checks


# --------------------------------------------------------------------------
# Tiers from the frozen record


def score_tier(record: dict[str, Any], value: Any) -> str:
    """strong / moderate / weak (or none) for the score, from the frozen cuts."""
    score = record["score"]
    cuts = None if score["cuts"] is None else (D(score["cuts"][0]), D(score["cuts"][1]))
    raw = st.raw_tier(score["feature"], value, cuts)
    if raw is None:
        return "none"
    if raw == score["strong"]:
        return "strong"
    if raw == score["weak"]:
        return "weak"
    return "moderate"


def dropped(record: dict[str, Any], values: dict[str, Any]) -> bool:
    for item in record.get("filters") or []:
        cuts = (
            None if item["cuts"] is None else (D(item["cuts"][0]), D(item["cuts"][1]))
        )
        if st.raw_tier(item["feature"], values[item["feature"]], cuts) == item["drop"]:
            return True
    return False


def kept(record: dict[str, Any], values: dict[str, Any]) -> bool:
    return score_tier(record, values[record["score"]["feature"]]) == "strong" and not (
        dropped(record, values)
    )


# --------------------------------------------------------------------------
# The book: selected trades, 50 % of equity per coin, daily equity


class MarkGap(StudyError):
    """A held position met a bar or a settlement without a mark price."""


@dataclass
class BookRun:
    daily_equity: list[Decimal]
    trades: list[if1.TradeRecord]
    liquidations: int
    skipped_no_margin: int
    unchecked_bars: int
    final_equity: Decimal
    max_drawdown: Decimal = D(0)
    returns: list[Decimal] = field(default_factory=list)


def run_book(
    root: Path,
    checks: dict[str, dict[str, if1.FileCheck]],
    margins: MarginSchedule,
    window: if1.SetWindow,
    trades: dict[str, list[st.BaseTrade]],
    level: str,
) -> BookRun:
    """Replay ``trades`` (one cost level) in one two-slot book; each simulated
    trade must reproduce the listed net return."""
    protocol = replace(
        if1.PROTOCOL,
        symbols=st.COINS,
        rules=(st.BASE_RULE,),
        timeframes=("1h",),
        slots=2,
    )
    book = if1.Book(st.BASE_RULE, st.LEVELS[level], protocol, margins, CAPITAL)
    by_entry = {
        coin: {t.entry_ms: t for t in trades.get(coin, [])} for coin in st.COINS
    }
    current: dict[str, st.BaseTrade] = {}
    funding = {
        coin: {
            int(row[0]): D(row[1])
            for row in if1.stream_rows(
                root / "um-futures" / checks[coin]["funding"].path,
                checks[coin]["funding"].sha256,
                window.end_ms,
            )
        }
        for coin in st.COINS
    }
    marks = {
        coin: if1.bars(
            if1.kline_path(root, coin, "mark", "1h"),
            checks[coin]["mark_1h"].sha256,
            window.end_ms,
        )
        for coin in st.COINS
    }
    next_mark = {coin: next(marks[coin], None) for coin in st.COINS}
    atr = {coin: if1.WilderAtr(protocol.atr_period) for coin in st.COINS}
    distance: dict[str, Decimal | None] = {coin: None for coin in st.COINS}
    last: dict[str, if1.Bar] = {}
    daily = [CAPITAL]

    def mark_for(coin: str, at: int) -> if1.Bar | None:
        while next_mark[coin] is not None and next_mark[coin].open_ms < at:  # type: ignore[union-attr]
            next_mark[coin] = next(marks[coin], None)
        found = next_mark[coin]
        return found if found is not None and found.open_ms == at else None

    merged = heapq.merge(
        *(
            (
                (bar.open_ms, index, coin, bar)
                for bar in if1.bars(
                    if1.kline_path(root, coin, "klines", "1h"),
                    checks[coin]["klines_1h"].sha256,
                    window.end_ms,
                )
            )
            for index, coin in enumerate(st.COINS)
        )
    )
    group: list[tuple[str, if1.Bar]] = []
    at_now = -1

    def process(at: int, items: list[tuple[str, if1.Bar]]) -> None:
        bar_marks = {coin: mark_for(coin, at) for coin, _ in items}
        for coin in st.COINS:
            rate = funding[coin].get(at)
            if rate is None or coin not in book.positions:
                continue
            mark = bar_marks.get(coin) or mark_for(coin, at)
            if mark is None:
                raise MarkGap(f"{coin} {if1._iso(at)}: settlement without a mark")
            book.settle(coin, at, rate, mark.open)
        for coin, bar in items:
            held = current.get(coin)
            if (
                held is not None
                and coin in book.positions
                and held.reason in OPEN_EXITS
                and bar.open_ms == held.exit_ms
            ):
                book.close(coin, bar.open, bar.open_ms, held.reason)
        for coin, bar in items:
            trade = by_entry[coin].get(bar.open_ms)
            if trade is None or coin in book.positions:
                continue
            step = distance[coin]
            if step is None:
                raise StudyError(f"{coin}: no ATR at the entry {if1._iso(bar.open_ms)}")
            book.enter(coin, bar, trade.side, step)
            if coin in book.positions:
                current[coin] = trade
        for coin, bar in items:
            if coin in book.positions and bar_marks[coin] is None:
                raise MarkGap(f"{coin} {if1._iso(bar.open_ms)}: a held bar has no mark")
            book.intrabar(coin, bar, bar_marks[coin], HOUR_MS)
        for coin, bar in items:
            held_position = book.positions.get(coin)
            if held_position is not None:
                held_position.bars += 1
                held_position.mtm = book.value(held_position, bar.close)
            value = atr[coin].update(bar.high, bar.low, bar.close)
            distance[coin] = (
                None if value is None else protocol.breakout_stop_atr * value
            )
            last[coin] = bar
        if (at + HOUR_MS) % DAY_MS == 0 and at + HOUR_MS > window.start_ms:
            daily.append(
                book.equity
                + sum((p.notional * p.mtm for p in book.positions.values()), D(0))
            )

    with localcontext() as context:
        context.prec = st.PRECISION
        for at, _index, coin, bar in merged:
            if at != at_now and group:
                process(at_now, group)
                group = []
            at_now = at
            group.append((coin, bar))
        if group:
            process(at_now, group)
        for coin in list(book.positions):
            book.close(
                coin, last[coin].close, last[coin].open_ms + HOUR_MS, "END_OF_SET"
            )
        for record in book.trades:
            listed = by_entry[record.symbol].get(record.entry_ms)
            if listed is None or (record.exit_ms, record.net_return) != (
                listed.exit_ms,
                listed.net,
            ):
                raise StudyError(
                    f"{record.symbol} {if1._iso(record.entry_ms)}: the book does not"
                    " reproduce the replayed trade"
                )
        peak, worst = D(0), D(0)
        for value in daily:
            peak = max(peak, value)
            if peak > 0:
                worst = max(worst, (peak - value) / peak)
        run = BookRun(
            daily,
            book.trades,
            book.liquidations,
            book.skipped_no_margin,
            book.unchecked_bars,
            book.equity,
            worst,
        )
        run.returns = v2.daily_net_returns(daily)
    return run


# --------------------------------------------------------------------------
# Figures, tests and the verdict


def _mean(values: list[Decimal]) -> Decimal | None:
    return sum(values, D(0)) / D(len(values)) if values else None


def figures(run: BookRun, nets: list[Decimal]) -> dict[str, Any]:
    wins = [n for n in nets if n > 0]
    losses = [n for n in nets if n < 0]
    pnl = [t.pnl for t in run.trades]
    gross_loss = -sum((p for p in pnl if p < 0), D(0))
    try:
        sharpe: Decimal | None = v2.moments(run.returns).annualised_sharpe
    except v2.StatisticsError:
        sharpe = None
    return {
        "trades": len(nets),
        "expectancy": _mean(nets),
        "win_rate": D(len(wins)) / D(len(nets)) if nets else None,
        "losses": len(losses),
        "mean_daily_net_return": _mean(run.returns),
        "days": len(run.returns),
        "annualised_sharpe": sharpe,
        "net_return": run.final_equity / CAPITAL - 1,
        "net_profit_usdt": run.final_equity - CAPITAL,
        "profit_factor": sum((p for p in pnl if p > 0), D(0)) / gross_loss
        if gross_loss
        else None,
        "max_drawdown": run.max_drawdown,
        "liquidations": run.liquidations,
        "skipped_no_margin": run.skipped_no_margin,
    }


def breakdown(
    trades: list[st.BaseTrade],
    values: dict[tuple[str, int], dict[str, Any]],
    regime_cuts: list[str] | None,
) -> dict[str, Any]:
    """Descriptive: trades and net return per trade by volatility regime (the
    sandbox cut values), year, coin and side (owner-answer:711-sealed 5)."""
    cuts = None if not regime_cuts else (D(regime_cuts[0]), D(regime_cuts[1]))
    groups: dict[str, dict[str, list[Decimal]]] = {
        "regime": {},
        "year": {},
        "coin": {},
        "side": {},
    }
    for t in trades:
        value = values[(t.coin, t.signal_close_ms)]["vol_regime"]
        regime = (
            "unknown"
            if cuts is None or value is None
            else st.raw_tier("vol_regime", value, cuts) or "unknown"
        )
        keys = {
            "regime": regime,
            "year": str(st._year(t.entry_ms)),
            "coin": t.coin,
            "side": "long" if t.side > 0 else "short",
        }
        for name, key in keys.items():
            groups[name].setdefault(key, []).append(t.net)
    return {
        name: {
            key: {"trades": len(nets), "net_per_trade": _mean(nets)}
            for key, nets in sorted(table.items())
        }
        for name, table in groups.items()
    }


def tier_outcome(test: dict[str, Any]) -> str:
    """owner-answer:711-sealed 1: INCONCLUSIVE -> UNDERPOWERED; point estimate
    <= 0 -> FAIL; > 0 with lower bound <= 0 -> UNDERPOWERED; else PASS."""
    if test["status"] == selectivity.INCONCLUSIVE:
        return "UNDERPOWERED"
    means = test["mean_result"]
    if means["strong"] - means["weak"] <= 0:
        return "FAIL"
    return "PASS" if test["lower_bound"] > 0 else "UNDERPOWERED"


def verdict(result: dict[str, Any]) -> tuple[str, list[str]]:
    """The pre-registered order (i), with owner-answer:711-sealed 1 and 7."""
    one, stressed = result["filtered"]["1x"], result["filtered"]["1.5x"]
    if result.get("unavailable"):
        return "UNAVAILABLE", [result["unavailable"]]
    if one["trades"] < MIN_STRONG_TRADES or one["days"] < MIN_DAYS:
        return "UNDERPOWERED", ["SAMPLE_MINIMUM_NOT_MET"]
    fails = []
    for name, item in (("1x", one), ("1.5x", stressed)):
        if (item["mean_daily_net_return"] or D(0)) <= 0 or (
            item["expectancy"] or D(0)
        ) <= 0:
            fails.append(f"NET_NOT_POSITIVE_{name}")
    if one["max_drawdown"] > MAX_DRAWDOWN:
        fails.append("MAX_DRAWDOWN")
    if one["liquidations"]:
        fails.append("LIQUIDATION")
    if one["annualised_sharpe"] is None or one["annualised_sharpe"] < SHARPE_MIN:
        fails.append("SHARPE_BELOW_0.5")
    if result["random_filter_control"]["status"] != selectivity.PASS:
        fails.append("RANDOM_FILTER_CONTROL")
    if result["paired_edge_test"]["status"] != selectivity.PASS:
        fails.append("PAIRED_EDGE_TEST")
    if result["tier_test_outcome"] == "FAIL":
        fails.append("TIER_TEST")
    if fails:
        return "FAIL", fails
    under = []
    if result["edge_lower_bound"] <= 0:
        under.append("EDGE_TEST")
    if result["tier_test_outcome"] == "UNDERPOWERED":
        under.append("TIER_TEST")
    if under:
        return "UNDERPOWERED", under
    return "PASS_TO_FORWARD", []


@dataclass
class Prepared:
    """The unfiltered base lists and their two books, proven before the claim."""

    lists: dict[str, dict[str, list[st.BaseTrade]]]
    base_books: dict[str, BookRun]


def prepare_base(
    root: Path,
    checks: dict[str, dict[str, if1.FileCheck]],
    margins: MarginSchedule,
    record: dict[str, Any],
    window: if1.SetWindow | None = None,
) -> Prepared:
    """Pre-claim (claude-review:716): the base trade lists at the score's exit
    and the base book at both cost levels. No feature, score or filter is
    used, so nothing new is revealed (IF1 reported these base results). A book
    that does not reproduce its trades, or a mark gap, refuses with nothing
    claimed."""
    window = window or sealed_window()
    hold = st.EXITS[record["score"]["exit"]]
    with localcontext() as context:
        context.prec = st.PRECISION
        lists: dict[str, dict[str, list[st.BaseTrade]]] = {"1x": {}, "1.5x": {}}
        for coin in st.COINS:
            replayed = st.base_trades(root, coin, checks[coin], window, margins)
            for level in st.LEVELS:
                lists[level][coin] = (
                    replayed[level]
                    if hold is None
                    else st.time_exit_trades(
                        root, coin, checks[coin], window, margins, replayed[level], hold
                    )
                )
        try:
            books = {
                level: run_book(root, checks, margins, window, lists[level], level)
                for level in st.LEVELS
            }
        except StudyError as exc:  # includes MarkGap
            raise StudyError(
                f"base book check failed before the claim (nothing claimed): {exc}"
            ) from None
    return Prepared(lists, books)


def evaluate(
    root: Path,
    checks: dict[str, dict[str, if1.FileCheck]],
    margins: MarginSchedule,
    record: dict[str, Any],
    trials: int,
    window: if1.SetWindow | None = None,
    prepared: Prepared | None = None,
) -> dict[str, Any]:
    """Everything after the claim: features, tiers, the filtered books, the
    tests and the verdict (the base lists and books come from the preflight)."""
    window = window or sealed_window()
    prepared = prepared or prepare_base(root, checks, margins, record, window)
    lists = prepared.lists
    quantile = FAMILY_ALPHA / D(trials)
    with localcontext() as context:
        context.prec = st.PRECISION
        values: dict[tuple[str, int], dict[str, Any]] = {}
        for coin in st.COINS:
            wanted = {
                t.signal_close_ms: t.side
                for level in st.LEVELS
                for t in lists[level][coin]
            }
            for at, row in st.features_at(
                root, coin, checks[coin], window.end_ms, wanted
            ).items():
                values[(coin, at)] = row
        selected = {
            level: {
                coin: [
                    t
                    for t in lists[level][coin]
                    if kept(record, values[(coin, t.signal_close_ms)])
                ]
                for coin in st.COINS
            }
            for level in st.LEVELS
        }
        result: dict[str, Any] = {"trials": trials, "quantile": quantile}
        books: dict[str, dict[str, BookRun]] = {
            "filtered": {},
            "base": dict(prepared.base_books),
        }
        try:
            for level in st.LEVELS:
                books["filtered"][level] = run_book(
                    root, checks, margins, window, selected[level], level
                )
        except MarkGap as exc:
            result["unavailable"] = f"MARK_GAP_WHILE_HELD: {exc}"
            result["verdict"], result["reasons"] = verdict(
                {
                    "unavailable": result["unavailable"],
                    "filtered": {"1x": {}, "1.5x": {}},
                }
            )
            return result
        for name in ("filtered", "base"):
            result[name] = {}
            for level in st.LEVELS:
                chosen = selected[level] if name == "filtered" else lists[level]
                nets = [t.net for coin in st.COINS for t in chosen[coin]]
                result[name][level] = figures(books[name][level], nets)
            if any(books[name][level].unchecked_bars for level in st.LEVELS):
                result["unavailable"] = "MARK_GAP_WHILE_HELD"
        base_1x = sorted(
            (t for coin in st.COINS for t in lists["1x"][coin]),
            key=lambda t: t.entry_ms,
        )
        flags = [kept(record, values[(t.coin, t.signal_close_ms)]) for t in base_1x]
        tiers = [
            {
                "tier": score_tier(
                    record,
                    values[(t.coin, t.signal_close_ms)][record["score"]["feature"]],
                ),
                "result": t.net,
            }
            for t in base_1x
        ]
        tier = selectivity.tier_test(
            tiers,
            minimum=MIN_TIER_TRADES,
            quantile=quantile,
            seed=SEED,
            mean_block=TIER_MEAN_BLOCK,
        )
        result["tier_test"] = tier
        result["tier_test_outcome"] = tier_outcome(tier)
        result["random_filter_control"] = selectivity.random_filter_control(
            [t.net for t in base_1x],
            flags,
            draws=RANDOM_DRAWS,
            seed=SEED,
            beat_share=BEAT_SHARE,
        )
        result["paired_edge_test"] = selectivity.paired_edge_test(
            books["filtered"]["1x"].returns,
            books["base"]["1x"].returns,
            mean_block=MEAN_BLOCK_DAYS,
            quantile=quantile,
            seed=SEED,
        )
        returns = books["filtered"]["1x"].returns
        resamples = v2.resample_count(quantile)
        result["edge_lower_bound"] = v2.bootstrap_lower_bound(
            returns,
            mean_block=MEAN_BLOCK_DAYS,
            resamples=resamples,
            seed=SEED,
            quantile=quantile,
        )
        result["edge_resamples"] = resamples
        result["kept_and_avoided"] = selectivity.kept_and_avoided(
            [{"pnl": t.net} for t in base_1x], flags
        )
        regime_cuts = (record.get("regime_cuts") or {}).get("vol_regime")
        result["by_group"] = {
            "base": breakdown(base_1x, values, regime_cuts),
            "filtered": breakdown(
                [t for t, flag in zip(base_1x, flags, strict=True) if flag],
                values,
                regime_cuts,
            ),
        }
        means = tier["mean_result"]
        result["aggtrades_condition_met"] = bool(
            means["strong"] is not None
            and means["moderate"] is not None
            and means["weak"] is not None
            and means["strong"] > means["moderate"] > means["weak"]
            and result["tier_test_outcome"] != "FAIL"
        )
        result["trade_lists_sha256"] = {
            f"{coin}:{level}": st.trades_sha256(lists[level][coin])
            for coin in st.COINS
            for level in st.LEVELS
        }
        result["verdict"], result["reasons"] = verdict(result)
    return result


def run_sealed(
    data: Path,
    out: Path,
    margin_path: Path,
    record_path: Path,
    record_sha256: str,
    if1_report: Path,
    *,
    repo: Path,
    git: Git | None = None,
    ledger_path: Path = trial_ledger.LEDGER_PATH,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Preflight, claim once, evaluate, write the report."""
    commit = code_commit(git or run_git(st._repo(repo)))
    record = load_record(record_path, record_sha256)
    trials = ledger_trials(record, ledger_path)
    margins = st.load_margins(margin_path)
    checks = sealed_checks(data, margins)
    with localcontext() as context:
        context.prec = st.PRECISION
        identity = st.identity_check(data, checks, margins, if1_report)
    prepared = prepare_base(data, checks, margins, record)
    claim = data / CLAIM_NAME
    try:
        with claim.open("x", encoding="utf-8", newline="\n") as handle:
            handle.write(
                json.dumps(
                    {
                        "study": st.STUDY_ID,
                        "graduation_record_sha256": record_sha256,
                        "code_commit": commit,
                        "claimed_at": (now or datetime.now(UTC))
                        .astimezone(UTC)
                        .isoformat(),
                    },
                    sort_keys=True,
                )
                + "\n"
            )
    except FileExistsError:
        raise StudyError("the sealed test was already claimed; no repeat run") from None
    failure: str | None = None
    try:
        result = evaluate(data, checks, margins, record, trials, prepared=prepared)
    except StudyError as exc:
        # The run is spent; it is still recorded (claude-review:716).
        failure = str(exc)
        result = {"verdict": "UNAVAILABLE", "reasons": [f"POST_CLAIM_ERROR: {exc}"]}
    report = {
        "label": LABEL,
        "study": st.STUDY_ID,
        "preregistration": st.PREREGISTRATION,
        "code_commit": commit,
        "graduation_record_sha256": record_sha256,
        "window": {"start": st.SEALED_START, "end_exclusive": st.SEALED_END_EXCLUSIVE},
        "costs_round_trip": {
            "1x": st.round_trip_cost(),
            "1.5x": st.round_trip_cost(D("1.5")),
        },
        "identity_check": identity,
        "inputs": {
            f"{coin}:{name}": check.sha256
            for coin, files in checks.items()
            for name, check in files.items()
        }
        | {"margin_file": sha256(margin_path.read_bytes()).hexdigest()},
        **result,
        "actionable": False,
    }
    out.mkdir(parents=True, exist_ok=True)
    text = json.dumps(_jsonable(report), sort_keys=True, indent=2) + "\n"
    with (out / REPORT_NAME).open("x", encoding="utf-8", newline="\n") as handle:
        handle.write(text)
    if failure is not None:
        raise SealedRunFailed(
            f"the sealed run failed after the claim and is recorded as UNAVAILABLE"
            f" in {out / REPORT_NAME}: {failure}"
        )
    return report


class SealedRunFailed(StudyError):
    """The claim was spent; the report records UNAVAILABLE and the reason."""
