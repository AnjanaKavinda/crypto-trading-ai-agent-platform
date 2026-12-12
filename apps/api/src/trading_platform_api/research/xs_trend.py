"""F-XS ``futures-xs-trend-v1``: the owner-approved pre-registration (#662).

Pre-registration: #516 ``claude-question:F-XS`` (comment 7577006244),
approved in ``owner-answer:F-XS`` (comment 7591148186), with Amendment 1
(``owner-answer:fxs-amendment-1``, comment 7613307595). Built on the V2
framework (#659): ``statistics_v2``, ``trial_ledger`` and ``provenance``.
Build details the text left open: ``claude-question:fxs-build-details``
(comments 7614184589 and 7614223587); ``BUILD_DETAILS`` lists them as built.

A cross-sectional trend book on 13 USD-M perpetuals: at each Monday 00:00 UTC
rebalance, long the 3 strongest and short the 3 weakest by the candidate's
score, 50% of equity per leg, 1x isolated, with taker fees, slippage, funding
as settled and a maintenance-tier liquidation check. Simulation only: no
order path, no trading, promotion or live authority.

This module holds the protocol, the scores and the portfolio book. The study
runner (``xs_study``) validates the files, runs the sets and writes the report.
"""

from __future__ import annotations

from collections.abc import Iterator, Mapping
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

from trading_platform_api.research.carry import digest
from trading_platform_api.research.carry_inputs import MarginSchedule
from trading_platform_api.research.futures_data import HOUR_MS
from trading_platform_api.research.report import StudyError

D = Decimal
DAY_MS = 24 * HOUR_MS
WEEK_MS = 7 * DAY_MS
SYMBOLS = (
    "BTCUSDT",
    "ETHUSDT",
    "BNBUSDT",
    "SOLUSDT",
    "XRPUSDT",
    "DOGEUSDT",
    "ADAUSDT",
    "AVAXUSDT",
    "LINKUSDT",
    "LTCUSDT",
    "DOTUSDT",
    "TRXUSDT",
    "BCHUSDT",
)
MAJORS = ("BTCUSDT", "ETHUSDT")
ISSUE = "https://github.com/AnjanaKavinda/crypto-trading-ai-agent-platform/issues/516"


def ms(value: str) -> int:
    return int(datetime.fromisoformat(value).replace(tzinfo=UTC).timestamp() * 1000)


def iso(value: int) -> str:
    return datetime.fromtimestamp(value / 1000, UTC).isoformat().replace("+00:00", "Z")


@dataclass(frozen=True)
class Candidate:
    candidate_id: str
    strategy_id: str
    lookback_days: int
    volatility_scaled: bool
    version: int = 1

    def describe(self) -> dict[str, Any]:
        return {
            "candidate_id": self.candidate_id,
            "strategy_id": self.strategy_id,
            "version": self.version,
            "score": (
                f"{self.lookback_days}-day return / {self.lookback_days}-day "
                "sample volatility of daily returns"
                if self.volatility_scaled
                else f"{self.lookback_days}-day return"
            ),
            "skip_days": 1,
            "longs": 3,
            "shorts": 3,
        }

    @property
    def content_sha256(self) -> str:
        return digest(self.describe())


CANDIDATES = (
    Candidate("XS-28", "xs-28", 28, False),
    Candidate("XS-84", "xs-84", 84, False),
    Candidate("XS-28v", "xs-28v", 28, True),
)


