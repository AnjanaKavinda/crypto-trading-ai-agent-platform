"""F-VT ``futures-vt-trend-v1``: the owner-approved pre-registration (#679).

Pre-registration: ``claude-note:F-VT-final`` on #516 (comment 7632801895),
approved in ``owner-answer:F-VT`` (7632732272), with ``owner-answer:F-VT-risk``
(7632861386: per-coin volatility target 0.10) and
``owner-answer:F-VT-holdout-data`` (7633143609). Built on the V2 framework
(``statistics_v2``, ``trial_ledger``, ``provenance``) and the F-XS book
(fills, funding, liquidation and mark-gap handling of ``xs_trend``).

BTCUSDT and ETHUSDT perpetuals, each long or short by its rule's direction,
sized by inverse 30-day volatility, traded on a direction change and at every
Monday 00:00 UTC reset (the difference only). Two base rules (VT-EMA, VT-TS84)
and their weak-tier-flat filter variants (VT-EMA-S, VT-TS84-S). Simulation
only: no order path, no trading, promotion or live authority.

This module holds the protocol, the rules, the scores and the book replay.
``vt_study`` validates the files, runs the sets and writes the report.
"""

from __future__ import annotations

from collections.abc import Iterator, Mapping, Sequence
from dataclasses import asdict, dataclass, field, replace
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any, cast

from trading_platform_api.research.carry import digest
from trading_platform_api.research.carry_inputs import MarginSchedule
from trading_platform_api.research.futures_data import HOUR_MS
from trading_platform_api.research.indicators import ema
from trading_platform_api.research.report import StudyError
from trading_platform_api.research.xs_trend import Bar, Book, Ledger, Position, _Peek

D = Decimal
DAY_MS = 24 * HOUR_MS
ISSUE = "https://github.com/AnjanaKavinda/crypto-trading-ai-agent-platform/issues/516"
EMA_RULE = "EMA20_GT_EMA50"
TS_RULE = "RETURN_84D"


def ms(value: str) -> int:
    return int(datetime.fromisoformat(value).replace(tzinfo=UTC).timestamp() * 1000)


def iso(value: int) -> str:
    return datetime.fromtimestamp(value / 1000, UTC).isoformat().replace("+00:00", "Z")


@dataclass(frozen=True)
class Rule:
    candidate_id: str
    strategy_id: str
    signal: str  # EMA_RULE or TS_RULE
    filtered: bool  # flat on a coin while its score is in the weak tier
    version: int = 1

    @property
    def base_id(self) -> str:
        return self.candidate_id.removesuffix("-S")

    def describe(self) -> dict[str, Any]:
        direction = (
            "long while EMA20 > EMA50 of daily closes, short while EMA20 < EMA50"
            if self.signal == EMA_RULE
            else "long while the 84-day return > 0, short while < 0"
        )
        score = (
            "|EMA20 / EMA50 - 1| / 30-day daily volatility"
            if self.signal == EMA_RULE
            else "|84-day return| / (30-day daily volatility x sqrt(84))"
        )
        return {
            "candidate_id": self.candidate_id,
            "strategy_id": self.strategy_id,
            "version": self.version,
            "direction": direction,
            "sizing": "notional = 50% of equity x min(1, 0.10 / (30-day sample "
            "std of daily close-to-close returns x sqrt(365)))",
            "trades": "on a direction change and every Monday 00:00 UTC reset; "
            "the difference only",
            "strength_score": score,
            "filter": "flat on a coin while its Monday score is in the weak "
            "development tercile"
            if self.filtered
            else None,
        }

    @property
    def content_sha256(self) -> str:
        return digest(self.describe())


CANDIDATES = (
    Rule("VT-EMA", "vt-ema", EMA_RULE, False),
    Rule("VT-TS84", "vt-ts84", TS_RULE, False),
    Rule("VT-EMA-S", "vt-ema-s", EMA_RULE, True),
    Rule("VT-TS84-S", "vt-ts84-s", TS_RULE, True),
)
BASES = tuple(rule for rule in CANDIDATES if not rule.filtered)


