"""Order-flow paper record: the three price patterns and their order-flow flags.

OF1 failed break, OF2 deep pullback with a second test, OF3 break that holds; the
text is ``order-flow-paper-v1``, third issue, section 3. Every price pattern is a
signal (the twin); the flag says whether the order-flow condition held.

Each rule is written once, for its low side. The other side is the same code on
mirrored prices (``Frame``), so the two cannot drift apart.

One ``Rules`` object follows one coin. It is given each finished minute once and
decides only then, from that minute and earlier ones. A dagger (†) in the text is
the statistics lead's own number; none has evidence.
"""

from __future__ import annotations

from collections import deque
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from decimal import ROUND_CEILING, Decimal

from trading_platform_api.research.flow_paper_events import DAY, FOUR_HOURS, MINUTE
from trading_platform_api.research.intraday_futures import Ema

D = Decimal
REFERENCE = 1_440
NEEDED = 1_296
HEAVY_SHARE = D("0.90")
A_MINUTES = 60
EXTENSION = D("0.25")
SWING = 42
LEAST_STEP = Decimal("0.00000001")  # no price step is smaller
FRESH = 900  # 4h candles, 150 days: the lead-in, and a fresh start
SMALLEST_RISE = D("0.04")
ZONE_FAR, ZONE_NEAR = D("0.886"), D("0.705")
FIRST_WINDOW, SECOND_WINDOW = 60, 15
WAIT_FROM, WAIT_TO = 15, 240
REST = 240 * MINUTE
KEPT = REFERENCE + A_MINUTES + 5

YES, NO, UNKNOWN = "yes", "no", "not known"
TRADED, QUIET, LOST = "traded", "quiet", "lost"
BUY, SELL = "buy", "sell"
OF1, OF2, OF3 = "OF1", "OF2", "OF3"

FEW_MINUTES = "FEWER_THAN_1296_KNOWN_MINUTES"
ZERO_LIMIT = "LIMIT_IS_ZERO"


def day_of(at: int) -> int:
    return at - at % DAY


def day_name(at: int) -> str:
    return datetime.fromtimestamp(at / 1000, UTC).strftime("%Y-%m-%d")


def minute_name(at: int) -> str:
    return datetime.fromtimestamp(at / 1000, UTC).strftime("%Y%m%dT%H%MZ")


def first_of_month(at: int) -> bool:
    return datetime.fromtimestamp(at / 1000, UTC).day == 1


def text(value: Decimal | None) -> str | None:
    if value is None:
        return None
    return "0" if value == 0 else format(value.normalize(), "f")


@dataclass(slots=True)
class Minute:
    """``close`` of a quiet minute is the last price before it, for the average
    range only. ``bids`` and ``asks`` are the bands in the last book state before
    the minute's end."""

    start: int
    state: str
    high: Decimal | None = None
    low: Decimal | None = None
    close: Decimal | None = None
    buying: Decimal | None = None
    selling: Decimal | None = None
    bids: Decimal | None = None
    asks: Decimal | None = None
    book: str = ""  # why a band is not known
    filled: bool = False  # from the exchange's candle, live only

    @property
    def end(self) -> int:
        return self.start + MINUTE


@dataclass(frozen=True, slots=True)
class Frame:
    """``sign`` +1: prices as they are. −1: mirrored, so that a high is a low."""

    sign: int

    def price(self, value: Decimal) -> Decimal:
        return value if self.sign > 0 else -value

    def low(self, minute: Minute) -> Decimal:
        value = minute.low if self.sign > 0 else minute.high
        assert value is not None
        return self.price(value)

    def high(self, minute: Minute) -> Decimal:
        value = minute.high if self.sign > 0 else minute.low
        assert value is not None
        return self.price(value)

    def close(self, minute: Minute) -> Decimal:
        assert minute.close is not None
        return self.price(minute.close)

    def pressing(self, minute: Minute) -> Decimal | None:
        """The aggressive volume toward the low side."""
        return minute.selling if self.sign > 0 else minute.buying

    @property
    def side(self) -> str:
        """The side of a trade that bets on a rise in this frame."""
        return BUY if self.sign > 0 else SELL


