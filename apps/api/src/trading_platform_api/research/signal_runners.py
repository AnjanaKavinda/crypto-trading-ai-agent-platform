"""``practice-signal-runners-v1``: can runners be told apart when the signal appears?

Research only; there is no order path. Implements
``docs/research/practice-signal-runners-v1.md`` (the owner-approved
pre-registration and, below it, how the build reads its open points).

**Signals and outcomes are the targets study's.** The v1 signal list is the
one ``practice-signal-targets-v1`` stored; each entered trade's exit and R
after costs come from that study's code (``signal_targets``,
``signal_targets_run.row_for``), called and not copied, and must equal the v1
result that study stored, or the run stops.

**This module adds** the eight fixed features (each known at the setup
candle's close), the exploration tables (step 1), the recipe that builds one
score from at most two features (step 2), the freeze, the gate on 2025-2026
that can only stop the study (step 3), and the rules of the one forward test
(step 4) as functions. Every number is a pinned constant: a change stops the
run. Nothing here chooses, tunes or redefines a feature after step 1.

**Earlier candles are indicator history only.** The trend and Bitcoin
features use up to the last 500 closed candles, as v1 does, so 4h candles from
2021-10-01 and 1D candles from 2020-08-01 are fetched for them. No signal,
trade or outcome exists before 2022: the signal list and the outcomes are the
targets study's files, and the fetch stage proves they are unchanged.

**Stages** (``signal-runners --stage ...``): ``fetch`` (funding rates and
the trend history),
``explore`` (2022-2024 only; no 2025+ candle is read), ``freeze``, ``gate``
(once, with the posted freeze sha256).
"""

from __future__ import annotations

import bisect
import csv
import hashlib
import io
import json
import random
import zipfile
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal, localcontext
from pathlib import Path
from typing import Any

from trading_platform_api.practice_signals import rules
from trading_platform_api.practice_signals.rules import STEP, Bar, T
from trading_platform_api.research import signal_targets as st
from trading_platform_api.research import signal_targets_run as stages
from trading_platform_api.research.indicators import ema
from trading_platform_api.research.signal_targets import (
    Signal,
    TargetsError,
    Unavailable,
)

STUDY_ID = "practice-signal-runners-v1"
LABEL = "RESEARCH - practice signals, not validated; no order path"
PROTOCOL_PATH = Path("docs/research/practice-signal-runners-v1.md")
PROTOCOL_SHA256 = "914a042611b15568a9fc12faf910ce90ecdfa1c0ca6ad4369163b7d0ec192caf"  # pragma: allowlist secret
PREREG = (
    "https://github.com/AnjanaKavinda/crypto-trading-ai-agent-platform/"
    "issues/516#issuecomment-7978287320"
)
OWNER_ANSWER = (
    "https://github.com/AnjanaKavinda/crypto-trading-ai-agent-platform/"
    "issues/516#issuecomment-7978500989"
)
PREFIX = "signal-runners"
MARKER = f"{PREFIX}-gate.started"
FUNDING_ARCHIVE = "https://data.binance.vision/data/futures/um/monthly/fundingRate"
FUNDING_FOLDER = "funding"
FUNDING_MANIFEST = "funding-manifest.json"
FUNDING_FROM = "2021-12"  # a settlement before the first development close
# Indicator history for features 1 and 2 (claude-note:pr820-readings, #516,
# issuecomment-8000418006): 500 candles before 2022-01-01 reach back to
# 2021-10-09 (4h) and 2020-08-19 (1D). A coin listed later uses all it has.
HISTORY_ARCHIVE = st.ARCHIVE
HISTORY_FOLDER = "trend-history"
HISTORY_MANIFEST = "trend-history-manifest.json"
HISTORY_FROM = {"4h": "2021-10", "1d": "2020-08"}
NOT_LISTED = "not listed yet"  # a month before the coin's first published file
# The code whose sha256 the freeze records: the forward test must be produced
# by these files unchanged, however far the repository has moved by then.
FROZEN_FILES = (
    "apps/api/src/trading_platform_api/practice_signals/rules.py",
    "apps/api/src/trading_platform_api/research/indicators.py",
    "apps/api/src/trading_platform_api/research/signal_targets.py",
    "apps/api/src/trading_platform_api/research/signal_targets_run.py",
    "apps/api/src/trading_platform_api/research/signal_runners.py",
)

# Every number of the approved text (its section in the comment), pinned.
CONSTANTS: dict[str, str] = {
    "btc_ema": "50",  # 2, feature 2
    "volatility_candles": "200",  # 2, feature 3
    "volatility_top_share": "1/3",  # 2, feature 3
    "session_hours": "0,8,13,21",  # 2, feature 7 (UTC)
    "group_bins": "0|1-2|3+",  # 2, feature 8
    "development_years": "2022,2023,2024",  # 3
    "qualify_difference_r": "0.05",  # 4.1
    "qualify_years": "2",  # 4.1: of the three
    "qualify_bin_trades": "300",  # 4.1
    "score_features_max": "2",  # 4.3
    "selected_share_min": "0.10",  # 4.3
    "gate_selected_min": "300",  # 5
    "forward_selected_min": "400",  # 6
    "forward_months_max": "24",  # 6
    "seed": "20261223",  # 6
    "resamples": "140000",  # 6
    "level_trials": "70",  # 6: 5% / 70
    "random_selections": "1000",  # 6, T3
    "random_percentile": "95",  # 6, T3
    "cost_stress": "1.5",  # 5, 6
}
CONSTANTS_SHA256 = "22cc6f6069aa2a48825cfb33e6fe9e5ae03b0703a4eb8b4bd288294ca264057f"  # pragma: allowlist secret
C = CONSTANTS
YEARS = tuple(int(year) for year in C["development_years"].split(","))
SEED = int(C["seed"])
RESAMPLES = int(C["resamples"])
LEVEL = Decimal("0.05") / int(C["level_trials"])
UNKNOWN = "unknown"

# Section 2: the eight features and their bins, in the text's order.
FEATURES: dict[int, tuple[str, tuple[str, ...]]] = {
    1: ("Higher-timeframe trend", ("earned", "not")),
    2: ("Bitcoin's direction", ("agrees", "does not")),
    3: ("Volatility regime", ("top third", "not")),
    4: ("Path to the target", ("none", "one", "two or more")),
    5: ("Setup-candle delta", ("earned", "not")),
    6: ("Funding", ("crowd on the other side", "otherwise")),
    7: ("Session", ("00-08", "08-13", "13-21", "21-24")),
    8: ("Group size", ("none", "one or two", "three or more")),
}
EXITS = ("TARGET", "STOP", "TIME_EXIT")
Fetch = Callable[[str], bytes | None]
Say = Callable[[str], None]


class RunnersError(TargetsError):
    """The study cannot go on as asked; nothing is computed."""


