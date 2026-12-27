"""`broad-signal-study-v1`: the two approved downloads, and Binance's order minimums.

- **perp:** USD-M perpetual candles with taker-buy volume, 15m and 1h, 2020-06 to
  2024-12, for U3 and U5 (``owner-answer:broad-signal-study-data``).
- **spot:** spot candles with taker-buy volume, 1h, 2020-07 to 2024-12, for U5
  (``owner-answer:signal-library-v1-addendum-1``).

Both for the seven design coins, from Binance's public monthly archive, without a key.
Every file is checked against its published ``.CHECKSUM``. Each set goes into a new
folder of its own and stops at 500 MB. No name outside the approved list is asked for.

The engine takes only the taker-buy volume from the perpetual files, and only where
their prices and volume are those of the study's own candles.
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
import zipfile
from collections.abc import Callable, Iterable, Iterator, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

from trading_platform_api.research.broad_data import (
    PRICE_DIGITS,
    SPOT,
    STEP,
    TAKER,
    VOLUME_DIGITS,
    Extra,
    Market,
    Tape,
    _whole,
    load,
)
from trading_platform_api.research.broad_files import (
    CHECK_COINS,
    DESIGN_COINS,
    SCREEN_END,
    STUDY,
    ms,
    stamp,
)
from trading_platform_api.research.broad_trades import Minimums
from trading_platform_api.research.long_run import low_priority, write_whole
from trading_platform_api.research.read_only_report import (
    ReadOnlyError,
    guarded,
    write_pair,
)

ARCHIVE = "https://data.binance.vision/data"
RULES_URL = "https://fapi.binance.com/fapi/v1/exchangeInfo"
LIMIT = 500 * 10**6  # bytes, for each set
MANIFEST, RULES_FILE = "manifest.json", "binance-usdm-rules.json"
MOST_MISSING = Decimal("0.01")
MOST_OTHER_PRICES = Decimal("0.001")  # of a coin's candles on one timeframe
SPOT_APART = Decimal("0.05")
Fetch = Callable[[str], bytes | None]
Bars = dict[int, tuple[int, int, int, int, int, int]]  # as ``Tape.add`` takes them


@dataclass(frozen=True)
class Source:
    """One approved download."""

    name: str
    path: str
    timeframes: tuple[str, ...]
    first: str
    folder: Path

    def files(self, coin: str) -> Iterator[tuple[str, str, str]]:
        """Timeframe, month and file name, in order of time."""
        year, month = map(int, self.first.split("-"))
        for timeframe in self.timeframes:
            for k in range((2024 - year) * 12 + 12 - month + 1):
                y, m = divmod(year * 12 + month - 1 + k, 12)
                stated = f"{y}-{m + 1:02d}"
                yield timeframe, stated, f"{coin}-{timeframe}-{stated}.zip"

    def url(self, coin: str, timeframe: str, name: str) -> str:
        return f"{ARCHIVE}/{self.path}/{coin}/{timeframe}/{name}"


SOURCES = {
    "perp": Source(
        "perp",
        "futures/um/monthly/klines",
        ("15m", "1h"),
        "2020-06",
        Path("research-data/broad-perp-taker"),
    ),
    "spot": Source(
        "spot",
        "spot/monthly/klines",
        ("1h",),
        "2020-07",
        Path("research-data/broad-spot"),
    ),
}


# ---- the download ---------------------------------------------------------------------


def read_manifest(folder: Path, source: Source) -> dict[str, Any]:
    found: dict[str, Any] = json.loads((folder / MANIFEST).read_bytes())
    if found.get("study") != STUDY or found.get("set") != source.name:
        raise ReadOnlyError("WRONG_FOLDER: it belongs to another download")
    return found


def fetch_set(
    source: Source,
    folder: Path,
    fetch: Fetch,
    say: Callable[[str], None] = lambda text: None,
    limit: int = LIMIT,
) -> dict[str, Any]:
    """Every file of the set. A stopped download goes on with the same command."""
    if not (folder / MANIFEST).is_file():
        if folder.is_dir() and any(folder.iterdir()):
            raise ReadOnlyError("NOT_A_NEW_FOLDER: give a new, empty folder")
        manifest: dict[str, Any] = {
            "study": STUDY,
            "set": source.name,
            "files": {},
            "not_offered": [],
            "complete": False,
        }
    else:
        manifest = read_manifest(folder, source)
    files, absent = manifest["files"], manifest["not_offered"]

    def save() -> None:
        text = json.dumps(manifest, indent=1, sort_keys=True) + "\n"
        write_whole(folder / MANIFEST, text.encode())

    save()
    for coin in DESIGN_COINS:
        started: set[str] = set()  # timeframes whose first file has been seen
        for timeframe, _, name in source.files(coin):
            if name in files and (folder / name).is_file():
                started.add(timeframe)
                continue
            if name in absent:
                continue
            body = _checked(fetch, source.url(coin, timeframe, name), name)
            if body is None:
                if timeframe in started:
                    raise ReadOnlyError(f"MISSING: {name} is not in the archive")
                absent.append(name)  # before the coin was listed
                save()
                continue
            started.add(timeframe)
            size = sum(file["bytes"] for file in files.values()) + len(body)
            if size > limit:
                raise ReadOnlyError(
                    f"OVER_THE_LIMIT: {name} would pass {limit // 10**6} MB. Back to"
                    " the owner"
                )
            write_whole(folder / name, body)
            digest = hashlib.sha256(body).hexdigest()
            files[name] = {"sha256": digest, "bytes": len(body)}
            save()
        held = [file["bytes"] for name, file in files.items() if name.startswith(coin)]
        say(f"{coin}: {len(held)} files, {sum(held) / 1e6:.1f} MB")
    manifest["complete"] = True
    save()
    return manifest


def _checked(fetch: Fetch, url: str, name: str) -> bytes | None:
    for _ in range(2):
        body = fetch(url)
        if body is None:
            return None
        check = fetch(f"{url}.CHECKSUM")
        stated = (check or b"").decode("utf-8", "replace").split()[:1]
        if stated == [hashlib.sha256(body).hexdigest()]:
            return body
    raise ReadOnlyError(f"CHECKSUM_FAILED: {name}")


# ---- reading it -------------------------------------------------------------------------


class Folder:
    """A finished download. Its manifest is the one whose sha256 was given."""

    def __init__(self, source: Source, folder: Path, sha256: str) -> None:
        self.source, self.folder = source, folder
        raw = (folder / MANIFEST).read_bytes()
        if hashlib.sha256(raw).hexdigest() != sha256:
            raise ReadOnlyError(f"WRONG_MANIFEST: {source.name}: not the one given")
        self.manifest = read_manifest(folder, source)
        if not self.manifest["complete"]:
            raise ReadOnlyError(f"NOT_COMPLETE: the {source.name} download")

    def bars(self, coin: str, timeframe: str) -> Bars:
        found: Bars = {}
        for frame, month, name in self.source.files(coin):
            if frame != timeframe or name in self.manifest["not_offered"]:
                continue
            body = (self.folder / name).read_bytes()
            stated = self.manifest["files"][name]["sha256"]
            if hashlib.sha256(body).hexdigest() != stated:
                raise ReadOnlyError(f"CHANGED: {name} is not the file downloaded")
            found.update(_rows(body, name, month, STEP[timeframe]))
        return found


def _rows(body: bytes, name: str, month: str, step: int) -> Bars:
    first = ms(f"{month}-01")
    year, number = map(int, month.split("-"))
    after = f"{year + number // 12}-{number % 12 + 1:02d}-01"
    end = min(ms(after), SCREEN_END)
    try:
        with zipfile.ZipFile(io.BytesIO(body)) as archive:
            (member,) = archive.namelist()
            text = archive.read(member).decode("utf-8")
    except (zipfile.BadZipFile, UnicodeDecodeError, ValueError):
        raise ReadOnlyError(f"BAD_FILE: {name} is not one CSV in a zip") from None
    found: Bars = {}
    for row in csv.reader(io.StringIO(text)):
        if not row or not row[0].isdigit():
            continue  # the header of newer files
        try:
            at = int(row[0])
            if not first <= at < end or at % step or at in found:
                raise ReadOnlyError(f"BAD_FILE: {name}: a row outside its month")
            opened, high, low, close = (_whole(v, PRICE_DIGITS) for v in row[1:5])
            volume, taker = _whole(row[5], VOLUME_DIGITS), _whole(row[9], VOLUME_DIGITS)
        except (ValueError, IndexError, InvalidOperation):
            raise ReadOnlyError(f"BAD_FILE: {name}: a row that is no candle") from None
        if taker > volume:
            raise ReadOnlyError(f"BAD_FILE: {name}: more bought than traded")
        found[at] = (opened, high, low, close, volume, taker)
    return found


@dataclass
class Match:
    """The archive's perpetual candles beside the study's own. A candle that is
    missing, or has another price or volume, gives no taker-buy value."""

    candles: int = 0
    missing: list[int] = field(default_factory=list)
    other_price: list[int] = field(default_factory=list)
    other_volume: list[int] = field(default_factory=list)
    taker: dict[int, int] = field(default_factory=dict)

    @property
    def fault(self) -> str | None:
        """Why the whole set is refused: too many of them, not one."""
        if len(self.other_price) > MOST_OTHER_PRICES * self.candles:
            return (
                f"{len(self.other_price):,} of {self.candles:,} candles with other"
                f" prices, over 0.1%, the first at {stamp(self.other_price[0])}"
            )
        if len(self.missing) > MOST_MISSING * self.candles:
            return f"{len(self.missing):,} of {self.candles:,} candles are not in it"
        return None

    def report(self) -> dict[str, Any]:
        return {
            "candles": self.candles,
            "not_in_the_download": _by_date(self.missing),
            "other_prices": _by_date(self.other_price),
            "other_volume_only": _by_date(self.other_volume),
        }


def _by_date(times: Iterable[int]) -> dict[str, int]:
    found: dict[str, int] = {}
    for at in times:
        day = stamp(at)[:10]
        found[day] = found.get(day, 0) + 1
    return found


def match(own: Iterable[list[str]], archive: Bars) -> Match:
    """Taker-buy volume is taken only where price and volume are the same."""
    found = Match()
    for row in own:
        at = int(row[0])
        found.candles += 1
        other = archive.get(at)
        if other is None:
            found.missing.append(at)
        elif other[:4] != tuple(_whole(text, PRICE_DIGITS) for text in row[1:5]):
            found.other_price.append(at)
        elif other[4] != _whole(row[5], VOLUME_DIGITS):
            found.other_volume.append(at)
        else:
            found.taker[at] = other[5]
    return found


def spot_apart(perp: Iterable[list[str]], spot: Bars) -> tuple[int, int]:
    """Hours held by both, and those whose closes are over 5% apart: another coin's
    file, or another unit, would show here."""
    both = apart = 0
    for row in perp:
        other = spot.get(int(row[0]))
        if other is not None:
            both += 1
            mine = _whole(row[4], PRICE_DIGITS)
            apart += abs(other[3] - mine) > SPOT_APART * mine
    return both, apart


Reader = Callable[[str], Iterator[list[str]]]


class Extras:
    """Reads both downloads for the engine, coin by coin. What is not given, or does
    not fit, is missing with its reason; nothing else stops."""

    def __init__(self, perp: Folder | None, spot: Folder | None) -> None:
        self.perp, self.spot = perp, spot
        self.missing = {}
        if perp is None:
            self.missing[TAKER] = "its download was not given"
        if spot is None:
            self.missing[SPOT] = "its download was not given"
        self.report: dict[str, dict[str, Any]] = {}

    def __call__(self, coin: str, own: Reader) -> Extra:
        taker, tape = {}, None
        report = self.report[coin] = {}
        if self.perp is not None:
            for timeframe in self.perp.source.timeframes:
                found = match(own(timeframe), self.perp.bars(coin, timeframe))
                taker[timeframe] = found.taker
                report[f"perp {timeframe}"] = found.report()
                if found.fault:
                    self.missing[TAKER] = f"{coin} {timeframe}: {found.fault}"
        if self.spot is not None:
            bars = self.spot.bars(coin, "1h")
            both, apart = spot_apart(own("1h"), bars)
            report["spot 1h"] = {"candles_in_both": both, "over_5_percent_apart": apart}
            if not both or apart > MOST_MISSING * both:
                self.missing[SPOT] = f"{coin}: the prices do not fit the perpetual's"
            tape = Tape(coin, "1h")
            for at in sorted(bars):
                tape.add(at, bars[at])
        return Extra(taker, tape)


def load_all(
    data: Path, files: Path, files_sha256: str, extras: Extras | None = None
) -> tuple[Market, dict[str, Any]]:
    """The market of ``broad_data.load`` with whatever the downloads add."""
    extras = extras or Extras(None, None)
    market = load(data, files, files_sha256, extras)
    has = frozenset({TAKER, SPOT} - set(extras.missing))
    return (
        Market(market.coins, market.synthetic, market.files, has, extras.missing),
        extras.report,
    )


# ---- Binance's order minimums --------------------------------------------------------------


def parse_rules(body: bytes, read_on: str) -> dict[str, Any]:
    """Minimum order value, quantity step and least quantity of the study's coins. For
    a market order Binance states a second step and quantity: the larger one holds."""
    symbols = {one["symbol"]: one for one in json.loads(body)["symbols"]}
    coins = {}
    for coin in (*DESIGN_COINS, *CHECK_COINS):
        rules = {rule["filterType"]: rule for rule in symbols[coin]["filters"]}
        lots = [
            rules[name] for name in ("LOT_SIZE", "MARKET_LOT_SIZE") if name in rules
        ]
        coins[coin] = {
            "minimum_order_usdt": rules["MIN_NOTIONAL"]["notional"],
            "quantity_step": max((lot["stepSize"] for lot in lots), key=Decimal),
            "minimum_quantity": max((lot["minQty"] for lot in lots), key=Decimal),
        }
    return {"study": STUDY, "source": RULES_URL, "read_on": read_on, "coins": coins}


def read_rules(path: Path, sha256: str) -> tuple[dict[str, Minimums], str]:
    raw = path.read_bytes()
    if hashlib.sha256(raw).hexdigest() != sha256:
        raise ReadOnlyError("WRONG_RULES: not the rules file whose sha256 was given")
    found = json.loads(raw)
    coins = {}
    for coin, one in found["coins"].items():
        names = ("minimum_order_usdt", "quantity_step", "minimum_quantity")
        values = [Decimal(one[name]) for name in names]
        if any(not value.is_finite() or value <= 0 for value in values):
            raise ReadOnlyError(f"WRONG_RULES: {coin}")
        coins[coin] = Minimums(*values)
    return coins, str(found["read_on"])


# ---- the command -------------------------------------------------------------------------------


def dates_text(value: int | Mapping[str, int]) -> str:
    """A number, or how many and on which dates."""
    if isinstance(value, int):
        return f"{value:,}"
    if not value:
        return "0"
    days = ", ".join(f"{day}: {count}" for day, count in value.items())
    return f"**{sum(value.values()):,}** ({days})"


def to_markdown(report: Mapping[str, Any], digest: str) -> str:
    lines = [
        f"# `{STUDY}`: the downloads beside the study's own candles",
        "",
        "Counts only: no price is shown and no result is computed. Nothing from 2025 on.",
        "",
        "| Coin | Data | Counts |",
        "|---|---|---|",
    ]
    for coin, parts in report["coins"].items():
        for name, counts in parts.items():
            said = ", ".join(
                f"{k.replace('_', ' ')} {dates_text(v)}" for k, v in counts.items()
            )
            lines.append(f"| {coin} | {name} | {said} |")
    lines += [""]
    for data in (TAKER, SPOT):
        reason = report["missing"].get(data)
        lines.append(f"- {data}: " + (f"NOT USABLE: {reason}" if reason else "usable"))
    lines += [
        *(
            f"- {name} manifest sha256: `{s}`"
            for name, s in report["manifests"].items()
        ),
        f"- Code commit: `{report['code_commit']}`",
        f"- Report json sha256: `{digest}`",
        "",
    ]
    return "\n".join(lines)


def add_command(commands: Any) -> None:
    command = commands.add_parser(
        "broad-extra",
        help=f"{STUDY} (#516): the two approved free downloads with taker-buy volume,"
        " their comparison with the study's candles, and Binance's order minimums.",
    )
    command.add_argument(
        "--stage",
        required=True,
        choices=("fetch-perp", "fetch-spot", "compare", "rules"),
    )
    command.add_argument("--perp", type=Path, default=SOURCES["perp"].folder)
    command.add_argument("--spot", type=Path, default=SOURCES["spot"].folder)
    command.add_argument("--data", type=Path, help="compare: the study's data folder")
    out = Path(f"research-output/{STUDY}")
    command.add_argument("--files", type=Path, help="compare: broad-signal-files.json")
    command.add_argument("--files-sha256", help="compare: of that file")
    command.add_argument("--out", type=Path, default=out)


def sha_of(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def run_command(args: Any) -> int:
    from trading_platform_api.research.crowded_positioning import http_get

    unusable: list[str] = []

    def get(url: str) -> bytes | None:
        return http_get(url)

    def work(commit: str) -> None:
        low_priority()
        if args.stage == "rules":
            body = get(RULES_URL)
            if body is None:
                raise ReadOnlyError("NO_RULES: Binance's rules page is not there")
            rules = parse_rules(body, datetime.now(UTC).strftime("%Y-%m-%d"))
            path = args.out / RULES_FILE
            write_whole(path, (json.dumps(rules, indent=1) + "\n").encode())
            for coin, one in rules["coins"].items():
                print(f"{coin}: {', '.join(f'{k} {v}' for k, v in one.items())}")
            print(f"wrote {RULES_FILE} in the output folder, sha256 {sha_of(path)}")
            return
        if args.stage.startswith("fetch-"):
            source = SOURCES[args.stage.removeprefix("fetch-")]
            folder = getattr(args, source.name)
            found = fetch_set(source, folder, get, lambda text: print(text, flush=True))
            size = sum(file["bytes"] for file in found["files"].values())
            print(
                f"{len(found['files'])} files, {size / 1e6:.1f} MB, all match their"
                f" checksums; {len(found['not_offered'])} from before a listing"
            )
            print(f"{MANIFEST} sha256 {sha_of(folder / MANIFEST)}")
            return
        if not (args.data and args.files and args.files_sha256):
            raise ReadOnlyError("compare needs --data, --files and --files-sha256")
        folders, manifests = {}, {}
        for name, source in SOURCES.items():
            folder = getattr(args, name)
            if (folder / MANIFEST).is_file():
                manifests[name] = sha_of(folder / MANIFEST)
                folders[name] = Folder(source, folder, manifests[name])
        extras = Extras(folders.get("perp"), folders.get("spot"))
        market, counts = load_all(args.data, args.files, args.files_sha256, extras)
        unusable.extend(market.missing)
        report = {
            "study": STUDY,
            "coins": counts,
            "missing": dict(market.missing),
            "manifests": manifests,
            "code_commit": commit,
        }
        print(write_pair(args.out, "broad-signal-extra", report, to_markdown)[1])

    folders = (args.perp, args.spot, args.data, args.files, args.out)
    return guarded(work, folders) or int(bool(unusable))