FRAMES = Frame(1), Frame(-1)


@dataclass(slots=True)
class Part:
    name: str
    state: str
    value: Decimal | None
    limit: Decimal | None
    known: int
    needed: int = NEEDED
    reason: str = ""


@dataclass(slots=True)
class Volume:
    """Total volume and its place among the minutes before: description only."""

    minute: int
    total: Decimal | None
    share_at_or_below: Decimal | None


@dataclass(slots=True)
class Signal:
    strategy: str
    side: str
    d: int
    event: str  # what it is about: the day of the break, or the first test
    flag: str
    parts: list[Part]
    first_stop: Decimal
    beyond: Decimal | None  # OF1: a trade strictly beyond this level cancels
    pattern: dict[str, str | None]
    volume: list[Volume]
    trend_4h: str
    btc_28d: str
    provisional: bool


@dataclass(slots=True)
class Lost:
    """A price pattern that ended only because data were missing."""

    strategy: str
    side: str
    event: str
    d: int
    reason: str


@dataclass(slots=True)
class Reference:
    """What a minute's volume is compared with, fixed before the pattern."""

    pressing: list[Decimal]
    totals: list[Decimal]
    oldest: int


@dataclass(slots=True)
class Break:
    sign: int
    m: int
    level: Decimal  # real price
    a: Decimal | None
    limit: Decimal | None
    known: int
    totals: list[Decimal]
    minutes: list[Minute]
    of1: bool
    of3: bool
    oldest: int


@dataclass(slots=True)
class Test:
    """OF2's first test, minute a, in its frame."""

    sign: int
    a: int
    low: Decimal
    top: Decimal
    bottom: Decimal
    zone_low: Decimal
    zone_high: Decimal
    part: Part
    volume: Volume
    oldest: int
    b: int | None = None
    b_low: Decimal | None = None
    b_high: Decimal | None = None
    b_part: Part | None = None
    b_volume: Volume | None = None


@dataclass(slots=True)
class Candle:
    start: int
    high: Decimal
    low: Decimal
    close: Decimal
    public: bool  # the exchange's own, not built from our trades


@dataclass(slots=True)
class DayRange:
    start: int
    high: Decimal | None = None
    low: Decimal | None = None
    minutes: int = 0  # known ones


# ---- the order-flow conditions ------------------------------------------------


def heavy_limit(known: Sequence[Decimal]) -> Decimal | None:
    """The 90th percentile: the smallest rank at or above 0.90 x known."""
    if len(known) < NEEDED:
        return None
    rank = int((HEAVY_SHARE * len(known)).to_integral_value(ROUND_CEILING))
    return sorted(known)[rank - 1]


def heavy(name: str, value: Decimal | None, limit: Decimal | None, known: int) -> Part:
    if limit is None or value is None:
        return Part(name, UNKNOWN, value, limit, known, reason=FEW_MINUTES)
    if limit <= 0:
        return Part(name, NO, value, limit, known, reason=ZERO_LIMIT)
    return Part(name, YES if value >= limit else NO, value, limit, known)


def middle(values: Sequence[Decimal]) -> Decimal:
    ordered, half = sorted(values), len(values) // 2
    if len(ordered) % 2:
        return ordered[half]
    return (ordered[half - 1] + ordered[half]) / 2


def thin(value: Decimal | None, before: Sequence[Decimal], why: str) -> Part:
    limit = middle(before) if len(before) >= NEEDED else None
    if value is None:
        return Part("thin", UNKNOWN, None, limit, len(before), reason=why)
    if limit is None:
        return Part("thin", UNKNOWN, value, None, len(before), reason=FEW_MINUTES)
    return Part("thin", YES if value < limit else NO, value, limit, len(before))


