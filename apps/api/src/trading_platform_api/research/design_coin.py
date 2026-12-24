"""The seventh design coin: median daily USDT volume of seven coins (#516).

Rule 6 of ``claude-note:statistics-rules-v3`` (issuecomment-8023001411), with
the data source approved in ``owner-answer:plan-review-approved``
(issuecomment-8024288656, item 3): Binance's public, keyless monthly archive of
USD-M 1d klines, 2022-01 to 2024-12, 252 files, each checked against its
``.CHECKSUM``.

- ``fetch`` downloads the files into a folder of their own.
- ``measure`` reads two fields of each row, the open time and the quote (USDT)
  volume, and reports one median per coin. No other field is looked at, and no
  price, return, volatility, signal or result is computed or shown.

Nothing is filled: a missing or invalid day is left out and counted. The report
does not name a pick; the reviewer applies the rule to the table. Reports and
messages hold file names only, never a local path.
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
import zipfile
from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from pathlib import Path
from statistics import median
from typing import Any

from trading_platform_api.research.signal_targets import (
    TargetsError,
    manifest_sha256,
    read_manifest,
    write_manifest,
)

ISSUE = (
    "https://github.com/AnjanaKavinda/crypto-trading-ai-agent-platform/"
    "issues/516#issuecomment-"
)
RULE = f"{ISSUE}8023001411"
OWNER_ANSWER = f"{ISSUE}8024288656"
LABEL = "RESEARCH - volume count only; no price, signal or result"
ARCHIVE = "https://data.binance.vision/data/futures/um/monthly/klines"
COINS = (
    "ADAUSDT",
    "AVAXUSDT",
    "LINKUSDT",
    "LTCUSDT",
    "DOTUSDT",
    "TRXUSDT",
    "BCHUSDT",
)
FIRST, LAST = date(2022, 1, 1), date(2024, 12, 31)
DAYS = (LAST - FIRST).days + 1  # 1,096
MIN_VALID_DAYS = 1090
TIE_YEAR = 2024
MONTHS = tuple(f"{y}-{m:02d}" for y in (2022, 2023, 2024) for m in range(1, 13))
DAY_MS = 86_400_000
OPEN_TIME, QUOTE_VOLUME = 0, 7  # the only two kline fields that are read
REPORT = "design-coin-volume"
EPOCH = date(1970, 1, 1)

Fetch = Callable[[str], bytes | None]


class DesignCoinError(TargetsError):
    """The measurement cannot be made honestly: nothing is written."""


def file_name(coin: str, month: str) -> str:
    return f"{coin}-1d-{month}.zip"


NAMES = tuple(file_name(coin, month) for coin in COINS for month in MONTHS)


# ---- fetch --------------------------------------------------------------------------


def download(
    data: Path, fetch: Fetch, say: Callable[[str], None] = lambda _: None
) -> dict[str, str]:
    """The 252 files, kept as published. A file already in the manifest is not
    fetched again; one that is absent or fails its checksum twice stops the
    run. The folder must be new, or one this command started."""
    if data.is_dir() and any(data.iterdir()) and not (data / "manifest.json").is_file():
        raise DesignCoinError("the data folder holds other files: give a new folder")
    data.mkdir(parents=True, exist_ok=True)
    manifest = read_manifest(data)
    if set(manifest) - set(NAMES):
        raise DesignCoinError("the data folder belongs to another study")
    write_manifest(data, manifest)
    for coin in COINS:
        for month in MONTHS:
            name = file_name(coin, month)
            if name in manifest and (data / name).is_file():
                continue
            url = f"{ARCHIVE}/{coin}/1d/{name}"
            problem = ""
            for _ in range(2):
                body, check = fetch(url), fetch(f"{url}.CHECKSUM")
                if body is None or check is None:
                    problem = "not in the public archive"
                    continue
                digest = hashlib.sha256(body).hexdigest()
                if check.decode("utf-8", "replace").split()[:1] == [digest]:
                    break
                problem = "does not match its .CHECKSUM"
            else:
                raise DesignCoinError(f"{name}: {problem}")
            (data / name).write_bytes(body)
            manifest[name] = digest
            write_manifest(data, manifest)
        say(f"{coin}: {len(MONTHS)} files checked")
    return manifest


# ---- what a valid day is (the build's reading of rule 6; change it only here) --------


def valid_volume(values: Sequence[str]) -> Decimal | None:
    """The day's quote volume, or None when the day is invalid. ``values`` are
    the quote-volume fields of every row that opens on that UTC day. Valid:
    exactly one row, whose field is a finite number of zero or more."""
    if len(values) != 1:
        return None
    try:
        volume = Decimal(values[0].strip())
    except InvalidOperation:
        return None
    return volume if volume.is_finite() and volume >= 0 else None


# ---- measure ------------------------------------------------------------------------


@dataclass(frozen=True)
class CoinDays:
    volumes: Mapping[date, Decimal]  # the valid days
    missing: int  # days with no row on the daily grid
    invalid: int  # days with a row that is not valid
    stray_rows: int  # rows off the daily grid, outside the month, or unreadable


def read_rows(body: bytes, name: str) -> list[tuple[str, str]]:
    """The open time and quote volume of each row, as text."""
    try:
        with zipfile.ZipFile(io.BytesIO(body)) as archive:
            members = [m for m in archive.namelist() if m.endswith(".csv")]
            if len(members) != 1:
                raise DesignCoinError(f"{name}: expected one CSV file inside")
            text = archive.read(members[0]).decode("utf-8")
    except (zipfile.BadZipFile, UnicodeDecodeError):
        raise DesignCoinError(f"{name}: not a readable zip file") from None
    rows = []
    for number, row in enumerate(csv.reader(io.StringIO(text))):
        if not row or (number == 0 and row[OPEN_TIME] == "open_time"):
            continue  # an empty line, or the header of newer files
        volume = row[QUOTE_VOLUME] if len(row) > QUOTE_VOLUME else ""
        rows.append((row[OPEN_TIME].strip(), volume))
    return rows


def coin_days(data: Path, coin: str, manifest: Mapping[str, str]) -> CoinDays:
    found: dict[date, list[str]] = {}
    stray = 0
    for month in MONTHS:
        name = file_name(coin, month)
        try:
            body = (data / name).read_bytes()
        except OSError:
            raise DesignCoinError(f"{name}: the file is missing") from None
        if hashlib.sha256(body).hexdigest() != manifest[name]:
            raise DesignCoinError(f"{name}: not the file that was downloaded")
        for opened, volume in read_rows(body, name):
            at = int(opened) if opened.isascii() and opened.isdigit() else -1
            on_grid = 0 <= at < 10**13 and at % DAY_MS == 0
            day = EPOCH + timedelta(days=at // DAY_MS) if on_grid else None
            if day is None or f"{day:%Y-%m}" != month:
                stray += 1
                continue
            found.setdefault(day, []).append(volume)
    checked = {day: valid_volume(values) for day, values in found.items()}
    volumes = {day: v for day, v in sorted(checked.items()) if v is not None}
    return CoinDays(volumes, DAYS - len(found), len(found) - len(volumes), stray)


def text_of(value: Decimal) -> str:
    return format(value.normalize() + 0, "f")


def median_of(volumes: Mapping[date, Decimal], year: int | None = None) -> str | None:
    values = [v for day, v in volumes.items() if year is None or day.year == year]
    return text_of(median(values)) if values else None


def measure(data: Path, commit: str) -> dict[str, Any]:
    manifest = read_manifest(data)
    if set(manifest) != set(NAMES):
        raise DesignCoinError(
            f"the manifest lists {len(manifest)} files, not the {len(NAMES)} of this"
            " measurement: run --stage fetch first"
        )
    days = {coin: coin_days(data, coin, manifest) for coin in COINS}
    coins: dict[str, dict[str, Any]] = {
        coin: {
            "median_daily_usdt_volume": median_of(found.volumes),
            "days_used": len(found.volumes),
            "days_missing": found.missing,
            "days_invalid": found.invalid,
            "stray_rows": found.stray_rows,
            "eligible": len(found.volumes) >= MIN_VALID_DAYS,
        }
        for coin, found in days.items()
    }
    # Rule 6's tie-break figure is shown only for coins that tie.
    seen = Counter(
        c["median_daily_usdt_volume"] for c in coins.values() if c["eligible"]
    )
    ties = {
        coin: median_of(days[coin].volumes, TIE_YEAR)
        for coin, c in coins.items()
        if c["eligible"] and seen[c["median_daily_usdt_volume"]] > 1
    }
    return {
        "report": REPORT,
        "label": LABEL,
        "rule": RULE,
        "owner_answer": OWNER_ANSWER,
        "source": ARCHIVE,
        "fields_read": ["open_time", "quote_volume"],
        "window": [FIRST.isoformat(), LAST.isoformat()],
        "days_in_window": DAYS,
        "minimum_valid_days": MIN_VALID_DAYS,
        "valid_day": " ".join((valid_volume.__doc__ or "").split()),
        "coins": coins,
        "tied_medians_2024": ties,
        "files": len(manifest),
        "manifest_sha256": manifest_sha256(manifest),
        "code_commit": commit,
    }


def to_markdown(report: Mapping[str, Any], digest: str) -> str:
    lines = [
        "# Seventh design coin: median daily USDT volume",
        "",
        f"_{report['label']}_",
        "",
        f"Binance USD-M perpetual, 1d klines, {report['window'][0]} to "
        f"{report['window'][1]} ({report['days_in_window']:,} UTC days). Only the "
        "open time and the quote-volume field were read. Missing and invalid days "
        "are left out, never filled.",
        "",
        "| Coin | Median daily volume (USDT) | Days used | Missing | Invalid | "
        f"Stray rows | At least {report['minimum_valid_days']:,} days |",
        "|---|---:|---:|---:|---:|---:|---|",
    ]
    for coin, c in report["coins"].items():
        volume = c["median_daily_usdt_volume"]
        lines.append(
            f"| {coin} | {'n/a' if volume is None else f'{Decimal(volume):,f}'} | "
            f"{c['days_used']:,} | {c['days_missing']:,} | {c['days_invalid']:,} | "
            f"{c['stray_rows']:,} | {'yes' if c['eligible'] else 'NO: left out'} |"
        )
    lines.append("")
    if report["tied_medians_2024"]:
        lines += ["Tied coins, median over 2024 alone:", ""]
        lines += [
            f"- {coin}: {value}" for coin, value in report["tied_medians_2024"].items()
        ]
        lines.append("")
    lines += [
        f"A valid day: {report['valid_day']}",
        "",
        "This report names no pick; the reviewer applies rule 6 to the table.",
        "",
        f"- Rule: {report['rule']}",
        f"- Data manifest sha256 ({report['files']} files): "
        f"`{report['manifest_sha256']}`",
        f"- Code commit: `{report['code_commit']}`",
        f"- Report json sha256: `{digest}`",
        "",
    ]
    return "\n".join(lines)


def write_report(out: Path, report: Mapping[str, Any]) -> tuple[str, str]:
    """Both files; returns the json's sha256 and the markdown."""
    data = (json.dumps(report, indent=1, sort_keys=True) + "\n").encode()
    digest = hashlib.sha256(data).hexdigest()
    text = to_markdown(report, digest)
    out.mkdir(parents=True, exist_ok=True)
    (out / f"{REPORT}.json").write_bytes(data)
    (out / f"{REPORT}.md").write_bytes(text.encode())
    return digest, text