@dataclass(frozen=True)
class VtProtocol:
    """Every number of the approved text; a change is a new version."""

    protocol_id: str = "futures-vt-trend"
    version: int = 1
    preregistration: str = f"{ISSUE}#issuecomment-7632801895"
    approval: str = f"{ISSUE}#issuecomment-7632732272"
    risk_answer: str = f"{ISSUE}#issuecomment-7632861386"
    holdout_data_answer: str = f"{ISSUE}#issuecomment-7633143609"
    symbols: tuple[str, ...] = ("BTCUSDT", "ETHUSDT")
    candidates: tuple[str, ...] = tuple(c.candidate_id for c in CANDIDATES)
    daily_start: str = "2019-12-01"
    hourly_start: str = "2019-12-24"
    development_start: str = "2021-01-01"
    development_end_exclusive: str = "2026-12-05"
    holdout_start: str = "2020-03-01"
    holdout_end_exclusive: str = "2021-01-01"
    signal: str = "daily close (00:00 UTC), filled at the 1h open at that time"
    leg_fraction: Decimal = D("0.5")
    vol_target: Decimal = D("0.10")
    vol_days: int = 30
    ema_fast: int = 20
    ema_slow: int = 50
    return_days: int = 84
    days_per_year: int = 365
    capital_usdt: Decimal = D("1000")
    leverage: Decimal = D("1")
    taker_fee: Decimal = D("0.0005")
    # The F-XS book's slippage fields: 3 bps per side on both coins.
    slippage_majors: Decimal = D("0.0003")
    slippage_others: Decimal = D("0.0003")
    cost_stress: Decimal = D("1.5")
    # V2 edge test (pre-registration).
    mean_block_days: int = 13
    bootstrap_seed: int = 20261212
    family_alpha: Decimal = D("0.05")
    min_development_days: int = 500
    min_direction_periods: int = 40
    min_holdout_days: int = 250
    development_min_sharpe: Decimal = D("0.5")
    development_max_drawdown: Decimal = D("0.25")
    development_positive_years: int = 4
    development_years: int = 6
    holdout_min_sharpe: Decimal = D("0.3")
    holdout_max_drawdown: Decimal = D("0.25")
    target_sharpe: Decimal = D("1.0")
    ledger_minimum_n: int = 24
    required_ledger_studies: tuple[tuple[str, int], ...] = (("futures-xs-trend", 3),)
    # Selectivity (section 5 of the selective-trading design).
    tier_min_trades: int = 30
    random_filters: int = 1000
    random_filter_beat_share: Decimal = D("0.95")
    correlation_start: str = "2021-01-01"
    correlation_end_exclusive: str = "2025-01-01"

    def describe(self) -> dict[str, Any]:
        body = asdict(self)
        body["candidate_rules"] = [c.describe() for c in CANDIDATES]
        return body

    @property
    def content_sha256(self) -> str:
        return digest(self.describe())


PROTOCOL = VtProtocol()