@dataclass(frozen=True)
class XsProtocol:
    """Every number of the approved text; a change is a new version."""

    protocol_id: str = "futures-xs-trend"
    version: int = 1
    preregistration: str = f"{ISSUE}#issuecomment-7577006244"
    approval: str = f"{ISSUE}#issuecomment-7591148186"
    amendment_1: str = f"{ISSUE}#issuecomment-7613307595"
    # owner-answer:fxs-sol-start (#685), made before any result: SOLUSDT
    # inputs are accepted from this recorded start (its file records no
    # listing), only when it is no later than the earliest timestamp read.
    amendment_2: str = f"{ISSUE}#issuecomment-7645149932"
    late_starts: tuple[tuple[str, str], ...] = (("SOLUSDT", "2020-10-01"),)
    symbols: tuple[str, ...] = SYMBOLS
    candidates: tuple[str, ...] = tuple(c.candidate_id for c in CANDIDATES)
    warmup_start: str = "2020-06-01"
    development_start: str = "2021-01-01"
    development_end_exclusive: str = "2025-01-01"
    holdout_start: str = "2025-01-01"
    holdout_end_exclusive: str = "2026-12-05"
    rebalance: str = "Monday 00:00 UTC, filled at the 1h open at that time"
    longs: int = 3
    shorts: int = 3
    leg_fraction: Decimal = D("0.5")
    capital_usdt: Decimal = D("1000")
    leverage: Decimal = D("1")
    taker_fee: Decimal = D("0.0005")
    slippage_majors: Decimal = D("0.0003")
    slippage_others: Decimal = D("0.0005")
    cost_stress: Decimal = D("1.5")
    # V2 edge test (owner-answer:V2-design; F-XS text).
    mean_block_days: int = 10
    bootstrap_resamples: int = 20_000
    bootstrap_seed: int = 20261210
    bootstrap_quantile: Decimal = D("0.05") / D(3)
    deflated_sharpe_minimum: Decimal = D("0.95")
    min_development_days: int = 500
    min_development_rebalances: int = 150
    development_min_sharpe: Decimal = D("0.5")
    development_max_drawdown: Decimal = D("0.25")
    development_positive_years: int = 3
    development_years: int = 4
    holdout_min_sharpe: Decimal = D("0.3")
    holdout_max_drawdown: Decimal = D("0.25")
    target_sharpe: Decimal = D("1.0")  # owner-answer:V2-design, MDS80 compare
    ledger_minimum_n: int = 15

    def describe(self) -> dict[str, Any]:
        body = asdict(self)
        body["candidate_rules"] = [c.describe() for c in CANDIDATES]
        return body

    @property
    def content_sha256(self) -> str:
        return digest(self.describe())


PROTOCOL = XsProtocol()

# claude-question:fxs-build-details (with its correction): the mechanics the
# approved text left open, as built. The report lists them.
BUILD_DETAILS = (
    "1. Fills at the open of the 1h bar that opens at the Monday 00:00 UTC "
    "rebalance (scores use daily candles closed by then).",
    "2. At each rebalance every target position is 1/6 of equity marked at the "
    "fill open: a coin that stays is resized by the difference only, a coin "
    "that leaves is closed, a coin that enters is opened; costs on the traded "
    "notional only.",
    "3. Max drawdown and every return use the daily 00:00 UTC equity, marked "
    "on the mark close of the 23:00 bar before it. The report also shows the "
    "max drawdown on every 1h mark, as information only (no hurdle).",
    "4. Liquidation is checked every 1h bar on the mark low (longs) or high "
    "(shorts) against the 13-symbol margin file (carry Amendment 1 rule); it "
    "loses the position's margin and the funding left in it. A liquidated "
    "coin stays out until the next rebalance. A held hour without a mark is "
    "counted (liquidation_unchecked_bars); a candidate with any such hour in "
    "any run gets no verdict: UNAVAILABLE, MARK_GAP_WHILE_HELD "
    "(owner-answer:fxs-mark-gaps).",
    "5. Funding: each settlement after the entry fill and before the set end, "
    "on the mark open, to the position's units; a short receives positive "
    "funding.",
    "6. s is the last closed day before the skipped day. XS-28 = "
    "close(s)/close(s-28) - 1; XS-84 = close(s)/close(s-84) - 1; XS-28v = "
    "XS-28 / sample std of the 28 daily close-to-close returns ending at s. "
    "Ties: symbol ascending for longs, descending for shorts.",
    "7. A coin missing a daily candle in its lookback is not eligible; fewer "
    "than 6 eligible coins fails the run closed.",
    "8. Each set starts flat with 1,000 USDT; the first rebalance is the first "
    "Monday on or after its start; at its end the book closes at the close of "
    "the last 1h bar before the end, with exit costs.",
    "9. The equal-weight basket (information only) is 100% long the eligible "
    "coins, rebalanced at the same fills with the same costs and funding.",
    "10. The 1.5x run multiplies fees and slippage by 1.5; funding unchanged.",
    "11. Deflated-Sharpe N = distinct strategy versions in the trial ledger at "
    "run time plus F-XS's three, never hard-coded; the ledger must count at "
    "least 15, its chain must be intact, and IF1's result must be recorded in "
    "it (owner-answer:fxs-build-details). The report states the N used.",
)


def slippage(symbol: str, p: XsProtocol = PROTOCOL) -> Decimal:
    return p.slippage_majors if symbol in MAJORS else p.slippage_others


# --------------------------------------------------------------------------
# Scores and selection.