# ---- the command --------------------------------------------------------------------


def add_command(commands: Any) -> None:
    command = commands.add_parser(
        "design-coin",
        help="Median daily USDT volume of seven coins, 2022-2024 (#516, rule 6)."
        " Reads open time and quote volume only.",
    )
    command.add_argument("--stage", required=True, choices=("fetch", "measure"))
    command.add_argument(
        "--data", type=Path, default=Path("research-data/design-coin-1d")
    )
    command.add_argument(
        "--out", type=Path, default=Path("research-output/design-coin")
    )


def run_command(args: Any) -> int:
    """Exit 0: done; 2: refused. Messages carry no local path."""
    import sys

    from trading_platform_api.research import provenance
    from trading_platform_api.research.crowded_positioning import CrowdedError, http_get

    try:
        commit = provenance.code_commit(
            provenance.run_git(Path(__file__).resolve().parent)
        )
        if args.stage == "fetch":
            started = datetime.now(UTC)
            manifest = download(
                args.data, http_get, lambda text: print(text, flush=True)
            )
            seconds = (datetime.now(UTC) - started).seconds
            print(f"{len(manifest)} files, all match their checksums ({seconds} s)")
            print(f"data manifest sha256 {manifest_sha256(manifest)}")
            return 0
        _, text = write_report(args.out, measure(args.data, commit))
        print(text)
        print(f"wrote {REPORT}.json and {REPORT}.md in the output folder")
        return 0
    except OSError as exc:
        print(f"refused (fail closed): {type(exc).__name__}", file=sys.stderr)
    except (TargetsError, provenance.ProvenanceError, CrowdedError) as exc:
        print(f"refused (fail closed): {exc}", file=sys.stderr)
    return 2