# Mechanics the approved text left open, fixed before any result (the report
# lists them; mechanics not listed follow owner-answer:fxs-build-details).
BUILD_DETAILS = (
    "1. Signals use the daily candles closed at the 00:00 UTC signal time (the "
    "last one opens 24 hours earlier); fills at the open of the 1h bar opening "
    "then. EMA is the platform's registered EMA (SMA seed) over every daily "
    "close from the daily file's first candle.",
    "2. Realised volatility: sample standard deviation (T - 1) of the 30 daily "
    "close-to-close returns ending at the signal close, x sqrt(365); a coin's "
    "notional is 50% of equity (marked at the fill opens) x min(1, 0.10 / that "
    "volatility), signed by its direction.",
    "3. Each set starts flat with 1,000 USDT and opens both coins at its first "
    "00:00; after that a coin trades when its direction changes (resized "
    "fresh) and every Monday 00:00 (resized; the difference only). A rule "
    "value exactly equal to its threshold keeps the current direction.",
    "4. A coin whose 1h open is missing at a fill waits for its next 1h bar; "
    "the other coin fills on time.",
    "5. Liquidation, funding, the daily 00:00 equity and the 1.5x run follow "
    "the F-XS book (owner-answer:fxs-build-details 3-5, 10); a liquidated coin "
    "stays flat until its next trade time; any held hour without a mark gives "
    "the candidate UNAVAILABLE, MARK_GAP_WHILE_HELD (owner-answer:fxs-mark-gaps).",
    "6. Positive calendar years: each calendar year in the set, measured from "
    "the 00:00 equity at its first day in the set to its last (2026 runs to "
    "2026-12-05).",
    "7. Completed direction periods: per coin, each direction run that ends "
    "in a direction change inside the set; both coins summed.",
    "8. Coin-week (owner decision 1A): one coin held after a Monday reset, to "
    "the next Monday reset; its result is that coin's P&L over the week "
    "(fees, funding, liquidation included; the Monday reset fee belongs to the "
    "week it starts) divided by its notional after the reset fill. Weeks cut "
    "by the set end are not counted.",
    "9. Strength tiers: the development-set Monday scores of both coins, "
    "sorted; weak < the value at index n // 3, strong >= the value at index "
    "2n // 3, moderate between. Fixed from scores only, before the holdout.",
    "10. Filter variants: at each Monday reset a coin whose score is weak is "
    "set flat for that week; a coin held at the reset follows its base rule "
    "(including a direction change) until the next reset.",
    "11. Tier test (holdout): mean coin-week result of the strong tier minus "
    "the weak tier; each tier resampled with the V2 stationary bootstrap (mean "
    "block 2 coin-weeks), paired by resample index; lower bound at 5% / N.",
    "12. Random-filter control (development): 1,000 random draws (seed "
    "20261212), each dropping as many of the base's coin-weeks as the filter "
    "drops; the filter's kept base coin-weeks' net P&L must exceed at least "
    "95% of the draws' kept net P&L.",
    "13. A filter variant whose base is not positive after costs on "
    "development (neither all D hurdles met nor step-5 UNDERPOWERED) is not "
    "tested: FAIL, NOT_TESTED_BASE_NOT_POSITIVE.",
    "14. Deflated-Sharpe and edge-test N = distinct strategy versions in the "
    "trial ledger at run time plus F-VT's four; the ledger must count at "
    "least 24 and hold F-XS's three versions.",
    "15. The holdout lies before development, so development's indicators "
    "warm up on daily closes from late 2020 (inside the holdout months). The "
    "development stage computes no position, trade or return before "
    "2021-01-01, and reads no 1h kline, mark or funding row before it.",
)


# --------------------------------------------------------------------------
# Signals.


@dataclass(frozen=True)
class Signal:
    """A coin's rule inputs at one signal close."""

    ema_fast: Decimal | None
    ema_slow: Decimal | None
    return_84: Decimal | None
    vol_daily: Decimal | None

    def direction(self, rule: Rule) -> int | None:
        if rule.signal == EMA_RULE:
            if self.ema_fast is None or self.ema_slow is None:
                return None
            gap = self.ema_fast - self.ema_slow
        else:
            if self.return_84 is None:
                return None
            gap = self.return_84
        return 1 if gap > 0 else -1 if gap < 0 else 0

    def score(self, rule: Rule, p: VtProtocol = PROTOCOL) -> Decimal | None:
        if self.vol_daily is None or self.vol_daily == 0:
            return None
        if rule.signal == EMA_RULE:
            if self.ema_fast is None or not self.ema_slow:
                return None
            return abs(self.ema_fast / self.ema_slow - 1) / self.vol_daily
        if self.return_84 is None:
            return None
        return abs(self.return_84) / (self.vol_daily * D(p.return_days).sqrt())

    def fraction(self, p: VtProtocol = PROTOCOL) -> Decimal:
        """Unsigned share of equity: 50% x min(1, target / annual volatility)."""
        if self.vol_daily is None:
            raise StudyError("No 30-day volatility at a trade time (warm-up).")
        annual = self.vol_daily * D(p.days_per_year).sqrt()
        if annual == 0:
            return p.leg_fraction
        return p.leg_fraction * min(D(1), p.vol_target / annual)