def score(
    closes: Mapping[int, Decimal], rebalance_ms: int, candidate: Candidate
) -> Decimal | None:
    """The candidate's score at a Monday 00:00 rebalance, or None when the
    coin is not eligible (a daily candle missing in its lookback)."""
    last = rebalance_ms - 2 * DAY_MS  # s: the day before the skipped day
    days = [last - i * DAY_MS for i in range(candidate.lookback_days, -1, -1)]
    if any(day not in closes for day in days):
        return None
    prices = [closes[day] for day in days]
    if any(price <= 0 for price in prices):
        raise StudyError("A daily close is not positive.")
    change = prices[-1] / prices[0] - 1
    if not candidate.volatility_scaled:
        return change
    daily = [today / yesterday - 1 for yesterday, today in zip(prices, prices[1:])]
    mean = sum(daily, D(0)) / D(len(daily))
    variance = sum(((r - mean) ** 2 for r in daily), D(0)) / D(len(daily) - 1)
    if variance == 0:
        return None
    return change / variance.sqrt()


def select(
    scores: Mapping[str, Decimal | None], p: XsProtocol = PROTOCOL
) -> tuple[list[str], list[str]]:
    """Top 3 longs and bottom 3 shorts; fewer than 6 eligible fails closed."""
    eligible = {symbol: value for symbol, value in scores.items() if value is not None}
    if len(eligible) < p.longs + p.shorts:
        raise StudyError(
            f"Only {len(eligible)} coins are eligible at a rebalance; "
            f"{p.longs + p.shorts} are required (fails closed)."
        )
    # Stable sorts: ties keep symbol order, ascending for longs and
    # descending for shorts.
    longs = sorted(sorted(eligible), key=lambda s: -eligible[s])[: p.longs]
    shorts = sorted(sorted(eligible, reverse=True), key=lambda s: eligible[s])
    return longs, shorts[: p.shorts]


def mondays(start_ms: int, end_ms: int) -> list[int]:
    day = datetime.fromtimestamp(start_ms / 1000, UTC)
    first = day + timedelta(days=(7 - day.weekday()) % 7)
    at = int(first.timestamp() * 1000)
    return list(range(at, end_ms, WEEK_MS))


# --------------------------------------------------------------------------
# The book.


@dataclass(frozen=True, slots=True)
class Bar:
    open_ms: int
    open: Decimal
    high: Decimal
    low: Decimal
    close: Decimal


@dataclass(slots=True)
class Position:
    qty: Decimal  # signed coin units: > 0 long, < 0 short
    entry: Decimal  # average entry fill
    funding: Decimal = D(0)  # funding left in the isolated margin (< 0 paid)
    opened_ms: int = 0


@dataclass
class Ledger:
    """Contributions, kept by symbol and by leg (long / short)."""

    pnl: dict[str, Decimal] = field(default_factory=dict)
    fees: dict[str, Decimal] = field(default_factory=dict)
    funding: dict[str, Decimal] = field(default_factory=dict)
    legs: dict[str, Decimal] = field(
        default_factory=lambda: {"long": D(0), "short": D(0)}
    )
    traded_notional: Decimal = D(0)

    def add(self, book: dict[str, Decimal], symbol: str, amount: Decimal) -> None:
        book[symbol] = book.get(symbol, D(0)) + amount

    def leg(self, qty: Decimal, amount: Decimal) -> None:
        self.legs["long" if qty > 0 else "short"] += amount


