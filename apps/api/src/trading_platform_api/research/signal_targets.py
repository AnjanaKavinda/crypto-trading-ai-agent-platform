"""``practice-signal-targets-v1``: the rules, the data and the measures (no stages).

Research only; there is no order path. Implements
``docs/research/practice-signal-targets-v1.md`` (the owner-approved
pre-registration and, below it, how the build reads its open points). The
stages, reports and command are in ``signal_targets_run``.

**The signals are exactly v1's.** Setups, levels, plan, cost rule, cancel
rules, fills and v1's own outcome all come from
``trading_platform_api.practice_signals.rules``: ``find``, ``make_plan``,
``levels_from``, ``volume_profile`` and ``track`` are called, not copied. This
module adds only what v1 does not have: reading the public archive, running
v1's evaluation over history (the same order of setups and sides as the live
engine, the same one-open-signal rule), and the exits of the three target
rules. ``walk`` is that exit walker; given v1's own target it must reproduce
``rules.track`` exactly, and every stage checks that on every signal.

**Data.** Binance's public, keyless archive of USD-M klines (1m, 15m, 1h, 4h),
which carry taker-buy volume. A candle the exchange did not publish is a gap,
and gaps follow v1's own rules: a setup whose history has one is not
evaluated at that close, an incomplete prior day, week or 48 hours gives no
level of that kind, and a missing minute is skipped by the tracker and counted.
A 1m row that fails v1's candle check is a failed row (clarification of
2026-12-22): it is treated as a missing minute, and every 15m, 1h or 4h candle
that contains it is treated as missing too; it is never repaired or guessed.
A file that is missing or fails its checksum after a second download, a row
that is out of place, a 15m, 1h or 4h row that fails the candle check itself,
or more than 0.01 % of a coin's 1m rows failing, is a data fault: the study is
UNAVAILABLE and nothing is computed from it.

**Memory.** One coin at a time. Its 15m, 1h and 4h candles are held; its 1m
candles are read a month at a time and at most three months are kept.
"""

from __future__ import annotations

import bisect
import csv
import hashlib
import io
import json
import random
import zipfile
from collections import OrderedDict
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from decimal import ROUND_CEILING, ROUND_FLOOR, Decimal, localcontext
from pathlib import Path
from typing import Any

from trading_platform_api.practice_signals import rules
from trading_platform_api.practice_signals.rules import (
    MINUTE,
    STEP,
    Bar,
    PracticeDataError,
    T,
)
from trading_platform_api.research import statistics_v2

STUDY_ID = "practice-signal-targets-v1"
LABEL = "RESEARCH - practice signals, not validated; no order path"
PROTOCOL_PATH = Path("docs/research/practice-signal-targets-v1.md")
PROTOCOL_SHA256 = "7bfc087d37c9fd63bc13b59cfa5aaaaa6def323dd4912a84d1298c07c7623a0f"  # pragma: allowlist secret
PREREG = (
    "https://github.com/AnjanaKavinda/crypto-trading-ai-agent-platform/"
    "issues/516#issuecomment-7888965122"
)
OWNER_ANSWER = (
    "https://github.com/AnjanaKavinda/crypto-trading-ai-agent-platform/"
    "issues/516#issuecomment-7889104565"
)

# ---- section 3: coins, intervals, windows ------------------------------------------
COINS = rules.COINS
XAU = "XAUUSDT"
INTERVALS = ("1m", *rules.TIMEFRAMES)  # 1d is not read: no stars, so no trend
ARCHIVE = "https://data.binance.vision/data/futures/um/monthly/klines"
WARM_UP = date(2021, 11, 1)
XAU_WARM_UP = date(2026, 1, 5)
DEVELOPMENT = (date(2022, 1, 1), date(2024, 12, 31))
SEALED = (date(2025, 1, 1), date(2026, 11, 30))
WINDOWS = {"development": DEVELOPMENT, "sealed": SEALED}
LAST_DAY = SEALED[1]

# ---- sections 1 and 6 to 9: every number marked with a dagger -----------------------
A_FLOOR_R = Decimal("0.5")
A_FALLBACK_R = Decimal(1)
B_OPTIONS = tuple(Decimal(k) for k in ("1.0", "1.5", "2.0", "2.5", "3.0"))
C_OPTIONS = (30, 40, 50, 60, 70)
C_CELL_MIN = 100
MIN_TRIGGERED = 300  # in development and in the sealed window
SETUP_MIN = 100  # triggered sealed signals for a per-setup statement
SEED = 20261220
BETTER_TRIALS = 65  # 5 % / 65
NOT_WORSE_TRIALS = 3  # 5 % / 3
NOT_WORSE_MARGIN = Decimal("-0.10")  # R
DRAWDOWN_TIMES = Decimal("1.25")
COST_RUNS = {"x1": Decimal(1), "x1_5": Decimal("1.5")}
REACH_MIN = 30
# Clarification of 2026-12-22 (owner-answer:signal-targets-impossible-row):
FAILED_ROW_CAP = Decimal("0.0001")  # 0.01 % of a coin's 1m rows; more: UNAVAILABLE
FAILED_ROWS_FILE = "failed-rows.json"  # written by the fetch stage, in the data folder
EPOCH = datetime(1970, 1, 1, tzinfo=UTC)
# Addendum 1 (owner-answer:signal-targets-addendum-1): information only.
ADDENDUM_1 = (
    "https://github.com/AnjanaKavinda/crypto-trading-ai-agent-platform/"
    "issues/516#issuecomment-7952293837"
)
ADDENDUM_1_SHA256 = "1e7d88fe3853afdf11104064dfd2c75f88bfaf8c0513c763052be1208836c242"  # pragma: allowlist secret
ADDENDUM_1_MARKS = ("<!-- addendum-1: begin -->\n", "\n<!-- addendum-1: end -->")
MAKER_FEE = Decimal("0.0002")  # 0.02 % a side, no slippage, every coin (an assumption)
THROUGH_TICKS = 1  # a limit fills only if price trades through it by this many ticks
BANDS = (  # v1's own cost measure (taker round trip / risk): above, up to
    ("10-20", Decimal("0.10"), Decimal("0.20")),
    ("20-30", Decimal("0.20"), Decimal("0.30")),
)
BAND_CELL_MIN = 30  # signals for a setup-and-timeframe cell of a band
REACH_BUCKETS = tuple(Decimal(x) for x in ("0", "0.5", "1", "1.5", "2", "3", "5"))
RULES = ("A", "B", "C")
SIDES = ("LONG", "SHORT")
Z = Decimal("1.96")