def signals(
    closes: Mapping[int, Decimal], p: VtProtocol = PROTOCOL
) -> dict[int, Signal]:
    """Signal time (the 00:00 after a daily close) -> that coin's rule inputs.

    The daily candles must be contiguous; a gap fails closed.
    """
    days = sorted(closes)
    if not days:
        raise StudyError("No daily closes.")
    if any(b - a != DAY_MS for a, b in zip(days, days[1:])):
        raise StudyError("The daily closes have a gap (fails closed).")
    prices = [closes[day] for day in days]
    if any(price <= 0 for price in prices):
        raise StudyError("A daily close is not positive.")
    fast, slow = ema(prices, p.ema_fast), ema(prices, p.ema_slow)
    out: dict[int, Signal] = {}
    for index, day in enumerate(days):
        ret = (
            prices[index] / prices[index - p.return_days] - 1
            if index >= p.return_days
            else None
        )
        vol: Decimal | None = None
        if index >= p.vol_days:
            window = prices[index - p.vol_days : index + 1]
            daily = [b / a - 1 for a, b in zip(window, window[1:])]
            mean = sum(daily, D(0)) / D(len(daily))
            variance = sum(((r - mean) ** 2 for r in daily), D(0)) / D(len(daily) - 1)
            vol = variance.sqrt()
        out[day + DAY_MS] = Signal(fast[index], slow[index], ret, vol)
    return out