@dataclass
class Book:
    margins: MarginSchedule
    multiplier: Decimal
    cash: Decimal
    p: XsProtocol = PROTOCOL
    positions: dict[str, Position] = field(default_factory=dict)
    ledger: Ledger = field(default_factory=Ledger)
    liquidations: int = 0
    unchecked_bars: int = 0

    def costs(self, symbol: str) -> tuple[Decimal, Decimal]:
        return self.p.taker_fee * self.multiplier, slippage(symbol, self.p) * (
            self.multiplier
        )

    def equity(self, prices: Mapping[str, Decimal]) -> Decimal:
        return self.cash + sum(
            (pos.qty * (prices[s] - pos.entry) for s, pos in self.positions.items()),
            D(0),
        )

    def settle(self, symbol: str, at: int, rate: Decimal, mark_open: Decimal) -> None:
        pos = self.positions.get(symbol)
        if pos is None or pos.opened_ms >= at:
            return
        paid = pos.qty * mark_open * rate  # long pays positive funding
        self.cash -= paid
        pos.funding -= paid
        self.ledger.add(self.ledger.funding, symbol, -paid)
        self.ledger.add(self.ledger.pnl, symbol, -paid)
        self.ledger.leg(pos.qty, -paid)

    def trade(self, symbol: str, qty_delta: Decimal, price: Decimal, at: int) -> None:
        """Move ``symbol``'s position by ``qty_delta`` units at ``price``
        (before slippage); fee on the traded notional."""
        if qty_delta == 0:
            return
        fee_rate, slip = self.costs(symbol)
        side = 1 if qty_delta > 0 else -1
        fill = price * (1 + side * slip)
        fee = abs(qty_delta) * fill * fee_rate
        self.cash -= fee
        self.ledger.traded_notional += abs(qty_delta) * fill
        self.ledger.add(self.ledger.fees, symbol, -fee)
        self.ledger.add(self.ledger.pnl, symbol, -fee)
        pos = self.positions.get(symbol)
        held = pos.qty if pos else D(0)
        self.ledger.leg(held if held != 0 else qty_delta, -fee)
        if pos is None or pos.qty == 0 or (pos.qty > 0) == (qty_delta > 0):
            if pos is None:
                self.positions[symbol] = Position(qty_delta, fill, D(0), at)
            else:
                total = pos.qty + qty_delta
                pos.entry = (pos.qty * pos.entry + qty_delta * fill) / total
                pos.qty = total
            return
        closing = qty_delta if abs(qty_delta) <= abs(pos.qty) else -pos.qty
        realised = -closing * (fill - pos.entry)
        self.cash += realised
        self.ledger.add(self.ledger.pnl, symbol, realised)
        self.ledger.leg(pos.qty, realised)
        remaining = pos.qty + closing
        if remaining == 0:
            del self.positions[symbol]
        else:
            pos.funding *= remaining / pos.qty
            pos.qty = remaining
        rest = qty_delta - closing
        if rest != 0:
            self.positions[symbol] = Position(rest, fill, D(0), at)

    def check_liquidation(self, symbol: str, mark: Bar | None) -> None:
        pos = self.positions.get(symbol)
        if pos is None:
            return
        if mark is None:
            self.unchecked_bars += 1
            return
        worst = mark.low if pos.qty > 0 else mark.high
        margin = abs(pos.qty) * pos.entry / self.p.leverage
        balance = margin + pos.qty * (worst - pos.entry) + pos.funding
        at = datetime.fromtimestamp(mark.open_ms / 1000, UTC)
        maintenance = self.margins.maintenance(symbol, at, abs(pos.qty) * worst)
        if balance <= maintenance:
            self.liquidations += 1
            loss = margin + pos.funding
            self.cash -= loss
            # Funding was already booked; the rest of the loss is the margin.
            self.ledger.add(self.ledger.pnl, symbol, -margin)
            self.ledger.leg(pos.qty, -margin)
            del self.positions[symbol]

    def rebalance(
        self, targets: Mapping[str, Decimal], opens: Mapping[str, Decimal], at: int
    ) -> None:
        """``targets``: signed fraction of equity per symbol (+1/6 long, -1/6
        short); every other open position is closed. Equity is marked at the
        fill opens."""
        equity = self.equity(opens)
        wanted = dict(targets)
        for symbol in list(self.positions):
            wanted.setdefault(symbol, D(0))
        for symbol in sorted(wanted):
            if symbol not in opens:
                raise StudyError(f"{symbol}: no 1h open at the rebalance {iso(at)}")
            price = opens[symbol]
            held = self.positions[symbol].qty if symbol in self.positions else D(0)
            target_qty = wanted[symbol] * equity / price
            self.trade(symbol, target_qty - held, price, at)

    def close_all(self, closes: Mapping[str, Decimal], at: int) -> None:
        for symbol in sorted(self.positions):
            self.trade(symbol, -self.positions[symbol].qty, closes[symbol], at)


# --------------------------------------------------------------------------
# One set, replayed hour by hour.


@dataclass(frozen=True)
class Feed:
    """One symbol's inputs for a set (rows before the set end only)."""

    daily_closes: Mapping[int, Decimal]  # daily open time -> close
    klines: Iterator[Bar]  # 1h perpetual bars in time order
    marks: Iterator[Bar]  # 1h mark bars in time order
    funding: Mapping[int, Decimal]  # settlement time -> settled rate


@dataclass
class SetResult:
    daily_equity: list[tuple[int, Decimal]]  # (00:00 UTC, equity)
    rebalances: int
    liquidations: int
    unchecked_bars: int
    ledger: Ledger
    selections: list[dict[str, Any]]
    # owner-answer:fxs-build-details (a): information only, never a hurdle.
    max_drawdown_1h_mark: Decimal = D(0)