def flag_of(parts: Sequence[Part]) -> str:
    states = {part.state for part in parts}
    if UNKNOWN in states:
        return UNKNOWN
    return YES if states == {YES} else NO


# ---- the 4h candles -------------------------------------------------------------


@dataclass
class Candles:
    """EMA20 against EMA50 as in T1, and the last 42 candles. A candle that our
    trades lost holds everything after it back until the exchange's own is given. If
    it never comes, the averages start afresh once 900 candles in an unbroken row
    stand after the last missing one; a missing one that comes later is not used."""

    last: deque[Candle] = field(default_factory=lambda: deque(maxlen=SWING))
    fast: Ema = field(default_factory=lambda: Ema(20))
    slow: Ema = field(default_factory=lambda: Ema(50))
    next: int | None = None  # the start of the first one not taken yet
    waiting: dict[int, Candle] = field(default_factory=dict)
    first: int | None = None  # the start of the first one in the averages

    def offer(self, candle: Candle) -> None:
        if self.next is None:
            self.next = candle.start
        if candle.start < self.next or candle.start in self.waiting:
            return
        self.waiting[candle.start] = candle
        if self.next not in self.waiting:
            self._start_afresh()
        if self.first is None:
            self.first = self.next
        while (ready := self.waiting.pop(self.next, None)) is not None:
            self.last.append(ready)
            self.fast.update(ready.close)
            self.slow.update(ready.close)
            self.next += FOUR_HOURS

    def _start_afresh(self) -> None:
        start = max(self.waiting)
        while start - FOUR_HOURS in self.waiting:
            start -= FOUR_HOURS
        if max(self.waiting) - start < (FRESH - 1) * FOUR_HOURS:
            return
        self.waiting = {at: one for at, one in self.waiting.items() if at >= start}
        self.last.clear()
        self.fast, self.slow = Ema(20), Ema(50)
        self.next = self.first = start

    def complete_at(self, at: int) -> bool:
        """Every candle completed at or before ``at`` is here."""
        return self.next == at - at % FOUR_HOURS

    def missing(self, at: int) -> list[int]:
        if self.next is None:
            return []
        return [
            start
            for start in range(self.next, at - at % FOUR_HOURS, FOUR_HOURS)
            if start not in self.waiting
        ]

    def trend(self, at: int) -> int | None:
        """+1 up, −1 down, 0 equal; ``None`` if not known."""
        fast, slow = self.fast.value, self.slow.value
        if not self.complete_at(at) or fast is None or slow is None:
            return None
        return (fast > slow) - (fast < slow)

    def rise(self, frame: Frame, at: int) -> tuple[Decimal, Decimal] | None:
        """The swing's top H and the lowest low before it, in the frame."""
        if not self.complete_at(at) or len(self.last) < SWING:
            return None
        tops = [frame.price(c.high if frame.sign > 0 else c.low) for c in self.last]
        lows = [frame.price(c.low if frame.sign > 0 else c.high) for c in self.last]
        peak = tops.index(max(tops))
        if peak == 0:
            return None
        top, bottom = tops[peak], min(lows[:peak])
        return (top, bottom) if top - bottom >= SMALLEST_RISE * abs(bottom) else None


# ---- one coin -------------------------------------------------------------------