def tier_cutpoints(scores: Sequence[Decimal]) -> tuple[Decimal, Decimal]:
    """(weak below, strong from): build detail 9."""
    ordered = sorted(scores)
    if len(ordered) < 3:
        raise StudyError("Too few development scores to form tiers.")
    n = len(ordered)
    return ordered[n // 3], ordered[(2 * n) // 3]


def tier(score: Decimal | None, cut: tuple[Decimal, Decimal]) -> str:
    if score is None:
        return "weak"
    if score < cut[0]:
        return "weak"
    return "strong" if score >= cut[1] else "moderate"


def monday_scores(
    sigs: Mapping[str, Mapping[int, Signal]],
    rule: Rule,
    start_ms: int,
    end_ms: int,
    p: VtProtocol = PROTOCOL,
) -> list[Decimal]:
    """Every Monday score of both coins in [start, end) (for the tiers)."""
    out = []
    for at in range(start_ms, end_ms, DAY_MS):
        if datetime.fromtimestamp(at / 1000, UTC).weekday() != 0:
            continue
        for symbol in sorted(sigs):
            signal = sigs[symbol].get(at)
            value = None if signal is None else signal.score(rule, p)
            if value is None:
                raise StudyError(f"{symbol}: no score at {iso(at)} (warm-up).")
            out.append(value)
    return out


# --------------------------------------------------------------------------
# The book, replayed hour by hour.


@dataclass(frozen=True)
class Feed:
    """One coin's inputs for a set (rows before the set end only)."""

    daily_closes: Mapping[int, Decimal]  # daily open time -> close
    klines: Iterator[Bar]
    marks: Iterator[Bar]
    funding: Mapping[int, Decimal]


@dataclass
class VtResult:
    daily_equity: list[tuple[int, Decimal]]
    liquidations: int
    unchecked_bars: int
    direction_periods: int
    resets: int
    ledger: Ledger
    coin_weeks: list[dict[str, Any]]
    max_drawdown_1h_mark: Decimal = D(0)
    # vt-ema-paper-record-v1 (#516): the book just before the end close, for
    # a record that reports open positions. Information only; no study
    # figure reads these, and the rule and its digest are unchanged.
    open_positions: dict[str, Position] = field(default_factory=dict)
    last_closes: dict[str, Decimal] = field(default_factory=dict)
    equity_before_close: Decimal | None = None


def _is_monday(at: int) -> bool:
    return datetime.fromtimestamp(at / 1000, UTC).weekday() == 0


def run_set(
    feeds: Mapping[str, Feed],
    margins: MarginSchedule,
    start_ms: int,
    end_ms: int,
    *,
    rule: Rule | None,
    multiplier: Decimal = D(1),
    cut: tuple[Decimal, Decimal] | None = None,
    p: VtProtocol = PROTOCOL,
) -> VtResult:
    """Replay one set; ``rule=None`` is the vol-matched always-long benchmark."""
    if start_ms % DAY_MS or end_ms % DAY_MS or end_ms <= start_ms:
        raise StudyError("Sets start and end at 00:00 UTC.")
    if rule is not None and rule.filtered and cut is None:
        raise StudyError("A filter variant needs the development tiers.")
    sigs = {s: signals(f.daily_closes, p) for s, f in feeds.items()}
    book = Book(margins, multiplier, p.capital_usdt, cast(Any, p))
    klines = {s: _Peek(f.klines) for s, f in feeds.items()}
    marks = {s: _Peek(f.marks) for s, f in feeds.items()}
    direction: dict[str, int] = {}
    weak_week: dict[str, bool] = {s: False for s in feeds}
    pending: dict[str, Decimal] = {}  # unsigned target fraction x sign
    weeks: dict[str, dict[str, Any]] = {}
    coin_weeks: list[dict[str, Any]] = []
    periods = resets = 0
    last_close: dict[str, Decimal] = {}
    last_mark: dict[str, Decimal] = {}
    daily = [(start_ms, book.cash)]
    peak, hourly_drawdown = book.cash, D(0)

    def contribution(symbol: str, price: Decimal) -> Decimal:
        pos = book.positions.get(symbol)
        held = pos.qty * (price - pos.entry) if pos is not None else D(0)
        return book.ledger.pnl.get(symbol, D(0)) + held

    for at in range(start_ms, end_ms, HOUR_MS):
        bars = {s: klines[s].take(at) for s in sorted(feeds)}
        mark_bars = {s: marks[s].take(at) for s in sorted(feeds)}
        for symbol in sorted(feeds):
            rate = feeds[symbol].funding.get(at)
            mark = mark_bars[symbol]
            if rate is not None and symbol in book.positions:
                if mark is None:
                    raise StudyError(f"{symbol}: no mark at the settlement {iso(at)}")
                book.settle(symbol, at, rate, mark.open)
        if at % DAY_MS == 0:
            reset = at == start_ms or _is_monday(at)
            resets += reset
            for symbol in sorted(feeds):
                signal = sigs[symbol].get(at)
                if signal is None:
                    raise StudyError(f"{symbol}: no signal at {iso(at)} (warm-up).")
                if rule is None:
                    wanted = 1
                else:
                    value = signal.direction(rule)
                    if value is None:
                        raise StudyError(
                            f"{symbol}: rule input missing at {iso(at)} (warm-up)."
                        )
                    wanted = value if value != 0 else direction.get(symbol, 0)
                changed = symbol in direction and wanted != direction[symbol]
                if changed and direction[symbol] != 0:
                    periods += 1
                direction[symbol] = wanted
                now_bar = bars[symbol]
                price = now_bar.open if now_bar is not None else last_close.get(symbol)
                if reset and price is not None:
                    # Close the coin-week that this reset ends (build detail 8).
                    week = weeks.pop(symbol, None)
                    if week is not None and week["notional"]:
                        week["pnl"] = contribution(symbol, price) - week["c0"]
                        week["result"] = week["pnl"] / week["notional"]
                        del week["c0"]
                        coin_weeks.append(week)
                if reset:
                    if rule is not None and rule.filtered:
                        assert cut is not None
                        weak_week[symbol] = tier(signal.score(rule, p), cut) == "weak"
                    target = (
                        D(0)
                        if weak_week[symbol] or wanted == 0
                        else D(wanted) * signal.fraction(p)
                    )
                    pending[symbol] = target
                    if target != 0 and price is not None:
                        weeks[symbol] = {
                            "symbol": symbol,
                            "monday": iso(at),
                            "side": "long" if target > 0 else "short",
                            "score": None if rule is None else signal.score(rule, p),
                            "c0": contribution(symbol, price),
                            "notional": None,
                        }
                elif changed and not weak_week[symbol]:
                    pending[symbol] = (
                        D(0) if wanted == 0 else D(wanted) * signal.fraction(p)
                    )
        for symbol in sorted(pending):
            bar = bars[symbol]
            if bar is None:
                continue  # build detail 4: waits for its next 1h bar
            prices: dict[str, Decimal | None] = {}
            for held_symbol in book.positions:
                other = bars[held_symbol]
                prices[held_symbol] = (
                    other.open
                    if other is not None
                    else last_mark.get(held_symbol, last_close.get(held_symbol))
                )
            prices[symbol] = bar.open
            if any(value is None for value in prices.values()):
                continue
            equity = book.equity(cast(dict[str, Decimal], prices))
            held = book.positions[symbol].qty if symbol in book.positions else D(0)
            book.trade(
                symbol, pending.pop(symbol) * equity / bar.open - held, bar.open, at
            )
            week = weeks.get(symbol)
            if week is not None and week["notional"] is None:
                pos = book.positions.get(symbol)
                if pos is None:
                    del weeks[symbol]
                else:
                    week["notional"] = abs(pos.qty) * bar.open
        for symbol in sorted(feeds):
            book.check_liquidation(symbol, mark_bars[symbol])
            if (bar := bars[symbol]) is not None:
                last_close[symbol] = bar.close
            if (mark := mark_bars[symbol]) is not None:
                last_mark[symbol] = mark.close
        marked = {
            s: last_mark.get(s, last_close.get(s, pos.entry))
            for s, pos in book.positions.items()
        }
        equity = book.equity(marked)
        peak = max(peak, equity)
        if peak > 0:
            hourly_drawdown = max(hourly_drawdown, (peak - equity) / peak)
        if (at + HOUR_MS) % DAY_MS == 0 and at + HOUR_MS < end_ms:
            daily.append((at + HOUR_MS, equity))
    missing = [s for s in book.positions if s not in last_close]
    if missing:
        raise StudyError(f"No close to end the set for {', '.join(missing)}.")
    open_positions = {s: replace(pos) for s, pos in book.positions.items()}
    equity_before_close = equity
    book.close_all(last_close, end_ms)
    daily.append((end_ms, book.cash))
    peak = max(peak, book.cash)
    hourly_drawdown = max(hourly_drawdown, (peak - book.cash) / peak)
    return VtResult(
        daily_equity=daily,
        liquidations=book.liquidations,
        unchecked_bars=book.unchecked_bars,
        direction_periods=periods,
        resets=resets,
        ledger=book.ledger,
        coin_weeks=[w for w in coin_weeks if w["notional"]],
        max_drawdown_1h_mark=hourly_drawdown,
        open_positions=open_positions,
        last_closes=dict(last_close),
        equity_before_close=equity_before_close,
    )


def strategy_digests() -> dict[str, str]:
    return {c.candidate_id: c.content_sha256 for c in CANDIDATES}


def rule(candidate_id: str) -> Rule:
    for item in CANDIDATES:
        if item.candidate_id == candidate_id:
            return item
    raise StudyError(f"Unknown F-VT candidate {candidate_id}.")


__all__ = [
    "BASES",
    "BUILD_DETAILS",
    "CANDIDATES",
    "PROTOCOL",
    "Feed",
    "Rule",
    "Signal",
    "VtProtocol",
    "VtResult",
    "monday_scores",
    "rule",
    "run_set",
    "signals",
    "strategy_digests",
    "tier",
    "tier_cutpoints",
]