def _targets_xs(
    feeds: Mapping[str, Feed], at: int, candidate: Candidate, p: XsProtocol
) -> tuple[dict[str, Decimal], dict[str, Any]]:
    scores = {s: score(feeds[s].daily_closes, at, candidate) for s in sorted(feeds)}
    longs, shorts = select(scores, p)
    weight = p.leg_fraction / D(p.longs)
    targets = {s: weight for s in longs}
    targets.update({s: -p.leg_fraction / D(p.shorts) for s in shorts})
    return targets, {"at": iso(at), "longs": longs, "shorts": shorts}


def _targets_basket(
    feeds: Mapping[str, Feed], at: int, p: XsProtocol
) -> tuple[dict[str, Decimal], dict[str, Any]]:
    # Eligible: a daily candle on the last closed day before the rebalance.
    eligible = [s for s in sorted(feeds) if at - DAY_MS in feeds[s].daily_closes]
    if not eligible:
        raise StudyError(f"No coin is eligible for the basket at {iso(at)}.")
    weight = D(1) / D(len(eligible))
    return {s: weight for s in eligible}, {"at": iso(at), "longs": eligible}


class _Peek:
    def __init__(self, items: Iterator[Bar]):
        self.items = items
        self.next: Bar | None = next(items, None)

    def take(self, at: int) -> Bar | None:
        """The bar opening at ``at``, if any; earlier bars are skipped."""
        while self.next is not None and self.next.open_ms < at:
            self.next = next(self.items, None)
        if self.next is not None and self.next.open_ms == at:
            bar, self.next = self.next, next(self.items, None)
            return bar
        return None


def run_set(
    feeds: Mapping[str, Feed],
    margins: MarginSchedule,
    start_ms: int,
    end_ms: int,
    *,
    candidate: Candidate | None,
    multiplier: Decimal = D(1),
    p: XsProtocol = PROTOCOL,
) -> SetResult:
    """Replay one set; ``candidate=None`` is the equal-weight basket."""
    if start_ms % DAY_MS or end_ms % DAY_MS or end_ms <= start_ms:
        raise StudyError("Sets start and end at 00:00 UTC.")
    book = Book(margins, multiplier, p.capital_usdt, p)
    klines = {s: _Peek(f.klines) for s, f in feeds.items()}
    marks = {s: _Peek(f.marks) for s, f in feeds.items()}
    rebalances = set(mondays(start_ms, end_ms))
    last_close: dict[str, Decimal] = {}
    last_mark: dict[str, Decimal] = {}
    daily = [(start_ms, book.cash)]
    selections: list[dict[str, Any]] = []
    pending: dict[str, Decimal] | None = None  # targets waiting for a halted open
    peak, hourly_drawdown = book.cash, D(0)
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
        if at in rebalances:
            if candidate is None:
                targets, chosen = _targets_basket(feeds, at, p)
            else:
                targets, chosen = _targets_xs(feeds, at, candidate, p)
            selections.append(chosen)
            pending = targets
        if pending is not None:
            needed = set(pending) | set(book.positions)
            opens = {s: bar.open for s in needed if (bar := bars[s]) is not None}
            if set(opens) == needed:
                book.rebalance(pending, opens, at)
                pending = None
            # A halted open: the whole rebalance waits for the next hour in
            # which every coin involved trades (no partial book).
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
    book.close_all(last_close, end_ms)
    daily.append((end_ms, book.cash))
    peak = max(peak, book.cash)
    hourly_drawdown = max(hourly_drawdown, (peak - book.cash) / peak)
    return SetResult(
        daily_equity=daily,
        rebalances=len(selections),
        liquidations=book.liquidations,
        unchecked_bars=book.unchecked_bars,
        ledger=book.ledger,
        selections=selections,
        max_drawdown_1h_mark=hourly_drawdown,
    )


def strategy_digests() -> dict[str, str]:
    return {c.candidate_id: c.content_sha256 for c in CANDIDATES}


def candidate(candidate_id: str) -> Candidate:
    for item in CANDIDATES:
        if item.candidate_id == candidate_id:
            return item
    raise StudyError(f"Unknown F-XS candidate {candidate_id}.")


__all__ = [
    "BUILD_DETAILS",
    "CANDIDATES",
    "PROTOCOL",
    "Bar",
    "Book",
    "Candidate",
    "Feed",
    "SetResult",
    "XsProtocol",
    "candidate",
    "mondays",
    "run_set",
    "score",
    "select",
    "strategy_digests",
]