class TargetsError(RuntimeError):
    """The step cannot be done honestly: fail closed, nothing is written."""


class Unavailable(TargetsError):
    """The data fails its checks: the study is UNAVAILABLE."""


def utc(day: date) -> datetime:
    return datetime(day.year, day.month, day.day, tzinfo=UTC)


def first_day(coin: str) -> date:
    return XAU_WARM_UP if coin == XAU else WARM_UP


def months(coin: str) -> list[str]:
    """Every month from the coin's warm-up to 2026-11, as ``YYYY-MM``."""
    year, month = first_day(coin).year, first_day(coin).month
    found = []
    while (year, month) <= (LAST_DAY.year, LAST_DAY.month):
        found.append(f"{year:04d}-{month:02d}")
        year, month = (year + 1, 1) if month == 12 else (year, month + 1)
    return found


def file_name(coin: str, interval: str, month: str) -> str:
    return f"{coin}-{interval}-{month}.zip"


def check_protocol(repo: Path) -> None:
    """The approved text is the one this code was written for, and the
    addendum inside it is the approved addendum."""
    try:
        text = (repo / PROTOCOL_PATH).read_bytes().replace(b"\r\n", b"\n")
    except OSError as exc:
        raise TargetsError(f"the protocol file cannot be read: {exc}") from exc
    if hashlib.sha256(text).hexdigest() != PROTOCOL_SHA256:
        raise TargetsError("PROTOCOL_CHANGED: not the approved text")
    if addendum_sha256(text.decode("utf-8")) != ADDENDUM_1_SHA256:
        raise TargetsError("PROTOCOL_CHANGED: not the approved addendum 1")


def addendum_sha256(text: str) -> str:
    """The sha256 of addendum 1 as it stands in the protocol file."""
    begin, end = ADDENDUM_1_MARKS
    if text.count(begin) != 1 or text.count(end) != 1:
        raise TargetsError("PROTOCOL_CHANGED: addendum 1 is not in the protocol file")
    body = text.split(begin)[1].split(end)[0]
    return hashlib.sha256(body.encode("utf-8")).hexdigest()


# ---- the archive --------------------------------------------------------------------

Fetch = Callable[[str], bytes | None]


def download(data: Path, fetch: Fetch, coins: Sequence[str] = COINS) -> dict[str, str]:
    """Every month file the study reads, kept as published, each checked
    against its ``.CHECKSUM``. A file already in the manifest is not fetched
    again. A file that is missing or fails its checksum is downloaded once
    more; if that does not fix it the study is UNAVAILABLE. Returns name -> sha256."""
    data.mkdir(parents=True, exist_ok=True)
    manifest = read_manifest(data)
    for coin in coins:
        for interval in INTERVALS:
            for month in months(coin):
                name = file_name(coin, interval, month)
                if name in manifest and (data / name).is_file():
                    continue
                url = f"{ARCHIVE}/{coin}/{interval}/{name}"
                problem = ""
                for _ in range(2):  # a fault a second download does not fix stays
                    body, check = fetch(url), fetch(f"{url}.CHECKSUM")
                    if body is None or check is None:
                        problem = "not in the public archive"
                        continue
                    digest = hashlib.sha256(body).hexdigest()
                    expected = check.decode("utf-8", "replace").split()
                    if expected and expected[0].lower() == digest:
                        break
                    problem = "does not match its .CHECKSUM"
                else:
                    raise Unavailable(f"{name}: {problem}")
                (data / name).write_bytes(body)
                manifest[name] = digest
                write_manifest(data, manifest)
    return manifest


def read_manifest(data: Path) -> dict[str, str]:
    path = data / "manifest.json"
    if not path.is_file():
        return {}
    try:
        found = json.loads(path.read_text("utf-8"))
    except (OSError, ValueError) as exc:
        raise TargetsError(f"the manifest cannot be read: {exc}") from exc
    if not isinstance(found, dict):
        raise TargetsError("the manifest is not a JSON object")
    return {str(name): str(digest) for name, digest in found.items()}


def write_manifest(data: Path, manifest: Mapping[str, str]) -> None:
    text = json.dumps(dict(sorted(manifest.items())), indent=1) + "\n"
    (data / "manifest.json").write_text(text, encoding="utf-8", newline="\n")


def manifest_sha256(manifest: Mapping[str, str]) -> str:
    text = json.dumps(dict(sorted(manifest.items())), separators=(",", ":"))
    return hashlib.sha256(text.encode()).hexdigest()


def failed_check(bar: Bar) -> str:
    """Which part of v1's candle check (``rules.check_bars``) the row fails."""
    if not 0 < bar.low <= min(bar.open, bar.close):
        return "low is not positive or is above the open or the close"
    if not max(bar.open, bar.close) <= bar.high:
        return "high is below the open or the close"
    if bar.taker_buy > bar.volume:
        return "taker-buy volume is above the volume"
    return "a volume is negative"


def read_failed_rows(data: Path) -> dict[str, list[datetime]]:
    """The failed 1m rows the fetch stage found, by coin."""
    try:
        found = json.loads((data / FAILED_ROWS_FILE).read_text("utf-8"))
        return {
            coin: sorted(datetime.fromisoformat(at) for at in times)
            for coin, times in found.items()
        }
    except (OSError, ValueError, AttributeError, TypeError) as exc:
        raise Unavailable(
            f"{FAILED_ROWS_FILE} cannot be read: run the fetch stage again ({exc})"
        ) from None


def write_failed_rows(data: Path, failed: Mapping[str, Sequence[datetime]]) -> None:
    document = {
        coin: [at.isoformat() for at in times] for coin, times in failed.items()
    }
    text = json.dumps(dict(sorted(document.items())), indent=1) + "\n"
    (data / FAILED_ROWS_FILE).write_text(text, encoding="utf-8", newline="\n")


def read_ticks(data: Path) -> dict[str, Decimal]:
    """Today's price tick per coin, as stored by the fetch stage."""
    try:
        found = json.loads((data / "ticks.json").read_text("utf-8"))
        ticks = {coin: Decimal(str(found[coin])) for coin in COINS}
    except (OSError, ValueError, KeyError, ArithmeticError) as exc:
        raise TargetsError(f"the price ticks cannot be read: {exc}") from exc
    if any(not tick.is_finite() or tick <= 0 for tick in ticks.values()):
        raise TargetsError("a price tick is not positive")
    return ticks