def constants_sha256() -> str:
    text = json.dumps(CONSTANTS, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(text.encode()).hexdigest()


def check_protocol(repo: Path) -> None:
    """The approved text and the pinned numbers are the ones this code was
    written for."""
    try:
        text = (repo / PROTOCOL_PATH).read_bytes().replace(b"\r\n", b"\n")
    except OSError as exc:
        raise RunnersError(f"the protocol file cannot be read: {exc}") from exc
    if hashlib.sha256(text).hexdigest() != PROTOCOL_SHA256:
        raise RunnersError("PROTOCOL_CHANGED: not the approved text")
    if (
        constants_sha256() != CONSTANTS_SHA256
        or Decimal(C["cost_stress"]) != st.COST_RUNS["x1_5"]
        or RESAMPLES != 100 * int(C["level_trials"]) * 20
        or list(FEATURES) != list(range(1, 9))
    ):
        raise RunnersError("RULES_CHANGED: not the approved numbers")


def frozen_files(repo: Path) -> dict[str, str]:
    """sha256 of each code file the freeze pins (line ends normalised)."""
    found = {}
    for name in FROZEN_FILES:
        try:
            text = (repo / name).read_bytes().replace(b"\r\n", b"\n")
        except OSError as exc:
            raise RunnersError(f"{name} cannot be read: {exc}") from exc
        found[name] = hashlib.sha256(text).hexdigest()
    return found


# ---- funding rates -------------------------------------------------------------------


def funding_months(coin: str) -> list[str]:
    """The coin's months of funding files: from 2021-12 (XAUUSDT: its first
    month) to the targets study's last month."""
    first = st.months(coin)[0] if coin == st.XAU else FUNDING_FROM
    return [month for month in st.months(coin) if month >= first]


def funding_name(coin: str, month: str) -> str:
    return f"{coin}-fundingRate-{month}.zip"


def read_funding_manifest(data: Path) -> dict[str, str]:
    path = data / FUNDING_FOLDER / FUNDING_MANIFEST
    if not path.is_file():
        return {}
    try:
        found = json.loads(path.read_text("utf-8"))
    except (OSError, ValueError) as exc:
        raise RunnersError(f"the funding manifest cannot be read: {exc}") from exc
    return {str(name): str(digest) for name, digest in found.items()}


def download_funding(data: Path, fetch: Fetch, coins: Sequence[str]) -> dict[str, str]:
    """Every funding month file, kept as published, each checked against its
    ``.CHECKSUM`` (the targets study's rule: one more download on a fault,
    then UNAVAILABLE). They have their own manifest: the targets study's is
    not touched. Returns name -> sha256."""
    folder = data / FUNDING_FOLDER
    folder.mkdir(parents=True, exist_ok=True)
    manifest = read_funding_manifest(data)
    for coin in coins:
        for month in funding_months(coin):
            name = funding_name(coin, month)
            if name in manifest and (folder / name).is_file():
                continue
            url = f"{FUNDING_ARCHIVE}/{coin}/{name}"
            problem = ""
            for _ in range(2):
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
            (folder / name).write_bytes(body)
            manifest[name] = digest
            text = json.dumps(dict(sorted(manifest.items())), indent=1) + "\n"
            (folder / FUNDING_MANIFEST).write_text(text, "utf-8", newline="\n")
    return manifest


def read_funding(
    data: Path, coin: str, last: datetime | None = None
) -> list[tuple[datetime, Decimal]]:
    """The coin's settlements (time, rate) in order, from the stored files,
    each checked against the manifest. No file of a month at or after ``last``
    is opened."""
    manifest = read_funding_manifest(data)
    found: list[tuple[datetime, Decimal]] = []
    for month in funding_months(coin):
        if (
            last is not None
            and datetime(int(month[:4]), int(month[5:]), 1, tzinfo=UTC) >= last
        ):
            break
        name = funding_name(coin, month)
        path = data / FUNDING_FOLDER / name
        try:
            body = path.read_bytes()
        except OSError:
            raise Unavailable(f"{name}: not on disk; run the fetch stage") from None
        if hashlib.sha256(body).hexdigest() != manifest.get(name):
            raise Unavailable(f"{name}: not the file the fetch stage stored")
        try:
            with zipfile.ZipFile(io.BytesIO(body)) as archive:
                inner = archive.namelist()
                if len(inner) != 1:
                    raise Unavailable(f"{name}: not one file inside")
                text = archive.read(inner[0]).decode("utf-8")
            for row in csv.reader(io.StringIO(text)):
                if not row or not row[0].strip().lstrip("-").isdigit():
                    continue  # the header
                moment = st.EPOCH + timedelta(milliseconds=int(row[0]))
                found.append((moment, Decimal(row[2])))
        except (zipfile.BadZipFile, ValueError, IndexError, ArithmeticError) as exc:
            raise Unavailable(f"{name}: cannot be read ({exc})") from None
    if found != sorted(found):
        raise Unavailable(f"{coin}: funding settlements are out of order")
    return found


# ---- trend history: earlier 4h candles and 1D candles ---------------------------------


def _months_from(first: str, last: str) -> list[str]:
    year, month = int(first[:4]), int(first[5:])
    found = []
    while f"{year:04d}-{month:02d}" <= last:
        found.append(f"{year:04d}-{month:02d}")
        year, month = (year + 1, 1) if month == 12 else (year, month + 1)
    return found


def history_months(coin: str, interval: str) -> list[str]:
    """The month files of indicator history: 4h, the months before the
    targets study's own first month; 1D, every month to its last (it holds
    no 1D candles)."""
    own = st.months(coin)
    if interval == "4h":
        return [m for m in _months_from(HISTORY_FROM["4h"], own[-1]) if m < own[0]]
    return _months_from(HISTORY_FROM["1d"], own[-1])


def read_history_manifest(data: Path) -> dict[str, str]:
    path = data / HISTORY_FOLDER / HISTORY_MANIFEST
    if not path.is_file():
        return {}
    try:
        found = json.loads(path.read_text("utf-8"))
    except (OSError, ValueError) as exc:
        raise RunnersError(f"the trend-history manifest cannot be read: {exc}") from exc
    return {str(name): str(digest) for name, digest in found.items()}


def download_history(data: Path, fetch: Fetch, coins: Sequence[str]) -> dict[str, str]:
    """The earlier 4h candles and the 1D candles, kept as published, each
    checked against its ``.CHECKSUM`` (one more download on a fault, then
    UNAVAILABLE). A month before the coin's first published file is recorded
    as "not listed yet": the coin uses all it has, as v1 does. After its
    first file a missing month is a fault. Returns name -> sha256."""
    folder = data / HISTORY_FOLDER
    folder.mkdir(parents=True, exist_ok=True)
    manifest = read_history_manifest(data)
    for coin in coins:
        for interval in HISTORY_FROM:
            listed = False
            for month in history_months(coin, interval):
                name = st.file_name(coin, interval, month)
                if manifest.get(name) == NOT_LISTED:
                    continue
                if name in manifest and (folder / name).is_file():
                    listed = True
                    continue
                url = f"{HISTORY_ARCHIVE}/{coin}/{interval}/{name}"
                problem = ""
                body: bytes | None = None
                for _ in range(2):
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
                    if problem != "not in the public archive" or listed:
                        raise Unavailable(f"{name}: {problem}")
                    digest, body = NOT_LISTED, None
                if body is not None:
                    (folder / name).write_bytes(body)
                    listed = True
                manifest[name] = digest
                text = json.dumps(dict(sorted(manifest.items())), indent=1) + "\n"
                (folder / HISTORY_MANIFEST).write_text(text, "utf-8", newline="\n")
    return manifest


def read_history(
    data: Path, coin: str, interval: str, last: datetime | None = None
) -> list[Bar]:
    """The coin's indicator-history candles in order, from the stored files,
    each checked against the manifest. No file of a month at or after
    ``last`` is opened, and no candle opening at or after it is kept."""
    manifest = read_history_manifest(data)
    bars: list[Bar] = []
    for month in history_months(coin, interval):
        if (
            last is not None
            and datetime(int(month[:4]), int(month[5:]), 1, tzinfo=UTC) >= last
        ):
            break
        name = st.file_name(coin, interval, month)
        if manifest.get(name) == NOT_LISTED:
            continue
        try:
            body = (data / HISTORY_FOLDER / name).read_bytes()
        except OSError:
            raise Unavailable(f"{name}: not on disk; run the fetch stage") from None
        if hashlib.sha256(body).hexdigest() != manifest.get(name):
            raise Unavailable(f"{name}: not the file the fetch stage stored")
        bars += st.parse_month(body, name)
    for before, bar in zip(bars, bars[1:], strict=False):
        if bar.open_time <= before.open_time:
            raise Unavailable(f"{coin} {interval}: history candles are out of order")
    try:
        for bar in bars:
            rules.check_bars([bar], interval)
    except rules.PracticeDataError as exc:
        raise Unavailable(f"{coin} {interval}: {exc}") from None
    return [bar for bar in bars if last is None or bar.open_time < last]


def kept_files(data: Path, targets_out: Path) -> dict[str, str]:
    """sha256 of the targets study's files this study rests on: its manifest,
    its signal lists and its v1 results. They must never change here."""
    paths = [
        data / "manifest.json",
        *sorted((targets_out / "signals").glob("*.json")),
        *sorted(targets_out.glob(f"{stages.PREFIX}-v1-outcomes-*.json")),
    ]
    return {path.name: stages.sha256(path) for path in paths if path.is_file()}


# ---- section 2: the eight features ---------------------------------------------------


def closed_run(
    bars: Sequence[Bar], opens: Sequence[datetime], step: timedelta, closed_at: datetime
) -> Sequence[Bar]:
    """The candles the live engine would ask for at ``closed_at``: the last
    ``trend_candles`` closed by then. Only the unbroken run that ends at the
    last closed candle is used; if that candle itself is missing, none."""
    last = closed_at - (closed_at - st.EPOCH) % step - step  # opens of the last closed
    end = bisect.bisect_right(opens, last)
    if end == 0 or opens[end - 1] != last:
        return []
    low = max(0, end - int(T["trend_candles"]))
    start = end - 1
    while start > low and opens[start] - opens[start - 1] == step:
        start -= 1
    return bars[start:end]


def volatility_series(bars: Sequence[Bar], step: timedelta) -> list[Decimal | None]:
    """ATR14 (Wilder's, through each candle's close) divided by that close.
    A missing candle restarts it; None until 14 ranges are there."""
    period = int(T["atr_candles"])
    out: list[Decimal | None] = []
    seed: list[Decimal] = []
    value: Decimal | None = None
    for index, bar in enumerate(bars):
        before = bars[index - 1] if index else None
        if before is None or bar.open_time - before.open_time != step:
            seed, value = [], None
            out.append(None)
            continue
        spread = max(
            bar.high - bar.low,
            abs(bar.high - before.close),
            abs(bar.low - before.close),
        )
        if value is not None:
            value = (value * (period - 1) + spread) / period
        else:
            seed.append(spread)
            if len(seed) == period:
                value = sum(seed, Decimal(0)) / period
        out.append(None if value is None else value / bar.close)
    return out


def top_third(now: Decimal, before: Sequence[Decimal]) -> bool:
    """Feature 3: fewer than one third of the candles before are at or above."""
    return 3 * sum(value >= now for value in before) < len(before)


def session(closed_at: datetime) -> str:
    edges = [int(hour) for hour in C["session_hours"].split(",")]
    index = bisect.bisect_right(edges, closed_at.hour) - 1
    return FEATURES[7][1][index]


def path_bin(levels_in_the_way: int) -> str:
    return FEATURES[4][1][min(levels_in_the_way, 2)]


def group_bin(others: int) -> str:
    return FEATURES[8][1][0 if others == 0 else 1 if others <= 2 else 2]


def with_earlier(earlier: Sequence[Bar], bars: Sequence[Bar]) -> list[Bar]:
    """The archive's candles with the indicator history before them."""
    if earlier and bars and earlier[-1].open_time >= bars[0].open_time:
        raise RunnersError("the earlier candles overlap the study's own")
    return [*earlier, *bars]


class CoinData:
    """One coin's candles and funding, and Bitcoin's 4h candles, for the
    features of its signals. Nothing at or after the archive's limit.

    ``earlier`` (4h candles before the archive's first) and ``daily`` (1D
    candles) are indicator history for the trend only; ``bitcoin`` is
    Bitcoin's 4h candles with the same earlier history."""

    def __init__(
        self,
        archive: st.Archive,
        bitcoin: Sequence[Bar],
        funding: Sequence[tuple[datetime, Decimal]],
        earlier: Sequence[Bar] = (),
        daily: Sequence[Bar] = (),
    ) -> None:
        self.archive = archive
        self.bars = {tf: archive.series(tf) for tf in rules.TIMEFRAMES}
        self.opens = {
            tf: [bar.open_time for bar in bars] for tf, bars in self.bars.items()
        }
        self.trend_bars = {
            "4h": with_earlier(earlier, self.bars["4h"]),
            "1d": list(daily),
        }
        self.trend_opens = {
            tf: [bar.open_time for bar in bars] for tf, bars in self.trend_bars.items()
        }
        self.volatility = {
            tf: volatility_series(self.bars[tf], STEP[tf]) for tf in rules.TIMEFRAMES
        }
        self.bitcoin = bitcoin
        self.bitcoin_opens = [bar.open_time for bar in bitcoin]
        self.funding = funding
        self.funding_times = [at for at, _ in funding]
        self._trends: dict[tuple[str, datetime], str] = {}
        self._bitcoin: dict[datetime, int | None] = {}

    def trend(self, timeframe: str, closed_at: datetime) -> str:
        step = timedelta(days=1) if timeframe == "1d" else STEP[timeframe]
        key = (timeframe, closed_at - (closed_at - st.EPOCH) % step)
        if key not in self._trends:
            run = closed_run(
                self.trend_bars[timeframe], self.trend_opens[timeframe], step, closed_at
            )
            self._trends[key] = rules.trend(run)
        return self._trends[key]

    def bitcoin_side(self, closed_at: datetime) -> int | None:
        """+1: the last closed BTCUSDT 4h candle closed above its EMA 50;
        -1: below; 0: on it; None: it cannot be known."""
        step = STEP["4h"]
        key = closed_at - (closed_at - st.EPOCH) % step
        if key not in self._bitcoin:
            run = closed_run(self.bitcoin, self.bitcoin_opens, step, closed_at)
            closes = [bar.close for bar in run]
            level = ema(closes, int(C["btc_ema"]))[-1] if closes else None
            self._bitcoin[key] = (
                None if level is None else (closes[-1] > level) - (closes[-1] < level)
            )
        return self._bitcoin[key]

    def features(self, signal: Signal) -> dict[int, str]:
        """Features 1 to 7 of one signal (8 needs every coin's list). Each is
        known at the setup candle's close; ``unknown`` when it cannot be
        computed from the candles the study holds."""
        at, side, tf = signal.closed_at, signal.side, signal.timeframe
        sign = signal.sign
        found: dict[int, str] = {}
        # 1: v1's own Trend point (4h with the trade, 1D not against).
        point = rules.trend_part(side, self.trend("4h", at), self.trend("1d", at))
        found[1] = "earned" if point["points"] else "not"
        # 2: Bitcoin's last closed 4h candle against its EMA 50.
        bitcoin = self.bitcoin_side(at)
        found[2] = (
            UNKNOWN if bitcoin is None else "agrees" if bitcoin == sign else "does not"
        )
        # 3: ATR14 / close of the signal's candle among the 200 before.
        opens, step = self.opens[tf], STEP[tf]
        index = bisect.bisect_left(opens, at - step)
        if index >= len(opens) or opens[index] != at - step:
            raise RunnersError(f"{signal.key}: its setup candle is not in the data")
        count = int(C["volatility_candles"])
        window = self.volatility[tf][max(0, index - count) : index + 1]
        if len(window) != count + 1 or any(value is None for value in window):
            found[3] = UNKNOWN
        else:
            values = [value for value in window if value is not None]
            found[3] = "top third" if top_third(values[-1], values[:-1]) else "not"
        # 4: the in-the-way levels v1 put on the signal.
        found[4] = path_bin(len(signal.in_the_way))
        # 5: v1's second order-flow point, from v1's own code on the setup
        # candle (S1: the aggression candle and the one after).
        used = [self.bars[tf][index]]
        if signal.setup == "S1":
            if index == 0 or opens[index] - opens[index - 1] != step:
                raise RunnersError(
                    f"{signal.key}: its setup candles are not in the data"
                )
            used = [self.bars[tf][index - 1], *used]
        view = used if sign == 1 else [bar.mirrored() for bar in used]
        found[5] = (
            "earned" if rules._flow(signal.setup, view, Decimal(1))[1][0] else "not"
        )
        # 6: the last funding rate settled before the close.
        settled = bisect.bisect_left(self.funding_times, at)
        if settled == 0:
            found[6] = UNKNOWN
        else:
            rate = self.funding[settled - 1][1]
            found[6] = FEATURES[6][1][0] if sign * rate < 0 else FEATURES[6][1][1]
        # 7: the UTC hour of the setup candle's close.
        found[7] = session(at)
        return found


def group_sizes(signals: Sequence[Signal]) -> dict[tuple[Any, ...], int]:
    """Feature 8: for each v1 signal, the other coins with a v1 signal created
    at the same close, on the same timeframe, in the same direction."""
    together: dict[tuple[datetime, str, str], set[str]] = {}
    for signal in signals:
        slot = (signal.closed_at, signal.timeframe, signal.side)
        together.setdefault(slot, set()).add(signal.coin)
    return {
        signal.key: len(
            together[(signal.closed_at, signal.timeframe, signal.side)] - {signal.coin}
        )
        for signal in signals
    }


# ---- trades --------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Trade:
    """One v1 signal of the list with its features; an entered one also has
    how v1 closed it and its R after costs at 1x and 1.5x."""

    coin: str
    timeframe: str
    setup: str
    side: str
    closed_at: datetime
    features: Mapping[int, str]
    entered: bool
    entry_at: datetime | None = None
    reason: str = ""
    r: Decimal | None = None
    r_dearer: Decimal | None = None

    @property
    def runner(self) -> bool:
        return self.reason == "TARGET"

    def to_json(self) -> dict[str, Any]:
        return {
            "coin": self.coin,
            "timeframe": self.timeframe,
            "setup": self.setup,
            "side": self.side,
            "closed_at": self.closed_at.isoformat(),
            "features": {str(number): value for number, value in self.features.items()},
            "entered": self.entered,
            "entry_at": self.entry_at and self.entry_at.isoformat(),
            "reason": self.reason,
            "r": None if self.r is None else st._text(self.r),
            "r_1_5x": None if self.r_dearer is None else st._text(self.r_dearer),
        }

    @classmethod
    def from_json(cls, item: Mapping[str, Any]) -> Trade:
        return cls(
            item["coin"],
            item["timeframe"],
            item["setup"],
            item["side"],
            datetime.fromisoformat(item["closed_at"]),
            {int(number): value for number, value in item["features"].items()},
            item["entered"],
            item["entry_at"] and datetime.fromisoformat(item["entry_at"]),
            item["reason"],
            None if item["r"] is None else Decimal(item["r"]),
            None if item["r_1_5x"] is None else Decimal(item["r_1_5x"]),
        )


def stored_outcomes(
    targets_out: Path, window: str
) -> dict[tuple[Any, ...], tuple[str, str]]:
    """The v1 results the targets study stored for a window: key -> (R, R at
    1.5x costs), as text."""
    path = targets_out / f"{stages.PREFIX}-v1-outcomes-{window}.json"
    document = stages.read_json(path, f"the targets study's v1 {window} results")
    return {
        (s["closed_at"], s["coin"], s["timeframe"], s["setup"], s["side"]): (
            s["r"],
            s["r_1_5x"],
        )
        for s in document["signals"]
    }


def coin_trades(
    data: CoinData,
    signals: Sequence[Signal],
    groups: Mapping[tuple[Any, ...], int],
    stored: Mapping[tuple[Any, ...], tuple[str, str]],
) -> list[Trade]:
    """The coin's signals of one window as trades. Each entered trade's exit
    is the targets study's own computation and must equal what it stored."""
    trades = []
    for signal in signals:
        features = data.features(signal)
        features[8] = group_bin(groups[signal.key])
        entered = signal.state == "TRIGGERED"
        if not entered:
            trades.append(
                Trade(
                    signal.coin,
                    signal.timeframe,
                    signal.setup,
                    signal.side,
                    signal.closed_at,
                    features,
                    False,
                )
            )
            continue
        row = stages.row_for(data.archive, signal, {"v1": (signal.target, None)})
        r, dearer = row.r("v1"), row.r("v1", st.COST_RUNS["x1_5"])
        if stored.get(signal.key) != (st._text(r), st._text(dearer)):
            raise RunnersError(
                f"{signal.key}: its v1 result is not the one the targets study stored"
            )
        trades.append(
            Trade(
                signal.coin,
                signal.timeframe,
                signal.setup,
                signal.side,
                signal.closed_at,
                features,
                True,
                signal.entry_at,
                row.walks["v1"].reason,
                r,
                dearer,
            )
        )
    return trades


# ---- step 1: exploration -------------------------------------------------------------


def cell(trades: Sequence[Trade]) -> dict[str, Any]:
    """Section 3's figures for some entered trades."""
    values = [trade.r for trade in trades if trade.r is not None]
    n = len(values)
    spread = st.plain_range(values)

    def share(reason: str) -> str | None:
        hits = sum(trade.reason == reason for trade in trades)
        return stages.num(Decimal(100 * hits) / n, 1) if n else None

    return {
        "entered": n,
        "runner_share": share("TARGET"),
        "stop_share": share("STOP"),
        "time_out_share": share("TIME_EXIT"),
        "average_r": stages.num(st.mean(values)) if n else None,
        "average_r_range": spread and [stages.num(spread[0]), stages.num(spread[1])],
    }


def feature_table(trades: Sequence[Trade], number: int) -> dict[str, Any]:
    """One feature: each bin overall and per year (by the setup close)."""
    entered = [trade for trade in trades if trade.entered]
    table: dict[str, Any] = {"name": FEATURES[number][0], "bins": {}}
    for name in (*FEATURES[number][1], UNKNOWN):
        inside = [trade for trade in entered if trade.features[number] == name]
        table["bins"][name] = {
            "overall": cell(inside),
            "by_year": {
                str(year): cell([t for t in inside if t.closed_at.year == year])
                for year in YEARS
            },
        }
    return table


def average(trades: Sequence[Trade], dearer: bool = False) -> Decimal | None:
    values = [t.r_dearer if dearer else t.r for t in trades]
    known = [value for value in values if value is not None]
    return st.mean(known) if known else None


# ---- step 2: one score, by the recipe ------------------------------------------------


def qualify(trades: Sequence[Trade], number: int) -> dict[str, Any]:
    """Section 4.1 for one feature, on development's entered trades. Best and
    worst are the bins with the highest and lowest average R among all of the
    feature's bins that hold a trade."""
    entered = [trade for trade in trades if trade.entered]
    bins = {
        name: [trade for trade in entered if trade.features[number] == name]
        for name in FEATURES[number][1]
    }
    means = {
        name: value
        for name, inside in bins.items()
        for value in [average(inside)]
        if value is not None
    }
    held = [name for name in FEATURES[number][1] if name in means]
    found: dict[str, Any] = {
        "feature": number,
        "name": FEATURES[number][0],
        "qualifies": False,
    }
    if len(held) < 2:
        return found | {"why": "fewer than two bins hold a trade"}
    best = max(held, key=lambda name: (means[name], -held.index(name)))
    worst = min(held, key=lambda name: (means[name], held.index(name)))
    difference = means[best] - means[worst]
    years = 0
    for year in YEARS:
        top = average([t for t in bins[best] if t.closed_at.year == year])
        low = average([t for t in bins[worst] if t.closed_at.year == year])
        years += top is not None and low is not None and top > low
    sizes = (len(bins[best]), len(bins[worst]))
    reasons = []
    if difference < Decimal(C["qualify_difference_r"]):
        reasons.append("the difference is under 0.05R")
    if years < int(C["qualify_years"]):
        reasons.append("the best bin beats the worst in fewer than two years")
    if min(sizes) < int(C["qualify_bin_trades"]):
        reasons.append("a bin holds fewer than 300 entered trades")
    return found | {
        "best_bin": best,
        "worst_bin": worst,
        "difference_r": st._text(difference),
        "years_best_beats_worst": years,
        "trades_best": sizes[0],
        "trades_worst": sizes[1],
        "qualifies": not reasons,
        "why": "; ".join(reasons),
    }


def selected(trade: Trade, score: Sequence[Mapping[str, Any]]) -> bool:
    """Section 4.3: in the best bin of every feature of the score."""
    return all(trade.features[part["feature"]] == part["best_bin"] for part in score)


def recipe(trades: Sequence[Trade]) -> dict[str, Any]:
    """Section 4: the qualifying features in order, and the score."""
    checks = [qualify(trades, number) for number in FEATURES]
    ordered = sorted(
        (check for check in checks if check["qualifies"]),
        key=lambda check: (-Decimal(check["difference_r"]), check["feature"]),
    )
    entered = [trade for trade in trades if trade.entered]
    found: dict[str, Any] = {
        "checks": checks,
        "qualifying": [check["feature"] for check in ordered],
        "development_entered": len(entered),
    }
    if not ordered:
        return found | {
            "status": "NOT_SHOWN",
            "why": "nothing separates on development",
            "score": [],
        }
    parts = [
        {
            "feature": check["feature"],
            "name": check["name"],
            "best_bin": check["best_bin"],
        }
        for check in ordered[: int(C["score_features_max"])]
    ]
    note = ""
    if len(parts) == 2:
        both = sum(selected(trade, parts) for trade in entered)
        if both < Decimal(C["selected_share_min"]) * len(entered):
            note = (
                f"the two together select {both} of {len(entered)} development"
                " trades, under 10%: the first alone is used"
            )
            parts = parts[:1]
    chosen = sum(selected(trade, parts) for trade in entered)
    return found | {
        "status": "SCORE",
        "score": parts,
        "note": note,
        "development_selected": chosen,
    }


# ---- step 3: the gate ----------------------------------------------------------------


def gate(trades: Sequence[Trade], score: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """Section 5: it can only stop the study."""
    entered = [trade for trade in trades if trade.entered]
    chosen = [trade for trade in entered if selected(trade, score)]
    rest = [trade for trade in entered if not selected(trade, score)]
    figures = {
        run: {
            "selected_average_r": average(chosen, dearer),
            "unselected_average_r": average(rest, dearer),
        }
        for run, dearer in (("x1", False), ("x1_5", True))
    }
    checks = {
        "at least 300 selected entered trades": len(chosen)
        >= int(C["gate_selected_min"])
    }
    for run, found in figures.items():
        chosen_mean, rest_mean = (
            found["selected_average_r"],
            found["unselected_average_r"],
        )
        checks[f"selected average R above zero at {run}"] = (
            chosen_mean is not None and chosen_mean > 0
        )
        checks[f"selected average above the unselected at {run}"] = (
            chosen_mean is not None
            and rest_mean is not None
            and chosen_mean > rest_mean
        )
    return {
        "result": "CONTINUE" if all(checks.values()) else "NOT_SHOWN",
        "checks": checks,
        "selected": len(chosen),
        "unselected": len(rest),
        "selected_runner_share": cell(chosen)["runner_share"],
        "unselected_runner_share": cell(rest)["runner_share"],
        "figures": {
            run: {
                name: None if value is None else stages.num(value)
                for name, value in found.items()
            }
            for run, found in figures.items()
        },
    }


# ---- step 4: the rules of the one forward test ---------------------------------------


def forward_start(posted: date) -> date:
    """Section 6: data from the first UTC day after the freeze sha256 is
    posted."""
    return posted + timedelta(days=1)


def forward_deadline(posted: date) -> date:
    """24 months after the freeze: UNDERPOWERED if 400 are not reached."""
    months = posted.month - 1 + int(C["forward_months_max"])
    year, month = posted.year + months // 12, months % 12 + 1
    day = min(posted.day, 28)
    return date(year, month, day)


def forward_ready(selected_entered: int, today: date, posted: date) -> str:
    """Whether the one test may be run on a month's last day: RUN, WAIT or
    UNDERPOWERED. Only the count is looked at before."""
    if selected_entered >= int(C["forward_selected_min"]):
        return "RUN"
    return "UNDERPOWERED" if today >= forward_deadline(posted) else "WAIT"


Week = tuple[Decimal, int, Decimal, int]  # selected sum, count, unselected sum, count


def _weeks(trades: Sequence[Trade], score: Sequence[Mapping[str, Any]]) -> list[Week]:
    held: dict[tuple[int, int], list[Any]] = {}
    for trade in trades:
        assert trade.entry_at is not None and trade.r is not None
        row = held.setdefault(
            st.week_of(trade.entry_at), [Decimal(0), 0, Decimal(0), 0]
        )
        at = 0 if selected(trade, score) else 2
        row[at] += trade.r
        row[at + 1] += 1
    return [(row[0], row[1], row[2], row[3]) for _, row in sorted(held.items())]


def week_bounds(
    weeks: Sequence[Week], resamples: int = RESAMPLES
) -> tuple[Decimal, Decimal]:
    """The one-sided lower bounds at 5% / 70, bootstrapped over ISO weeks of
    entry (a week's trades stay together), seed 20261223: of the selected
    average, and of the selected average minus the unselected average. A
    resample without a selected or an unselected trade is drawn again."""
    generator = random.Random(SEED)
    size = len(weeks)
    means, gaps = [], []
    with localcontext() as context:
        context.prec = 34
        for _ in range(resamples):
            while True:
                picked = [weeks[generator.randrange(size)] for _ in range(size)]
                count, other = sum(w[1] for w in picked), sum(w[3] for w in picked)
                if count and other:
                    break
            mean = sum((w[0] for w in picked), Decimal(0)) / count
            means.append(mean)
            gaps.append(mean - sum((w[2] for w in picked), Decimal(0)) / other)
    means.sort()
    gaps.sort()
    index = int(LEVEL * resamples)
    return means[index], gaps[index]


def random_percentile(values: Sequence[Decimal], take: int) -> Decimal:
    """T3: the 95th percentile (nearest rank) of the averages of 1,000 random
    selections of ``take`` trades from the forward sample, seed 20261223."""
    generator = random.Random(SEED)
    draws = sorted(
        st.mean(generator.sample(list(values), take))
        for _ in range(int(C["random_selections"]))
    )
    rank = -(-int(C["random_percentile"]) * len(draws) // 100)
    return draws[rank - 1]


def judge_forward(
    trades: Sequence[Trade],
    score: Sequence[Mapping[str, Any]],
    resamples: int = RESAMPLES,
) -> dict[str, Any]:
    """Section 6's tests and verdict on the forward sample's entered trades.
    Called once, when ``forward_ready`` says RUN."""
    entered = [trade for trade in trades if trade.entered]
    chosen = [trade for trade in entered if selected(trade, score)]
    rest = [trade for trade in entered if not selected(trade, score)]
    if len(chosen) < int(C["forward_selected_min"]):
        raise RunnersError("the forward test is run only at 400 selected trades")
    if not rest:
        raise RunnersError("the forward sample holds no unselected trade")
    lower_mean, lower_gap = week_bounds(_weeks(entered, score), resamples)
    mean, dearer = average(chosen), average(chosen, dearer=True)
    assert mean is not None and dearer is not None
    bar = random_percentile([t.r for t in entered if t.r is not None], len(chosen))
    tests = {
        "T1 Profitable": lower_mean > 0 and dearer > 0,
        "T2 Separates": lower_gap > 0,
        "T3 Not luck of the draw": mean >= bar,
    }
    if all(tests.values()):
        verdict = "SELECTS_PROFITABLY"
    elif tests["T2 Separates"] and tests["T3 Not luck of the draw"]:
        verdict = "SEPARATES_ONLY"
    else:
        verdict = "NOT_SHOWN"
    return {
        "verdict": verdict,
        "tests": tests,
        "selected": len(chosen),
        "unselected": len(rest),
        "selected_average_r": stages.num(mean),
        "selected_average_r_1_5x": stages.num(dearer),
        "unselected_average_r": stages.num(average(rest)),
        "selected_runner_share": cell(chosen)["runner_share"],
        "lower_bound_selected_average": stages.num(lower_mean),
        "lower_bound_difference": stages.num(lower_gap),
        "random_selection_95th_percentile": stages.num(bar),
        "level": "5% / 70",
        "seed": SEED,
        "resamples": resamples,
    }


# ---- stages --------------------------------------------------------------------------


def header(stage: str, commit: str, manifest: Mapping[str, str]) -> dict[str, Any]:
    return {
        "study": STUDY_ID,
        "label": LABEL,
        "stage": stage,
        "code_commit": commit,
        "protocol_sha256": PROTOCOL_SHA256,
        "constants_sha256": CONSTANTS_SHA256,
        "pre_registration": PREREG,
        "owner_answer": OWNER_ANSWER,
        "targets_manifest_sha256": st.manifest_sha256(manifest),
    }


def write_report(out: Path, stage: str, report: Mapping[str, Any], text: str) -> str:
    digest = stages.write_json(out / f"{PREFIX}-{stage}.json", report)
    (out / f"{PREFIX}-{stage}.md").write_text(text, encoding="utf-8", newline="\n")
    return digest


def run_fetch(
    data: Path, out: Path, targets_out: Path, commit: str, fetch: Fetch
) -> dict[str, Any]:
    """The funding-rate files and the trend history of all ten coins. The
    study's klines are the targets study's, already in the data folder; its
    manifest, signal lists and v1 results must be the same after as before."""
    manifest = st.read_manifest(data)
    before = kept_files(data, targets_out)
    found = download_funding(data, fetch, st.COINS)
    history = download_history(data, fetch, st.COINS)
    if kept_files(data, targets_out) != before:
        raise RunnersError("a targets-study file changed during the fetch: stop")
    report = header("fetch", commit, manifest) | {
        "status": "OK",
        "funding_files": len(found),
        "funding_manifest_sha256": st.manifest_sha256(found),
        "trend_history_files": sum(v != NOT_LISTED for v in history.values()),
        "trend_history_months_before_listing": sorted(
            name for name, value in history.items() if value == NOT_LISTED
        ),
        "trend_history_manifest_sha256": st.manifest_sha256(history),
        "targets_files_unchanged": before,
    }
    text = (
        f"# {STUDY_ID}: funding files and trend history\n\n{len(found)} funding"
        f" files; {report['trend_history_files']} trend-history files (earlier 4h"
        " and 1D candles: indicator history only). The targets study's manifest,"
        " signal lists and v1 results are unchanged.\n"
    )
    write_report(out, "fetch", report, text)
    return report


def window_trades(
    data: Path, targets_out: Path, window: str, coins: Sequence[str], say: Say
) -> list[Trade]:
    """Every v1 signal of the window as a trade, coin by coin. For
    development no candle or funding row of 2025 or later is opened."""
    manifest = st.read_manifest(data)
    counts = stages.earlier(targets_out, "counts", manifest)
    limit = st.utc(st.SEALED[0]) if window == "development" else None
    lists = {
        coin: [
            signal
            for signal in stages.load_signals(targets_out, counts, coin)
            if signal.kind == "v1" and signal.window == window
        ]
        for coin in coins
    }
    groups = group_sizes([signal for found in lists.values() for signal in found])
    stored = stored_outcomes(targets_out, window)
    kept = kept_files(data, targets_out)
    # Indicator history only: no signal, trade or outcome comes from it.
    bitcoin = with_earlier(
        read_history(data, "BTCUSDT", "4h", limit),
        st.Archive(data, "BTCUSDT", last=limit).series("4h"),
    )
    trades: list[Trade] = []
    for coin in coins:
        say(f"{window} {coin}: {len(lists[coin])} signals")
        archive = st.Archive(data, coin, last=limit)
        held = CoinData(
            archive,
            bitcoin,
            read_funding(data, coin, limit),
            read_history(data, coin, "4h", limit),
            read_history(data, coin, "1d", limit),
        )
        trades += coin_trades(held, lists[coin], groups, stored)
    if kept_files(data, targets_out) != kept:
        raise RunnersError("a targets-study file changed during the run: stop")
    return trades


def run_explore(
    data: Path, out: Path, targets_out: Path, commit: str, repo: Path, say: Say
) -> dict[str, Any]:
    """Steps 1 and 2 on 2022-2024: the description, then the recipe."""
    manifest = st.read_manifest(data)
    if (out / MARKER).exists():
        raise RunnersError("the gate has already been started: nothing is redone")
    coins = [coin for coin in st.COINS if coin != st.XAU]
    trades = window_trades(data, targets_out, "development", coins, say)
    entered = [trade for trade in trades if trade.entered]
    found = recipe(trades)
    document = header("development-trades", commit, manifest) | {
        "trades": [trade.to_json() for trade in trades]
    }
    report = header("exploration", commit, manifest) | {
        "status": "OK",
        "window": "2022-01-01 to 2024-12-31",
        "note": "Information only: no test and no verdict. In past data, not proven.",
        "signals": len(trades),
        "entered": len(entered),
        "all": cell(entered),
        "features": {str(n): feature_table(trades, n) for n in FEATURES},
        "recipe": found,
        "frozen_files": frozen_files(repo),
        "trades_sha256": stages.write_json(
            out / f"{PREFIX}-development-trades.json", document
        ),
    }
    write_report(out, "exploration", report, exploration_markdown(report))
    return report


def run_freeze(
    data: Path, out: Path, commit: str, repo: Path
) -> tuple[dict[str, Any], str]:
    """Step 2's freeze: the chosen features and bins, the code and the text's
    hash, in one file whose sha256 is posted before the gate."""
    manifest = st.read_manifest(data)
    explored = stages.read_json(
        out / f"{PREFIX}-exploration.json", "the exploration report"
    )
    files = frozen_files(repo)
    if (
        explored.get("protocol_sha256") != PROTOCOL_SHA256
        or explored.get("constants_sha256") != CONSTANTS_SHA256
        or explored.get("frozen_files") != files
        or explored.get("targets_manifest_sha256") != st.manifest_sha256(manifest)
    ):
        raise RunnersError(
            "the exploration report was made by other code, text or data: run"
            " the explore stage again"
        )
    if (out / MARKER).exists():
        raise RunnersError("the gate has already been started")
    found = explored["recipe"]
    record = header("freeze", commit, manifest) | {
        "status": "FROZEN" if found["status"] == "SCORE" else "NOT_SHOWN",
        "verdict_if_stopped": None
        if found["status"] == "SCORE"
        else "NOT_SHOWN: nothing separates on development; no gate, no forward test",
        "score": found["score"],
        "score_rule": "a trade is selected when it is in the best bin of every"
        " feature of the score",
        "qualifying_features": found["qualifying"],
        "development_entered": found["development_entered"],
        "development_selected": found.get("development_selected"),
        "features": {
            str(n): {"name": name, "bins": list(bins)}
            for n, (name, bins) in FEATURES.items()
        },
        "constants": CONSTANTS,
        "frozen_files": files,
        "exploration_report_sha256": stages.sha256(out / f"{PREFIX}-exploration.json"),
        "forward_test": {
            "data_from": "the first UTC day after this record's sha256 is posted on #516",
            "signals": "produced by the frozen files above on the public archive,"
            " with v1's rules and v1's targets; the desk's live signals are not used",
            "run": "once, at the first month-end with at least 400 selected"
            " entered trades; UNDERPOWERED if not reached within 24 months",
            "tests": "T1, T2, T3 of section 6; bootstrap over ISO weeks of entry,"
            " seed 20261223, 140,000 resamples, level 5% / 70",
        },
    }
    path = out / f"{PREFIX}-freeze.json"
    if path.is_file() and stages.read_json(path, "the freeze record") != record:
        raise RunnersError("a different freeze record is already on disk: stop")
    return record, stages.write_json(path, record)


def load_freeze(out: Path, posted: str, repo: Path) -> dict[str, Any]:
    """The freeze record named by its posted sha256, made under this text and
    by these very code files."""
    path = out / f"{PREFIX}-freeze.json"
    if not posted:
        raise RunnersError("this stage needs --freeze-sha256, the value posted on #516")
    if not path.is_file() or stages.sha256(path) != posted:
        raise RunnersError("the freeze record on disk does not have that sha256")
    record = stages.read_json(path, "the freeze record")
    if record.get("protocol_sha256") != PROTOCOL_SHA256:
        raise RunnersError("the text changed since the freeze")
    if record.get("frozen_files") != frozen_files(repo):
        raise RunnersError("a frozen code file changed since the freeze")
    if record.get("status") != "FROZEN":
        raise RunnersError("the study stopped at step 2: there is no score to test")
    return record


def run_gate(
    data: Path,
    out: Path,
    targets_out: Path,
    commit: str,
    repo: Path,
    posted: str,
    say: Say,
) -> dict[str, Any]:
    """Step 3, once: the frozen score on 2025-01-01 to 2026-11-30."""
    manifest = st.read_manifest(data)
    record = load_freeze(out, posted, repo)
    marker = out / MARKER
    if marker.exists():
        raise RunnersError("the gate has already been started; it is run once")
    marker.write_text(f"{commit}\n{posted}\n", encoding="utf-8")
    trades = window_trades(data, targets_out, "sealed", st.COINS, say)
    found = gate(trades, record["score"])
    report = header("gate", commit, manifest) | {
        "status": "OK",
        "window": "2025-01-01 to 2026-11-30",
        "note": "This window has been seen before: it cannot pass anything. It"
        " can only stop the study.",
        "freeze_sha256": posted,
        "score": record["score"],
        "gate": found,
        "next": "the forward test, on data after the freeze"
        if found["result"] == "CONTINUE"
        else "NOT_SHOWN: no forward test is started",
    }
    write_report(out, "gate", report, gate_markdown(report))
    return report


# ---- reports -------------------------------------------------------------------------


def _row(values: Sequence[Any]) -> str:
    return "| " + " | ".join("" if v is None else str(v) for v in values) + " |"


def exploration_markdown(report: Mapping[str, Any]) -> str:
    lines = [
        f"# {STUDY_ID}: exploration, {report['window']}",
        "",
        f"**{report['note']}** {LABEL}. Code `{report['code_commit']}`.",
        "",
        f"{report['signals']} v1 signals, {report['entered']} entered. All entered"
        f" trades: runner share {report['all']['runner_share']}%, average R after"
        f" costs {report['all']['average_r']}.",
        "",
    ]
    head = [
        "Bin",
        "Period",
        "Entered",
        "Runner %",
        "Stop %",
        "Time-out %",
        "Average R",
        "95% range",
    ]
    for number, table in report["features"].items():
        lines += [
            f"## {number}. {table['name']}",
            "",
            _row(head),
            "|" + "---|" * len(head),
        ]
        for name, found in table["bins"].items():
            for period, c in (("all", found["overall"]), *found["by_year"].items()):
                spread = c["average_r_range"]
                lines.append(
                    _row(
                        [
                            name,
                            period,
                            c["entered"],
                            c["runner_share"],
                            c["stop_share"],
                            c["time_out_share"],
                            c["average_r"],
                            None if spread is None else f"{spread[0]} to {spread[1]}",
                        ]
                    )
                )
        lines.append("")
    found = report["recipe"]
    lines += ["## The recipe (section 4)", ""]
    head = [
        "Feature",
        "Best bin",
        "Worst bin",
        "Difference (R)",
        "Years best beats worst",
        "Trades best / worst",
        "Qualifies",
        "Why not",
    ]
    lines += [_row(head), "|" + "---|" * len(head)]
    for check in found["checks"]:
        lines.append(
            _row(
                [
                    f"{check['feature']}. {check['name']}",
                    check.get("best_bin"),
                    check.get("worst_bin"),
                    check.get("difference_r"),
                    check.get("years_best_beats_worst"),
                    f"{check.get('trades_best')} / {check.get('trades_worst')}",
                    "yes" if check["qualifies"] else "no",
                    check.get("why"),
                ]
            )
        )
    lines.append("")
    if found["status"] == "SCORE":
        parts = "; ".join(
            f"{p['feature']}. {p['name']}: {p['best_bin']}" for p in found["score"]
        )
        lines += [
            f"**Score:** {parts}. It selects {found['development_selected']} of"
            f" {found['development_entered']} development trades. {found['note']}".rstrip(),
        ]
    else:
        lines += [
            f"**No feature qualifies: {found['why']}. The study stops (NOT_SHOWN).**"
        ]
    return "\n".join([*lines, ""])


def gate_markdown(report: Mapping[str, Any]) -> str:
    found = report["gate"]
    lines = [
        f"# {STUDY_ID}: the gate, {report['window']}",
        "",
        f"**{report['note']}** {LABEL}. Code `{report['code_commit']}`; freeze"
        f" sha256 `{report['freeze_sha256']}`.",
        "",
        f"**Result: {found['result']}.** Next: {report['next']}.",
        "",
        f"Selected {found['selected']} entered trades, unselected {found['unselected']}.",
        "",
        _row(["Costs", "Selected average R", "Unselected average R"]),
        "|---|---|---|",
        *[
            _row([run, f["selected_average_r"], f["unselected_average_r"]])
            for run, f in found["figures"].items()
        ],
        "",
        *[
            f"- {'met' if ok else 'NOT met'}: {name}"
            for name, ok in found["checks"].items()
        ],
        "",
    ]
    return "\n".join(lines)


# ---- command line --------------------------------------------------------------------


def add_command(commands: Any) -> None:
    study = commands.add_parser(
        "signal-runners",
        help="practice-signal-runners-v1: what separates runners, one score, a"
        " gate (fetch, explore, freeze, gate). Research only.",
    )
    study.add_argument(
        "--stage", required=True, choices=("fetch", "explore", "freeze", "gate")
    )
    study.add_argument(
        "--data",
        type=Path,
        default=Path("research-data/signal-targets"),
        help="the practice-signal-targets-v1 data folder (its klines are reused)",
    )
    study.add_argument(
        "--out", type=Path, default=Path("research-output/signal-runners")
    )
    study.add_argument(
        "--targets-out",
        type=Path,
        default=Path("research-output/signal-targets"),
        help="the practice-signal-targets-v1 output folder (its signal list and v1 results)",
    )
    study.add_argument(
        "--freeze-sha256",
        default="",
        help="gate: the sha256 the freeze stage printed and that was posted on #516",
    )


def run_command(args: Any) -> int:
    """One stage at a time; a clean commit and the approved text. Exit 0:
    done; 1: the study stopped (NOT_SHOWN); 2: refused."""
    import sys

    from trading_platform_api.research import provenance
    from trading_platform_api.research.crowded_positioning import CrowdedError, http_get

    def say(text: str) -> None:
        print(text, flush=True)

    data, out, upstream = args.data, args.out, args.targets_out
    try:
        git = provenance.run_git(Path(__file__).resolve().parent)
        commit = provenance.code_commit(git)
        repo = Path(git(["rev-parse", "--show-toplevel"]).strip())
        check_protocol(repo)
        st.check_protocol(repo)
        stopped = False
        if args.stage == "fetch":
            run_fetch(data, out, upstream, commit, http_get)
        elif args.stage == "explore":
            report = run_explore(data, out, upstream, commit, repo, say)
            stopped = report["recipe"]["status"] != "SCORE"
        elif args.stage == "freeze":
            record, digest = run_freeze(data, out, commit, repo)
            stopped = record["status"] != "FROZEN"
            print(f"freeze record sha256 {digest}")
            print(
                "The study stopped at step 2 (NOT_SHOWN): no gate and no forward test."
                if stopped
                else "Post this sha256 on #516 now: the forward test counts only"
                " data after the day it is posted. Then run the gate stage with"
                " --freeze-sha256."
            )
        else:
            report = run_gate(
                data, out, upstream, commit, repo, args.freeze_sha256, say
            )
            stopped = report["gate"]["result"] != "CONTINUE"
            print(f"gate: {report['gate']['result']}")
    except (TargetsError, provenance.ProvenanceError, CrowdedError, OSError) as exc:
        print(f"refused (fail closed): {exc}", file=sys.stderr)
        return 2
    print(f"wrote {out}/{PREFIX}-{args.stage}. {LABEL}")
    return 1 if stopped else 0