class Rules:
    """``start`` and ``end``: signals only with D from start up to, not including,
    end, and no pattern minute before start. ``closed``: the first minute of days
    that may not hold a pattern besides the first of each month."""

    def __init__(
        self,
        coin: str,
        start: int,
        end: int,
        closed: Sequence[int],
        with_of3: bool = True,
    ) -> None:
        self.with_of3 = with_of3
        self.coin, self.start, self.end = coin, start, end
        self.closed = frozenset(closed)
        self.minutes: deque[Minute] = deque(maxlen=KEPT)
        self.today: DayRange | None = None
        self.yesterday: DayRange | None = None
        self.breached = {1: False, -1: False}  # by sign, today
        self.hidden = False  # a lost minute earlier today
        self.breaks: list[Break] = []
        self.tests: dict[int, Test] = {}
        self.rest_until = {1: 0, -1: 0}
        self.candles = Candles()
        self.candle: Candle | None = None  # the one being built
        self.candle_minutes = 0
        self.spare: dict[int, Candle] = {}  # public ones of a 4h not yet over here
        self.btc: dict[str, Decimal] = {}
        self.last_filled = -1
        self.trend_at_start: int | None = None
        self.rise_at_start: dict[int, tuple[Decimal, Decimal] | None] = {}

    # ---- what is open to a pattern ------------------------------------------

    def is_closed(self, at: int) -> bool:
        return first_of_month(at) or day_of(at) in self.closed

    def _allowed(self, minute: int) -> bool:
        return minute >= self.start and not self.is_closed(minute)

    def _may_signal(self, d: int) -> bool:
        return self.start <= d < self.end and not self.is_closed(d)

    # ---- input --------------------------------------------------------------

    def btc_close(self, day: str, close: Decimal) -> None:
        self.btc[day] = close
        for old in sorted(self.btc)[:-40]:
            del self.btc[old]

    def last_close(self) -> Decimal | None:
        return self.minutes[-1].close if self.minutes else None

    def minute(self, new: Minute, tick: Decimal | None) -> list[Signal | Lost]:
        """One finished minute. Decides with it and everything before it. ``tick`` is
        ``None`` while the exchange's order rules are not known: then nothing starts
        and nothing that had started goes on."""
        self._roll_day(new)
        # A first test uses the candles completed by its start, a turn and the
        # descriptions those completed by its end.
        self.trend_at_start = self.candles.trend(new.start)
        self.rise_at_start = {
            frame.sign: self.candles.rise(frame, new.start)
            for frame in FRAMES
            if frame.sign == self.trend_at_start
        }
        self._candle(new)
        self.minutes.append(new)
        if new.filled:
            self.last_filled = new.start
        if tick is None or not self._allowed(new.start):
            self.breaks.clear()
            self.tests.clear()
            # any lower price is at least one price step lower
            self._first_breach(new, tick or LEAST_STEP, allowed=False)
            found: list[Signal | Lost] = []
        else:
            found = self._breaks(new, tick) + self._second_tests(new, tick)
        return sorted(found, key=lambda one: one.strategy)

    def _roll_day(self, new: Minute) -> None:
        day = day_of(new.start)
        if self.today is None or self.today.start != day:
            follows = self.today is not None and self.today.start == day - DAY
            self.yesterday = self.today if follows else None
            self.today = DayRange(day)
            self.breached = {1: False, -1: False}
            # a day that we join late has minutes that nobody saw
            self.hidden = new.start != day
        if new.state == LOST:
            return
        self.today.minutes += 1
        if new.high is not None and new.low is not None:
            high, low = self.today.high, self.today.low
            self.today.high = new.high if high is None else max(high, new.high)
            self.today.low = new.low if low is None else min(low, new.low)

    def _candle(self, new: Minute) -> None:
        start = new.start - new.start % FOUR_HOURS
        if self.candle is None or self.candle.start != start:
            self.candle, self.candle_minutes = None, 0
        if new.state != LOST:
            self.candle_minutes += 1
            if new.high is not None and new.low is not None and new.close is not None:
                old = self.candle
                self.candle = Candle(
                    start,
                    new.high if old is None else max(old.high, new.high),
                    new.low if old is None else min(old.low, new.low),
                    new.close,
                    public=False,
                )
        if new.end % FOUR_HOURS:
            return
        spare = self.spare.pop(start, None)
        if self.candle is not None and self.candle_minutes == FOUR_HOURS // MINUTE:
            self.candles.offer(self.candle)
        elif spare is not None:
            self.candles.offer(spare)

    # ---- shared figures -----------------------------------------------------

    def _before(self, m: int) -> list[Minute]:
        """The 1,440 clock minutes before minute ``m``."""
        return [one for one in self.minutes if m - REFERENCE * MINUTE <= one.start < m]

    def _reference(self, frame: Frame, m: int) -> Reference:
        known = [one for one in self._before(m) if one.state != LOST]
        pressing = [v for one in known if (v := frame.pressing(one)) is not None]
        return Reference(
            pressing, [_total(one) for one in known], m - REFERENCE * MINUTE
        )

    def _average_range(self, m: int) -> Decimal | None:
        """A: 60 true ranges before m, the first against the close before it."""
        first = m - (A_MINUTES + 1) * MINUTE
        used = [one for one in self.minutes if first <= one.start < m]
        if len(used) != A_MINUTES + 1 or any(one.close is None for one in used):
            return None
        total = D(0)
        for before, one in zip(used, used[1:], strict=False):
            close = before.close
            assert close is not None
            if one.high is None or one.low is None:
                continue  # quiet: a flat bar at the last price
            total += max(
                one.high - one.low, abs(one.high - close), abs(one.low - close)
            )
        average = total / A_MINUTES
        return average if average > 0 else None

    def _direction(self, side: str, d: int) -> str:
        trend = self.candles.trend(d)
        if trend is None:
            return UNKNOWN
        if trend == 0:
            return "none"
        return "with" if (trend > 0) == (side == BUY) else "against"

    def _btc_direction(self, d: int) -> str:
        last = datetime.fromtimestamp(day_of(d) / 1000, UTC) - timedelta(days=1)
        now = self.btc.get(last.strftime("%Y-%m-%d"))
        then = self.btc.get((last - timedelta(days=28)).strftime("%Y-%m-%d"))
        if now is None or then is None:
            return UNKNOWN
        return "up" if now > then else "down" if now < then else "flat"

    def _provisional(self, oldest: int) -> bool:
        return self.last_filled >= oldest

    # ---- OF1 and OF3 --------------------------------------------------------

    def _first_breach(self, new: Minute, tick: Decimal, allowed: bool) -> None:
        """The first minute of the day beyond yesterday's extreme, used up once."""
        before = self.yesterday
        for frame in FRAMES:
            if before is None or before.minutes < DAY // MINUTE:
                break
            if new.state != TRADED or self.breached[frame.sign] or self.hidden:
                continue
            level = before.low if frame.sign > 0 else before.high
            if level is None or frame.low(new) > frame.price(level) - tick:
                continue
            self.breached[frame.sign] = True
            if allowed and frame.close(new) < frame.price(level):
                self.breaks.append(self._break(frame, new, level))
        if new.state == LOST:
            self.hidden = True

    def _break(self, frame: Frame, new: Minute, level: Decimal) -> Break:
        reference = self._reference(frame, new.start)
        return Break(
            frame.sign,
            new.start,
            level,
            self._average_range(new.start),
            heavy_limit(reference.pressing),
            len(reference.pressing),
            reference.totals,
            [new],
            of1=True,
            of3=self.with_of3,
            oldest=min(day_of(new.start) - DAY, reference.oldest),
        )

    def _breaks(self, new: Minute, tick: Decimal) -> list[Signal | Lost]:
        found: list[Signal | Lost] = []
        for one in list(self.breaks):
            found += self._continue(one, new, tick)
            if not (one.of1 or one.of3) or len(one.minutes) == 3:
                self.breaks.remove(one)
        self._first_breach(new, tick, allowed=True)
        return found

    def _continue(self, one: Break, new: Minute, tick: Decimal) -> list[Signal | Lost]:
        frame = Frame(one.sign)
        against = Frame(-one.sign)
        day = day_name(one.m)
        names = {
            OF1: (frame.side, f"{OF1}-{self.coin}-{frame.side}-{day}"),
            OF3: (against.side, f"{OF3}-{self.coin}-{against.side}-{day}"),
        }
        if new.state != TRADED:
            lost = new.state == LOST
            open_ones = [n for n, on in ((OF1, one.of1), (OF3, one.of3)) if on]
            one.of1 = one.of3 = False
            return [
                Lost(n, *names[n], new.end, "MINUTE_LOST") for n in open_ones if lost
            ]
        level, close = frame.price(one.level), frame.close(new)
        first = one.minutes[0]
        one.minutes.append(new)
        if len(one.minutes) == 2:
            held = one.a is not None and (
                frame.low(new) >= frame.low(first) - EXTENSION * one.a
            )
            one.of1 = held and close <= level
            one.of3 = one.of3 and close < level
            if one.a is None and close <= level:
                return [Lost(OF1, *names[OF1], new.end, "AVERAGE_RANGE_NOT_KNOWN")]
            return []
        second = one.minutes[1]
        one.of1 = one.of1 and close > level and close > frame.high(second)
        one.of3 = one.of3 and close < level and close < frame.close(first)
        if not (one.of1 or one.of3) or not self._may_signal(new.end):
            return []
        if one.of1:
            name, stop = OF1, min(frame.low(m) for m in one.minutes) - tick
            parts = [heavy("heavy", frame.pressing(second), one.limit, one.known)]
        else:
            name, stop = OF3, max(frame.high(m) for m in one.minutes) + tick
            parts = [
                heavy("heavy", frame.pressing(first), one.limit, one.known),
                self._thin(frame, new),
            ]
        side, event = names[name]
        return [
            Signal(
                name,
                side,
                new.end,
                event,
                flag_of(parts),
                parts,
                frame.price(stop),
                one.level if name == OF1 else None,
                self._break_figures(one),
                [_volume(m, one.totals) for m in one.minutes],
                self._direction(side, new.end),
                self._btc_direction(new.end),
                self._provisional(one.oldest),
            )
        ]

    def _thin(self, frame: Frame, new: Minute) -> Part:
        """The side that the break runs into, at D and at the 1,440 ends before."""

        def band(one: Minute) -> Decimal | None:
            return one.bids if frame.sign > 0 else one.asks

        before = [v for one in self._before(new.start) if (v := band(one)) is not None]
        return thin(band(new), before, new.book or "BOOK_NOT_KNOWN")

    def _break_figures(self, one: Break) -> dict[str, str | None]:
        figures: dict[str, str | None] = {
            "level": text(one.level),
            "minute_m": minute_name(one.m),
        }
        for name, minute in zip(("m", "m1", "m2"), one.minutes, strict=False):
            figures[f"high_{name}"] = text(minute.high)
            figures[f"low_{name}"] = text(minute.low)
            figures[f"close_{name}"] = text(minute.close)
        if one.a is not None:
            figures["average_range"] = text(one.a)
        return figures

    # ---- OF2 ------------------------------------------------------------------

    def _second_tests(self, new: Minute, tick: Decimal) -> list[Signal | Lost]:
        found: list[Signal | Lost] = []
        for frame in FRAMES:
            test = self.tests.get(frame.sign)
            if test is not None:
                signal = self._follow(frame, test, new, tick)
                if signal is not None:
                    found.append(signal)
            if (
                frame.sign not in self.tests
                and new.state == TRADED
                and new.start >= self.rest_until[frame.sign]
            ):
                self._first_test(frame, new)
        return found

    def _follow(
        self, frame: Frame, test: Test, new: Minute, tick: Decimal
    ) -> Signal | Lost | None:
        if new.state == LOST:
            del self.tests[frame.sign]
            event = f"{OF2}-{self.coin}-{frame.side}-{minute_name(test.a)}"
            return Lost(OF2, frame.side, event, new.end, "MINUTE_LOST")
        offset = (new.start - test.a) // MINUTE
        signal = None
        if new.state == TRADED:
            if frame.high(new) > test.top or frame.low(new) < test.low:
                del self.tests[frame.sign]
                return None
            if test.b == new.start - MINUTE and test.b_high is not None:
                if frame.close(new) > test.b_high and self._turns(frame, new.end):
                    del self.tests[frame.sign]
                    signal = self._pullback(frame, test, new, tick)
                    self.rest_until[frame.sign] = new.end + REST
                    return signal if self._may_signal(new.end) else None
            if WAIT_FROM <= offset <= WAIT_TO and self._is_second(frame, test, new):
                reference = self._reference(frame, new.start)
                test.b, test.b_low = new.start, frame.low(new)
                test.b_high = frame.high(new)
                test.b_part = heavy(
                    "heavy_b",
                    frame.pressing(new),
                    heavy_limit(reference.pressing),
                    len(reference.pressing),
                )
                test.b_volume = _volume(new, reference.totals)
        if offset > WAIT_TO:
            del self.tests[frame.sign]
        return signal

    def _turns(self, frame: Frame, d: int) -> bool:
        return self.candles.trend(d) == frame.sign

    def _is_second(self, frame: Frame, test: Test, new: Minute) -> bool:
        low = frame.low(new)
        return (
            test.low < low
            and test.zone_low <= low <= test.zone_high
            and all(low <= other for other in self._lows(frame, new, SECOND_WINDOW))
        )

    def _lows(self, frame: Frame, new: Minute, count: int) -> list[Decimal]:
        first = new.start - (count - 1) * MINUTE
        return [
            frame.low(one)
            for one in self.minutes
            if first <= one.start < new.start and one.state == TRADED
        ]

    def _first_test(self, frame: Frame, new: Minute) -> None:
        first = new.start - (FIRST_WINDOW - 1) * MINUTE
        window = [one for one in self.minutes if one.start >= first]
        if len(window) != FIRST_WINDOW or any(one.state == LOST for one in window):
            return
        low = frame.low(new)
        if any(low >= other for other in self._lows(frame, new, FIRST_WINDOW)):
            return
        swing = self.rise_at_start.get(frame.sign)
        if swing is None:
            return
        top, bottom = swing
        far, near = top - ZONE_FAR * (top - bottom), top - ZONE_NEAR * (top - bottom)
        if not far <= low <= near or frame.high(new) > top:
            return
        reference = self._reference(frame, new.start)
        self.tests[frame.sign] = Test(
            frame.sign,
            new.start,
            low,
            top,
            bottom,
            far,
            near,
            heavy(
                "heavy_a",
                frame.pressing(new),
                heavy_limit(reference.pressing),
                len(reference.pressing),
            ),
            _volume(new, reference.totals),
            reference.oldest,
        )

    def _pullback(self, frame: Frame, test: Test, new: Minute, tick: Decimal) -> Signal:
        assert test.b is not None and test.b_part is not None
        assert test.b_volume is not None and test.b_low is not None
        parts = [test.part, test.b_part]
        real = frame.price
        ends = sorted((real(test.zone_low), real(test.zone_high)))
        public = sum(1 for candle in self.candles.last if candle.public)
        return Signal(
            OF2,
            frame.side,
            new.end,
            f"{OF2}-{self.coin}-{frame.side}-{minute_name(test.a)}",
            flag_of(parts),
            parts,
            real(test.low - tick),
            None,
            {
                "swing_top": text(real(test.top)),
                "swing_start": text(real(test.bottom)),
                "zone_low": text(ends[0]),
                "zone_high": text(ends[1]),
                "minute_a": minute_name(test.a),
                "price_a": text(real(test.low)),
                "minute_b": minute_name(test.b),
                "price_b": text(real(test.b_low)),
                "close": text(new.close),
                "public_candles_among_the_last_42": str(public),
            },
            [test.volume, test.b_volume],
            self._direction(frame.side, new.end),
            self._btc_direction(new.end),
            self._provisional(test.oldest),
        )


def _total(minute: Minute) -> Decimal:
    return (minute.buying or D(0)) + (minute.selling or D(0))


def _volume(minute: Minute, before: Sequence[Decimal]) -> Volume:
    total = _total(minute)
    share = D(sum(1 for v in before if v <= total)) / len(before) if before else None
    return Volume(minute.start, total, share)