class Archive:
    """The coin's candles from the stored month files, each file checked
    against the manifest before it is read.

    ``failed`` is the coin's failed 1m rows (their open times). Left out, they
    are the ones the fetch stage listed, and every 1m file read must show
    exactly those. The fetch stage itself passes an empty list and collects
    what it finds in ``failed_rows``."""

    def __init__(
        self,
        data: Path,
        coin: str,
        last: datetime | None = None,
        keep_months: int = 3,
        failed: Sequence[datetime] | None = None,
    ) -> None:
        self.data, self.coin, self.keep = data, coin, keep_months
        end = utc(LAST_DAY) + timedelta(days=1)
        self.last = (
            end if last is None else min(last, end)
        )  # no candle opening at or after this is read
        self.manifest = read_manifest(data)
        self.minutes: OrderedDict[str, list[Bar]] = OrderedDict()
        # (interval, month) -> the spans [from, to) the exchange did not publish
        self.gaps: dict[tuple[str, str], list[tuple[datetime, datetime]]] = {}
        self.collecting = failed is not None
        self.failed: list[datetime] = (
            sorted(failed)
            if failed is not None
            else read_failed_rows(data).get(coin, [])
        )
        self.failed_rows: list[dict[str, str]] = []  # found while reading 1m files
        self.rows_1m = 0  # 1m rows as published, failed ones included
        # interval -> the candles treated as missing because they hold a failed minute
        self.removed: dict[str, list[datetime]] = {}

    def _sane(self, bars: Sequence[Bar], cuts: Sequence[int], interval: str):
        """v1's own candle check on each unbroken run; a run that fails is
        gone through candle by candle. Returns the candles that pass and
        those that do not."""
        good: list[Bar] = []
        bad: list[Bar] = []
        for low, high in zip(cuts, [*cuts[1:], len(bars)], strict=True):
            run = bars[low:high]
            try:
                rules.check_bars(run, interval)
                good += run
            except PracticeDataError:
                for bar in run:
                    try:
                        rules.check_bars([bar], interval)
                        good.append(bar)
                    except PracticeDataError:
                        bad.append(bar)
        return good, bad

    def month(self, interval: str, month: str) -> list[Bar]:
        """One month file's candles, in order, with its gaps noted in
        ``self.gaps``. A coin's first month begins at its listing. A row that
        is out of place is a data fault. A 1m row that fails v1's candle
        check is left out (a missing minute), and so is every 15m, 1h or 4h
        candle that holds such a minute; such a candle failing the check
        itself is a data fault."""
        name = file_name(self.coin, interval, month)
        if datetime(int(month[:4]), int(month[5:]), 1, tzinfo=UTC) >= self.last:
            raise TargetsError(f"{name}: this stage may not read that month")
        path = self.data / name
        try:
            body = path.read_bytes()
        except OSError:
            raise Unavailable(f"{name}: the file is missing") from None
        if hashlib.sha256(body).hexdigest() != self.manifest.get(name):
            raise Unavailable(f"{name}: not the file that was downloaded")
        bars = parse_month(body, name)
        year, number = int(month[:4]), int(month[5:])
        start = datetime(year, number, 1, tzinfo=UTC)
        after = datetime(year + number // 12, number % 12 + 1, 1, tzinfo=UTC)
        listed = month == months(self.coin)[0]  # may begin at the first candle
        if listed:
            start = max(start, utc(first_day(self.coin)))
            bars = [bar for bar in bars if bar.open_time >= start]
        step = STEP[interval]
        if not bars:
            raise Unavailable(f"{name}: no candle inside")
        gaps: list[tuple[datetime, datetime]] = []
        expected = bars[0].open_time if listed else start
        cuts = [0]  # where each unbroken run of candles begins
        for index, bar in enumerate(bars):
            at = bar.open_time
            if at < expected or at >= after or (at - start) % step:
                raise Unavailable(f"{name}: a row is out of place at {at.isoformat()}")
            if at > expected:
                gaps.append((expected, at))
                cuts.append(index)
            expected = at + step
        if expected < after:
            gaps.append((expected, after))
        good, bad = self._sane(bars, cuts, interval)
        self.gaps[(interval, month)] = gaps
        if interval != "1m":
            if bad:
                raise Unavailable(f"{name}: a {interval} candle is not possible")
            held = {at - (at - EPOCH) % step for at in self.failed}
            gone = [bar.open_time for bar in good if bar.open_time in held]
            if gone:
                kept = self.removed.setdefault(interval, [])
                kept += [at for at in gone if at not in kept]
                kept.sort()
                good = [bar for bar in good if bar.open_time not in held]
            return good
        times = [bar.open_time for bar in bad]
        if self.collecting:
            self.rows_1m += len(bars)
            self.failed_rows += [
                {
                    "at": bar.open_time.isoformat(),
                    "file": name,
                    "check": failed_check(bar),
                    "open": _text(bar.open),
                    "high": _text(bar.high),
                    "low": _text(bar.low),
                    "close": _text(bar.close),
                    "volume": _text(bar.volume),
                    "taker_buy_volume": _text(bar.taker_buy),
                }
                for bar in bad
            ]
        elif times != [at for at in self.failed if start <= at < after]:
            raise Unavailable(
                f"{name}: its failed rows are not the ones the fetch stage listed:"
                " run the fetch stage again"
            )
        return good

    def series(self, interval: str) -> list[Bar]:
        """Every candle of a setup timeframe, warm-up included."""
        return [
            bar
            for m in months(self.coin)
            if datetime(int(m[:4]), int(m[5:]), 1, tzinfo=UTC) < self.last
            for bar in self.month(interval, m)
        ]

    def month_minutes(self, month: str) -> list[Bar]:
        if month in self.minutes:
            self.minutes.move_to_end(month)
        else:
            self.minutes[month] = self.month("1m", month)
            while len(self.minutes) > self.keep:
                self.minutes.popitem(last=False)
        return self.minutes[month]

    def minutes_from(self, start: datetime, end: datetime) -> Iterator[Bar]:
        """The published 1m candles opening in ``[start, end)``, never at or
        after the archive's limit. A minute that was not published is absent."""
        end = min(end, self.last)
        at = max(start, utc(first_day(self.coin)))
        while at < end:
            bars = self.month_minutes(f"{at.year:04d}-{at.month:02d}")
            for bar in bars[bisect.bisect_left(bars, at, key=_opened) :]:
                if bar.open_time >= end:
                    return
                yield bar
            at = datetime(at.year + at.month // 12, at.month % 12 + 1, 1, tzinfo=UTC)

    def day_minutes(self, start: datetime) -> list[Bar]:
        return list(self.minutes_from(start, start + timedelta(days=1)))


def _opened(bar: Bar) -> datetime:
    return bar.open_time


def parse_month(body: bytes, name: str) -> list[Bar]:
    """The candles of one archive zip; v1's own candle parser reads each row."""
    from trading_platform_api.practice_signals.engine import SourceError, _bar

    try:
        with zipfile.ZipFile(io.BytesIO(body)) as archive:
            members = [m for m in archive.namelist() if m.endswith(".csv")]
            if len(members) != 1:
                raise Unavailable(f"{name}: expected one CSV file inside")
            text = archive.read(members[0]).decode("utf-8")
    except (zipfile.BadZipFile, UnicodeDecodeError):
        raise Unavailable(f"{name}: not a readable zip file") from None
    bars: list[Bar] = []
    for row in csv.reader(io.StringIO(text)):
        if not row or not row[0].strip().isdigit():
            continue  # the header line of newer files
        try:
            bars.append(_bar(row))
        except SourceError:
            raise Unavailable(f"{name}: a row is not a candle") from None
    return bars


# ---- section 2: the v1 signal list --------------------------------------------------


@dataclass(frozen=True, slots=True)
class Signal:
    """One v1 signal (or, with ``kind`` "no_target", a setup v1 skipped for
    want of a 1.5R-5R level). Prices are real prices."""

    kind: str  # "v1" or "no_target"
    coin: str
    timeframe: str
    setup: str
    side: str
    closed_at: datetime
    level_name: str
    atr: Decimal
    entry: Decimal
    stop: Decimal
    target: Decimal | None
    target_name: str
    in_the_way: tuple[tuple[str, Decimal], ...]
    cancel_price: Decimal
    round_trip: Decimal
    window: str  # "development", "sealed" or "" (in neither)
    state: str  # TRIGGERED, CANCELLED or OPEN (the data ended first)
    reason: str
    entry_at: datetime | None
    fill: Decimal | None

    @property
    def sign(self) -> int:
        return 1 if self.side == "LONG" else -1

    @property
    def risk(self) -> Decimal:
        return self.sign * (self.entry - self.stop)

    @property
    def key(self) -> tuple[str, str, str, str, str]:
        at = self.closed_at.isoformat()
        return (at, self.coin, self.timeframe, self.setup, self.side)

    def track_plan(self, target: Decimal | None = None) -> rules.Track:
        """What v1's tracker needs; tracking starts a minute after the close."""
        aim = self.target if target is None else target
        if aim is None:  # no_target: a price no minute can open beyond
            aim = self.entry + self.sign * 10**6 * self.risk
        return rules.Track(
            self.side,
            self.timeframe,
            self.closed_at,
            self.closed_at + MINUTE,
            self.entry,
            self.stop,
            aim,
            self.cancel_price,
            self.round_trip,
        )

    def latest_exit(self) -> datetime:
        candles = int(T["entry_candles"]) + int(T["hold_candles"])
        return self.closed_at + candles * STEP[self.timeframe] + MINUTE

    def to_json(self) -> dict[str, Any]:
        number = _text
        return {
            "kind": self.kind,
            "coin": self.coin,
            "timeframe": self.timeframe,
            "setup": self.setup,
            "side": self.side,
            "closed_at": self.closed_at.isoformat(),
            "level_name": self.level_name,
            "atr": number(self.atr),
            "entry": number(self.entry),
            "stop": number(self.stop),
            "target": None if self.target is None else number(self.target),
            "target_name": self.target_name,
            "in_the_way": [[name, number(price)] for name, price in self.in_the_way],
            "cancel_price": number(self.cancel_price),
            "round_trip": number(self.round_trip),
            "window": self.window,
            "state": self.state,
            "reason": self.reason,
            "entry_at": self.entry_at and self.entry_at.isoformat(),
            "fill": None if self.fill is None else number(self.fill),
        }

    @classmethod
    def from_json(cls, item: Mapping[str, Any]) -> Signal:
        def price(name: str) -> Decimal | None:
            return None if item[name] is None else Decimal(item[name])

        entry, stop = price("entry"), price("stop")
        cancel, cost, atr = price("cancel_price"), price("round_trip"), price("atr")
        assert entry is not None and stop is not None and cancel is not None
        assert cost is not None and atr is not None
        return cls(
            item["kind"],
            item["coin"],
            item["timeframe"],
            item["setup"],
            item["side"],
            datetime.fromisoformat(item["closed_at"]),
            item["level_name"],
            atr,
            entry,
            stop,
            price("target"),
            item["target_name"],
            tuple((name, Decimal(value)) for name, value in item["in_the_way"]),
            cancel,
            cost,
            item["window"],
            item["state"],
            item["reason"],
            item["entry_at"] and datetime.fromisoformat(item["entry_at"]),
            price("fill"),
        )


def _text(value: Decimal) -> str:
    return format(value.normalize() + 0, "f")


def window_of(signal_closed: datetime, latest_exit: datetime, coin: str) -> str:
    """Section 3: by the setup candle's close; the latest possible exit must
    lie inside the window too. XAUUSDT has no development window."""
    for name, (first, last) in WINDOWS.items():
        if name == "development" and coin == XAU:
            continue
        if utc(first) <= signal_closed and latest_exit <= utc(last) + timedelta(days=1):
            if signal_closed < utc(last) + timedelta(days=1):
                return name
    return ""


class Levels:
    """v1's levels for a candle's open time, as the live engine builds them:
    a period that is not complete leaves its levels out."""

    def __init__(self, archive: Archive, quarter: Sequence[Bar]) -> None:
        self.archive, self.quarter = archive, quarter
        self.days: dict[datetime, rules.Profile | None] = {}
        self.weeks: dict[datetime, rules.Profile | None] = {}
        self.seen: dict[datetime, dict[str, Decimal]] = {}

    def _quarters(self, start: datetime, end: datetime) -> Sequence[Bar]:
        low = bisect.bisect_left(self.quarter, start, key=_opened)
        return self.quarter[low : bisect.bisect_left(self.quarter, end, key=_opened)]

    def _profile(self, bars: Sequence[Bar], start: datetime, count: int, tf: str):
        try:
            if len(bars) != count or bars[0].open_time != start:
                raise PracticeDataError("the prior period is not complete")
            rules.check_bars(bars, tf)
            return rules.volume_profile(bars)
        except PracticeDataError:
            return None

    def at(self, opened: datetime) -> dict[str, Decimal]:
        if opened in self.seen:
            return self.seen[opened]
        day, week = rules.prior_day(opened), rules.prior_week(opened)
        if day not in self.days:  # kept for the whole coin: five prices a day
            minutes = self.archive.day_minutes(day)
            self.days[day] = self._profile(minutes, day, 1440, "1m")
        if week not in self.weeks:
            bars = self._quarters(week, week + timedelta(days=7))
            self.weeks[week] = self._profile(bars, week, 672, "15m")
        window: Sequence[Bar] | None = self._quarters(
            opened - timedelta(hours=48), opened
        )
        try:
            rules.check_bars(window or [], "15m")
            rules.levels_from(None, None, window)
        except PracticeDataError:
            window = None
        if len(self.seen) >= 64:
            self.seen.clear()
        found = rules.levels_from(self.days[day], self.weeks[week], window)
        self.seen[opened] = found
        return found


def _signal(
    kind: str,
    coin: str,
    timeframe: str,
    closed_at: datetime,
    found: rules.Found,
    plan: rules.Plan,
) -> Signal:
    return Signal(
        kind,
        coin,
        timeframe,
        found.setup,
        plan.side,
        closed_at,
        rules.real_name(found.level_name, plan.side),
        found.atr,
        plan.entry,
        plan.stop,
        plan.target if kind != "no_target" else None,
        rules.real_name(plan.target_name, plan.side) if kind != "no_target" else "",
        tuple((rules.real_name(n, plan.side), p) for n, p in plan.in_the_way),
        plan.cancel_price,
        plan.round_trip,
        "",
        "OPEN",
        "",
        None,
        None,
    )


def _plan_without_target(
    coin: str, side: str, found: rules.Found, tick: Decimal
) -> rules.Plan | None:
    """v1's own entry, stop and cancel price for a setup it skipped for want
    of a target level: ``make_plan`` is asked again with one stand-in level
    about 3R away, and only the parts that do not depend on it are used."""
    reach = 3 * (found.high - found.low + T["stop_buffer_atr"] * found.atr)
    plan = rules.make_plan(
        coin, side, found, {"prior_week_high": found.high + reach}, tick
    )
    return None if isinstance(plan, str) else plan


@contextmanager
def wider_cost_cap() -> Iterator[None]:
    """v1's own plan maker, asked with the cost cap at the top of the widest
    band and nothing else changed. v1's cap is put back whatever happens."""
    kept = T["cost_share_max"]
    T["cost_share_max"] = BANDS[-1][2]
    try:
        yield
    finally:
        T["cost_share_max"] = kept


def band_of(cost_share: Decimal) -> str | None:
    """Above 10 % and up to 20 %, or above 20 % and up to 30 %, of risk."""
    return next(
        (name for name, above, up_to in BANDS if above < cost_share <= up_to), None
    )


def tracked(signal: Signal, events: Sequence[rules.Event]) -> Signal:
    """The signal with v1's entry state: no exit price and no R is kept."""
    first = events[0] if events else None
    final = bool(events) and events[-1].state in ("CANCELLED", "CLOSED")
    ends = signal.latest_exit()
    if final:  # skipped minutes can move the time exit past its usual latest
        ends = max(ends, events[-1].at + MINUTE)
    window = window_of(signal.closed_at, ends, signal.coin)
    if first is None or (first.state == "TRIGGERED" and not final):
        state, reason, at, fill = "OPEN", "", None, None
    elif first.state == "CANCELLED":
        state, reason, at, fill = "CANCELLED", first.reason, None, None
    else:
        state, reason, at, fill = "TRIGGERED", first.reason, first.at, first.price
    values = signal.to_json() | {
        "window": window if state != "OPEN" else "",
        "state": state,
        "reason": reason,
        "entry_at": at and at.isoformat(),
        "fill": None if fill is None else _text(fill),
    }
    return Signal.from_json(values)


def still_open(
    signal: Signal, events: Sequence[rules.Event], now: datetime, archive: Archive
) -> bool:
    """v1's one-open-signal rule at an evaluation at ``now``: the earlier
    signal is open unless the closed 1m candles before ``now`` already prove
    it ended. Decided by v1's tracker on exactly those candles, so an end that
    only a missing minute would have shown is not yet known."""
    if not events or events[-1].state not in ("CANCELLED", "CLOSED"):
        return True
    known = rules.track(
        signal.track_plan(), archive.minutes_from(signal.closed_at + MINUTE, now)
    )
    return not known or known[-1].state not in ("CANCELLED", "CLOSED")


def coin_signals(
    archive: Archive,
    tick: Decimal,
    progress: Callable[[str], None] = lambda _: None,
    bands: bool = False,
) -> tuple[list[Signal], dict[str, int]]:
    """v1's evaluation of every candle close of one coin, in time order, as
    the live engine does it: setups S1, S2, S3, each long then short, on the
    last 200 closed candles, with the levels of the setup candle's open.

    Gaps as v1: a close whose candle was not published (CANDLE_MISSING), or
    whose 200-candle history has a missing candle (GAP_IN_HISTORY), is not
    evaluated. The same holds for a candle treated as missing because it holds
    a failed 1m row; those closes are counted apart (FAILED_ROW_CANDLE,
    FAILED_ROW_IN_HISTORY).

    With ``bands`` (addendum 1) the study's list is not built at all. Only
    the setups v1 skips for cost are looked at: v1's plan maker is asked again
    with the cap at 30 % of risk and nothing else changed, and a plan whose
    costs are above 10 % of risk becomes a signal of its band ("band 10-20",
    "band 20-30"), with v1's one-open-signal rule among that band's own
    signals. Band signals never meet the study's list."""
    coin = archive.coin
    quarter = archive.series("15m")
    levels = Levels(archive, quarter)
    counts: dict[str, int] = {}
    signals: list[Signal] = []
    start = utc(first_day(coin)) if coin == XAU else utc(DEVELOPMENT[0])
    history = int(T["history_candles"])
    for timeframe in rules.TIMEFRAMES:
        bars = quarter if timeframe == "15m" else archive.series(timeframe)
        flipped = [bar.mirrored() for bar in bars]
        step = STEP[timeframe]
        last: dict[Any, tuple[Signal, list[rules.Event]]] = {}
        gone = archive.removed.get(timeframe, [])  # held a failed 1m row

        def set_aside(first: datetime, until: datetime) -> int:
            """Candles opening in [first, until) that hold a failed 1m row."""
            return bisect.bisect_left(gone, until) - bisect.bisect_left(gone, first)

        for index, bar in enumerate(bars):
            closed_at = bar.open_time + step
            if closed_at < start:
                continue
            if index:  # closes the exchange published no candle for
                since = max(bars[index - 1].open_time + step, start - step)
                absent = (bar.open_time - since) // step
                failed = set_aside(since, bar.open_time)
                for reason, n in (
                    ("CANDLE_MISSING", absent - failed),
                    ("FAILED_ROW_CANDLE", failed),
                ):
                    if n > 0:
                        counts[reason] = counts.get(reason, 0) + n
            # The engine asks for the candles of the last 200 steps, by time.
            oldest = bar.open_time - (history - 1) * step
            low = bisect.bisect_left(bars, oldest, 0, index + 1, key=_opened)
            if (bar.open_time - bars[low].open_time) // step != index - low:
                reason = (
                    "FAILED_ROW_IN_HISTORY"
                    if set_aside(oldest, bar.open_time)
                    else "GAP_IN_HISTORY"
                )
                counts[reason] = counts.get(reason, 0) + 1
                continue
            view, mirror = bars[low : index + 1], flipped[low : index + 1]
            try:
                for setup in rules.SETUPS:
                    at = rules.setup_start(setup, len(view))
                    if at < 0:
                        raise PracticeDataError("too little history")
                    opened = view[at].open_time
                    known = levels.at(opened)
                    for side in SIDES:
                        long = side == "LONG"
                        seen = known if long else rules.mirror_levels(known)
                        found = rules.find(setup, view if long else mirror, seen)
                        if found is None:
                            continue
                        plan = rules.make_plan(coin, side, found, seen, tick)
                        kind = "v1"
                        if bands:
                            if plan != "COST_OVER_LIMIT":
                                continue  # the study's own list, or no target
                            with wider_cost_cap():
                                plan = rules.make_plan(coin, side, found, seen, tick)
                            if isinstance(plan, str):
                                name = f"BAND_{plan}"
                                counts[name] = counts.get(name, 0) + 1
                                continue
                            band = band_of(plan.cost_share)
                            if band is None:  # cannot be: v1 skipped it for cost
                                raise TargetsError("a skipped plan is under v1's cap")
                            made = _signal(
                                f"band {band}", coin, timeframe, closed_at, found, plan
                            )
                            slot = (band, side)
                            earlier = last.get(slot)
                            if earlier is not None and still_open(
                                *earlier, closed_at, archive
                            ):
                                name = f"BAND_{band}_ALREADY_OPEN"
                                counts[name] = counts.get(name, 0) + 1
                                continue
                            events = rules.track(
                                made.track_plan(),
                                archive.minutes_from(closed_at + MINUTE, archive.last),
                            )
                            last[slot] = (made, events)
                            signals.append(tracked(made, events))
                            continue
                        if plan == "NO_TARGET_LEVEL":
                            counts[plan] = counts.get(plan, 0) + 1
                            kind = "no_target"
                            spare = _plan_without_target(coin, side, found, tick)
                            if spare is None:
                                continue
                            plan = spare
                        elif isinstance(plan, str):
                            counts[plan] = counts.get(plan, 0) + 1
                            continue
                        made = _signal(kind, coin, timeframe, closed_at, found, plan)
                        earlier = last.get(side)
                        if (
                            kind == "v1"
                            and earlier is not None
                            and still_open(*earlier, closed_at, archive)
                        ):
                            counts["ALREADY_OPEN"] = counts.get("ALREADY_OPEN", 0) + 1
                            continue
                        events = rules.track(  # stops reading at the final event
                            made.track_plan(),
                            archive.minutes_from(closed_at + MINUTE, archive.last),
                        )
                        if kind == "v1":
                            last[side] = (made, events)
                        signals.append(tracked(made, events))
            except PracticeDataError:
                counts["NOT_EVALUATED"] = counts.get("NOT_EVALUATED", 0) + 1
        progress(f"{coin} {timeframe}: {len(signals)} signals so far")
    signals.sort(key=lambda s: s.key)
    return signals, counts


# ---- sections 1 and 4: the target rules and their exits -----------------------------


def toward_entry(signal: Signal, price: Decimal, tick: Decimal) -> Decimal:
    """Rounded to the tick, never beyond the price (v1's rule for a target)."""
    long_view = signal.sign * price
    return signal.sign * (long_view / tick).to_integral_value(ROUND_FLOOR) * tick


def first_target(signal: Signal, tick: Decimal) -> Decimal:
    """Rule A: the first in-the-way level at least 0.5R from entry, or 1R."""
    risk = signal.risk
    for _, level in sorted(signal.in_the_way, key=lambda item: signal.sign * item[1]):
        price = toward_entry(signal, level, tick)
        if signal.sign * (price - signal.entry) >= A_FLOOR_R * risk:
            return price
    return toward_entry(signal, signal.entry + signal.sign * A_FALLBACK_R * risk, tick)


def b_target(signal: Signal, k: Decimal, tick: Decimal) -> Decimal:
    """Rule B: the v1 target, but no farther than ``k`` x the signal's ATR."""
    capped = toward_entry(signal, signal.entry + signal.sign * k * signal.atr, tick)
    if signal.target is None:
        return capped
    return min(capped, signal.target, key=lambda price: signal.sign * price)


def c_target(signal: Signal, d: Decimal, tick: Decimal) -> Decimal:
    """Rule C: entry + ``d`` x R."""
    return toward_entry(signal, signal.entry + signal.sign * d * signal.risk, tick)


@dataclass(frozen=True, slots=True)
class Walk:
    """How a triggered signal ended under one target rule."""

    parts: tuple[tuple[Decimal, Decimal], ...]  # (share of the position, price)
    reason: str  # how the last part ended: TARGET, STOP or TIME_EXIT
    exit_at: datetime
    half_closed: bool
    best: Decimal | None  # farthest favourable price a target could have met
    missing: int = 0  # minutes not published between the entry and this exit

    def r_after_costs(self, signal: Signal, times: Decimal = Decimal(1)) -> Decimal:
        """v1's section 8, on the notional of every fill: the entry in full
        and each exit on its own share."""
        assert signal.fill is not None
        gross = sum(
            (
                share * signal.sign * (price - signal.fill)
                for share, price in self.parts
            ),
            Decimal(0),
        )
        notional = abs(signal.fill) + sum(
            (share * abs(price) for share, price in self.parts), Decimal(0)
        )
        return (gross - times * signal.round_trip / 2 * notional) / signal.risk

    def cost_share(self, signal: Signal, maker: bool = False) -> Decimal:
        """Costs as a share of risk. Taker model: v1's round trip on every
        fill. Maker model (addendum 1): the entry and every target fill pay
        the maker fee with no slippage; a stop or a time exit pays the taker
        side (half of v1's round trip)."""
        assert signal.fill is not None
        taker = signal.round_trip / 2
        total = (MAKER_FEE if maker else taker) * abs(signal.fill)
        for number, (share, price) in enumerate(self.parts):
            at_target = number < len(self.parts) - 1 or self.reason == "TARGET"
            rate = MAKER_FEE if maker and at_target else taker
            total += rate * share * abs(price)
        return total / signal.risk

    def r_maker(self, signal: Signal) -> Decimal:
        """R after costs under the maker model; ``signal`` is the maker fill."""
        assert signal.fill is not None
        gross = sum(
            (
                share * signal.sign * (price - signal.fill)
                for share, price in self.parts
            ),
            Decimal(0),
        )
        return gross / signal.risk - self.cost_share(signal, maker=True)

    def minutes_in_trade(self, signal: Signal) -> int:
        assert signal.entry_at is not None
        return (self.exit_at - signal.entry_at) // MINUTE


def walk(
    signal: Signal,
    minutes: Iterable[Bar],
    target: Decimal | None,
    first: Decimal | None = None,
    through: Decimal = Decimal(0),
) -> Walk:
    """The exits after v1's entry, on 1m candles from the entry minute, with
    v1's worse-case fills: in the entry minute only the stop can be hit; then,
    each minute, the time exit at the open, the stop (at the stop, or the open
    if beyond it) before any target, and a target at the target, never better.

    ``first`` is rule A's first target: half is closed there and the stop
    moves to the entry price. In that same minute the second half can only be
    stopped at the entry (when the low is at or below it), never reach the
    target. ``target`` None is "no target in place" (the favourable move).
    A minute that was not published is skipped and counted, as in v1.

    ``through`` (addendum 1, the maker model): a target, and rule A's first
    target, is a resting limit that fills only when price trades beyond it by
    at least this much; the fill is still at the target price."""
    if signal.state != "TRIGGERED" or signal.fill is None or signal.entry_at is None:
        raise TargetsError("only a triggered signal has exits")
    sign = signal.sign
    entry, stop = sign * signal.entry, sign * signal.stop
    aim = None if target is None else sign * target
    half_at = None if first is None else sign * first
    leave_at = signal.entry_at + int(T["hold_candles"]) * STEP[signal.timeframe]
    parts: list[tuple[Decimal, Decimal]] = []
    left, half = Decimal(1), False
    best: Decimal | None = None
    missing, expected = 0, signal.entry_at

    def done(reason: str, at: datetime, price: Decimal) -> Walk:
        parts.append((left, sign * price))
        far = None if best is None else sign * best
        return Walk(tuple(parts), reason, at, half, far, missing)

    for raw in minutes:
        at = raw.open_time
        if at < signal.entry_at:
            continue
        missing += (at - expected) // MINUTE  # a skipped minute, as v1 counts it
        expected = at + MINUTE
        bar = raw if sign == 1 else raw.mirrored()
        if at == signal.entry_at:
            if bar.low <= stop:
                return done("STOP", at, stop)
            continue
        if at >= leave_at:
            return done("TIME_EXIT", at, bar.open)
        if bar.low <= stop:
            return done("STOP", at, min(stop, bar.open))
        best = bar.high if best is None else max(best, bar.high)
        if half_at is not None and not half and bar.high >= half_at + through:
            parts.append((Decimal("0.5"), sign * half_at))
            left, half, stop = Decimal("0.5"), True, entry
            if bar.low <= entry:
                return done("STOP", at, entry)
            continue
        if aim is not None and bar.high >= aim + through:
            return done("TARGET", at, aim)
    raise TargetsError(
        f"{signal.coin} {signal.closed_at.isoformat()}: the 1m candles end before the exit"
    )


NOT_FILLED = ("RAN_WITHOUT_US", "CANCELLED", "EXPIRED")


def maker_entry(
    signal: Signal, minutes: Iterable[Bar], tick: Decimal
) -> tuple[str, datetime | None]:
    """Addendum 1, section 1: the limit-order entry of a signal v1 triggered.

    From the minute after v1's trigger minute a limit rests at the entry
    price. It is FILLED, at the entry price, in the first 1m candle that
    trades through it by at least one tick, inside v1's 4-candle window. Until
    then v1's cancel rules still apply: the stop touched or a timeframe candle
    closed through the level is CANCELLED; price at the v1 target is
    RAN_WITHOUT_US; the window ending first is EXPIRED. Inside one minute the
    open is the only print whose place is known: a minute that opens at or
    beyond the target has run without us; otherwise a minute that trades
    through the limit is a fill."""
    if signal.state != "TRIGGERED" or signal.entry_at is None or signal.target is None:
        raise TargetsError("only a triggered signal with a target has a limit entry")
    sign, step = signal.sign, STEP[signal.timeframe]
    entry, stop = sign * signal.entry, sign * signal.stop
    target, cancel = sign * signal.target, sign * signal.cancel_price
    expires = signal.closed_at + int(T["entry_candles"]) * step
    limit = entry - THROUGH_TICKS * tick
    last: Bar | None = None

    def candle_of(moment: datetime) -> int:
        return (moment - signal.closed_at) // step

    for raw in minutes:
        at = raw.open_time
        if at < signal.entry_at:
            continue
        bar = raw if sign == 1 else raw.mirrored()
        if (
            last is not None
            and candle_of(last.open_time) != candle_of(at)
            and last.close < cancel
        ):
            return "CANCELLED", None
        if at == signal.entry_at:  # v1's trigger minute: the limit is not there yet
            if bar.low <= stop:
                return "CANCELLED", None
            if bar.high >= target:
                return "RAN_WITHOUT_US", None
        else:
            if at >= expires:
                return "EXPIRED", None
            if bar.open >= target:
                return "RAN_WITHOUT_US", None
            if bar.low <= limit:
                return "FILLED", at
            if bar.high >= target:
                return "RAN_WITHOUT_US", None
        last = bar
    if last is not None and last.close < cancel:
        ends = last.open_time + MINUTE
        if (ends - signal.closed_at) % step == timedelta(0):
            return "CANCELLED", None
    return "EXPIRED", None


def v1_outcome(signal: Signal, minutes: Sequence[Bar]) -> rules.Event:
    """v1's own outcome from v1's tracker, and proof that ``walk`` agrees
    with it: the same exit, price and R after costs, or the run stops."""
    events = rules.track(signal.track_plan(), minutes)
    if not events or events[-1].state != "CLOSED" or events[0].state != "TRIGGERED":
        raise TargetsError(f"{signal.key}: v1's tracker did not close the signal")
    final = events[-1]
    mine = walk(signal, minutes, signal.target)
    if (
        events[0].at != signal.entry_at
        or events[0].price != signal.fill
        or (mine.reason, mine.exit_at) != (final.reason, final.at)
        or mine.parts != ((Decimal(1), final.price),)
        or mine.r_after_costs(signal) != final.net_r
        or mine.missing + skipped_before_entry(signal, minutes) != final.missing_minutes
    ):
        raise TargetsError(f"{signal.key}: the exit walker disagrees with v1's tracker")
    return final


def skipped_before_entry(signal: Signal, minutes: Sequence[Bar]) -> int:
    """Minutes not published between the start of tracking and the entry."""
    assert signal.entry_at is not None
    start = signal.closed_at + MINUTE
    seen = sum(start <= bar.open_time < signal.entry_at for bar in minutes)
    return (signal.entry_at - start) // MINUTE - seen


def beyond_target(signal: Signal, aim: Decimal | None) -> bool:
    """Reading 8: the fill was already at or beyond the rule's (first) target."""
    assert signal.fill is not None
    return aim is not None and signal.sign * (signal.fill - aim) >= 0


def favourable_move(signal: Signal, free: Walk) -> Decimal:
    """Section 1: the farthest favourable price before the stop or the time
    exit, with no target in place, from the fill, in R; never below zero."""
    assert signal.fill is not None
    if free.best is None:
        return Decimal(0)
    return max(Decimal(0), signal.sign * (free.best - signal.fill) / signal.risk)


def percentile(values: Sequence[Decimal], percent: int) -> Decimal:
    """Nearest rank: the value at position ceil(n x percent / 100)."""
    if not values:
        raise TargetsError("a percentile needs values")
    ordered = sorted(values)
    rank = (Decimal(len(ordered) * percent) / 100).to_integral_value(ROUND_CEILING)
    return ordered[max(int(rank), 1) - 1]


def distances(
    moves: Mapping[tuple[str, str], Sequence[Decimal]], percent: int
) -> dict[str, dict[str, Any]]:
    """Rule C's ``d`` for every setup and timeframe: the percentile of its own
    development moves; a cell under 100 signals uses its setup's, and a setup
    under 100 uses all signals'."""
    every = [value for values in moves.values() for value in values]
    table: dict[str, dict[str, Any]] = {}
    for setup in rules.SETUPS:
        of_setup = [v for (s, _), values in moves.items() if s == setup for v in values]
        for timeframe in rules.TIMEFRAMES:
            own = list(moves.get((setup, timeframe), ()))
            if len(own) >= C_CELL_MIN:
                source, used = "own", own
            elif len(of_setup) >= C_CELL_MIN:
                source, used = "setup", of_setup
            else:
                source, used = "all", every
            table[f"{setup} {timeframe}"] = {
                "signals": len(own),
                "from": source,
                "d": _text(percentile(used, percent)) if used else None,
            }
    return table


# ---- section 5: measures --------------------------------------------------------------


def mean(values: Sequence[Decimal]) -> Decimal:
    return sum(values, Decimal(0)) / len(values)


def plain_range(values: Sequence[Decimal]) -> tuple[Decimal, Decimal] | None:
    """The plain 95 % range of an average: mean +- 1.96 standard errors."""
    if len(values) < 2:
        return None
    with localcontext() as context:
        context.prec = 34
        centre = mean(values)
        spread = sum(((v - centre) ** 2 for v in values), Decimal(0)) / (
            len(values) - 1
        )
        half = Z * (spread / len(values)).sqrt()
        return centre - half, centre + half


def run_down(values: Sequence[Decimal]) -> Decimal:
    """The deepest fall of the running sum from an earlier high (zero or more)."""
    total = peak = deepest = Decimal(0)
    for value in values:
        total += value
        peak = max(peak, total)
        deepest = max(deepest, peak - total)
    return deepest


def losing_run(values: Sequence[Decimal]) -> int:
    longest = current = 0
    for value in values:
        current = current + 1 if value <= 0 else 0
        longest = max(longest, current)
    return longest


def week_of(moment: datetime) -> tuple[int, int]:
    year, week, _ = moment.isocalendar()
    return year, week


def week_lower_bound(
    by_week: Mapping[tuple[int, int], Sequence[Decimal]], quantile: Decimal
) -> Decimal:
    """Section 7: the one-sided lower bound of the average, bootstrapped over
    ISO weeks (a week's signals stay together), seed 20261220. The percentile
    bound and resample count of ``statistics_v2``."""
    weeks = [
        (sum(values, Decimal(0)), len(values)) for _, values in sorted(by_week.items())
    ]
    if not weeks or not any(count for _, count in weeks):
        raise TargetsError("the bootstrap needs signals")
    resamples = statistics_v2.resample_count(quantile)
    generator = random.Random(SEED)
    size = len(weeks)
    means = []
    for _ in range(resamples):
        total, count = Decimal(0), 0
        while count == 0:
            total, count = Decimal(0), 0
            for _ in range(size):
                value, number = weeks[generator.randrange(size)]
                total += value
                count += number
        means.append(total / count)
    means.sort()
    return means[int(quantile * resamples)]


def verdict(
    *,
    lower_better: Decimal,
    lower_not_worse: Decimal,
    mean_d_dearer: Decimal,
    run_down_rule: Decimal,
    run_down_v1: Decimal,
) -> dict[str, Any]:
    """Section 7's table, in its order."""
    better = {
        "lower bound of average D above zero at 5% / 65": lower_better > 0,
        "average D above zero at 1.5x costs": mean_d_dearer > 0,
        "deepest run-down at most 1.25x v1's": run_down_rule
        <= DRAWDOWN_TIMES * run_down_v1,
    }
    not_worse = {
        "lower bound of average D above -0.10R at 5% / 3": lower_not_worse
        > NOT_WORSE_MARGIN,
        "average D at 1.5x costs above -0.10R": mean_d_dearer > NOT_WORSE_MARGIN,
    }
    if all(better.values()):
        status = "BETTER"
    elif all(not_worse.values()):
        status = "NOT_WORSE"
    else:
        status = "NOT_SHOWN"
    return {"verdict": status, "better": better, "not_worse": not_worse}


def wilson(hits: int, n: int) -> tuple[Decimal, Decimal]:
    """The 95 % range of a share, in percent (v1's track-record formula)."""
    from trading_platform_api.practice_signals.track_record import win_range

    return win_range(hits, n)
