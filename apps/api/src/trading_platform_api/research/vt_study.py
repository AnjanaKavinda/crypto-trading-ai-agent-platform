"""F-VT study (#679): the ``validate`` stage (check (a)).

``futures-vt-trend-v1`` as approved (``claude-note:F-VT-final`` on #516, with
``owner-answer:F-VT``, ``owner-answer:F-VT-risk`` and
``owner-answer:F-VT-holdout-data``). The holdout (2020-03-01 -> 2020-12-31)
locks only once this check passes and the operator posts the outcome on #516.

``validate`` computes no return and reads no strategy code. For BTCUSDT and
ETHUSDT it confirms, from two separate folders (#671: each has its own
funding file):

- ``daily`` (1d klines from 2019-12-01; signals and warm-up): the file passes
  the E11b validation, its first candle opens on or before 2019-12-07 (85
  daily closes before 2020-03-01, as an 84-day return needs), and it covers
  every day of the holdout. Its funding file is not used.
- ``hourly`` (1h klines, 1h mark and funding from 2019-12-24): every file
  passes the E11b validation and covers 2020-03-01 -> 2020-12-31, and the 1h
  mark has **no gap** in that range, whether or not a coin would be held.

Any failure stops with every reason found (fail closed) and writes nothing.
On success it writes ``futures-vt-trend-v1-validate.json``, bound to the code
commit (clean tree, V2 4A) and the SHA256 of every file it checked. The
holdout stage (built next) refuses to claim H unless that record passed for
the same file digests.
"""

from __future__ import annotations

import json
import os
from collections.abc import Mapping
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from trading_platform_api.research.futures_data import HOUR_MS
from trading_platform_api.research.intraday_futures import (
    FileCheck,
    check_file,
    funding_path,
    kline_path,
    stream_rows,
)
from trading_platform_api.research.provenance import (
    Git,
    ProvenanceError,
    code_commit,
    file_sha256,
    run_git,
)
from trading_platform_api.research.report import StudyError

PROTOCOL_ID = "futures-vt-trend-v1"
VALIDATE_NAME = f"{PROTOCOL_ID}-validate.json"
SYMBOLS = ("BTCUSDT", "ETHUSDT")
DAY_MS = 24 * HOUR_MS
# Check (a) as approved: the warm-up and the holdout range.
WARMUP_FIRST_CANDLE_LATEST = "2019-12-07"
HOLDOUT_START = "2020-03-01"
HOLDOUT_END_EXCLUSIVE = "2021-01-01"
LABEL = "RESEARCH_VALIDATION_ONLY - NO RESULT COMPUTED - NO TRADING AUTHORITY"


def ms(day: str) -> int:
    return int(datetime.fromisoformat(day).replace(tzinfo=UTC).timestamp() * 1000)


def iso(milliseconds: int) -> str:
    return (
        datetime.fromtimestamp(milliseconds / 1000, UTC)
        .isoformat()
        .replace("+00:00", "Z")
    )


def input_paths(daily: Path, hourly: Path, symbol: str) -> dict[str, Path]:
    """Every file F-VT reads for one coin; the ``daily`` funding is not one."""
    return {
        f"daily/{symbol}/klines_1d": kline_path(daily, symbol, "klines", "1d"),
        f"hourly/{symbol}/klines_1h": kline_path(hourly, symbol, "klines", "1h"),
        f"hourly/{symbol}/mark_1h": kline_path(hourly, symbol, "mark", "1h"),
        f"hourly/{symbol}/funding": funding_path(hourly, symbol),
    }


def _mark_gaps(path: Path, check: FileCheck, start: int, end: int) -> list[int]:
    """Every missing 1h mark open in [start, end)."""
    present = {
        int(row[0])
        for row in stream_rows(path, check.sha256, end)
        if int(row[0]) >= start
    }
    return [at for at in range(start, end, HOUR_MS) if at not in present]


def _coin(
    daily: Path, hourly: Path, symbol: str
) -> tuple[dict[str, FileCheck], list[str]]:
    problems: list[str] = []
    try:
        paths = input_paths(daily, hourly, symbol)
    except StudyError as exc:  # no or several hourly funding files
        return {}, [f"{symbol} hourly: {exc}"]
    hours = paths[f"hourly/{symbol}/funding"].stem.rsplit("_", 1)[1]
    checks: dict[str, FileCheck] = {}
    for name, path in paths.items():
        dataset, _, interval = name.rsplit("/", 1)[1].partition("_")
        try:
            checks[name] = check_file(path, symbol, dataset, interval or "1h", hours)
        except (StudyError, ValueError, OSError, IndexError) as exc:
            problems.append(f"{name}: {exc}")
    start, end = ms(HOLDOUT_START), ms(HOLDOUT_END_EXCLUSIVE)
    one_d = checks.get(f"daily/{symbol}/klines_1d")
    if one_d is not None:
        if one_d.first_ms > ms(WARMUP_FIRST_CANDLE_LATEST):
            problems.append(
                f"daily/{symbol}/klines_1d: first candle {iso(one_d.first_ms)} is "
                f"after {WARMUP_FIRST_CANDLE_LATEST} (the warm-up needs 85 daily "
                f"closes before {HOLDOUT_START})"
            )
        if one_d.last_ms < end - DAY_MS:
            problems.append(
                f"daily/{symbol}/klines_1d: ends {iso(one_d.last_ms)}, before the "
                "last holdout day"
            )
    step = int(hours.removesuffix("h")) * HOUR_MS
    for name, last_needed in (
        ("klines_1h", end - HOUR_MS),
        ("mark_1h", end - HOUR_MS),
        ("funding", end - step),
    ):
        check = checks.get(f"hourly/{symbol}/{name}")
        if check is None:
            continue
        if check.first_ms > start or check.last_ms < last_needed:
            problems.append(
                f"hourly/{symbol}/{name}: covers {iso(check.first_ms)} to "
                f"{iso(check.last_ms)}, not {HOLDOUT_START} to the end of "
                "2020-12-31"
            )
    mark = checks.get(f"hourly/{symbol}/mark_1h")
    if mark is not None:
        gaps = _mark_gaps(paths[f"hourly/{symbol}/mark_1h"], mark, start, end)
        if gaps:
            problems.append(
                f"hourly/{symbol}/mark_1h: {len(gaps)} missing 1h mark candle(s) "
                f"in the holdout, first {iso(gaps[0])} (no mark gap is allowed)"
            )
    return checks, problems


def _repo(repo: Path) -> Path:
    """The check must run this checkout's code, not an installed copy."""
    here = Path(__file__).resolve()
    root = repo.resolve()
    if root not in here.parents:
        raise ProvenanceError(
            "The study module is not running from the given repository checkout;"
            " run it from an editable install of that checkout."
        )
    return root


def run_validate(
    daily: Path,
    hourly: Path,
    out: Path,
    *,
    repo: Path,
    git: Git | None = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Check (a): validate every F-VT input; write the record or raise."""
    commit = code_commit(git or run_git(_repo(repo)))
    problems: list[str] = []
    for name, folder in (("daily", daily), ("hourly", hourly)):
        if not (folder / "um-futures").is_dir():
            problems.append(f"the {name} folder {folder / 'um-futures'} is missing")
    if problems:
        raise StudyError(
            "F-VT validate failed (nothing written): " + "; ".join(problems)
        )
    checks: dict[str, FileCheck] = {}
    for symbol in SYMBOLS:
        found, issues = _coin(daily, hourly, symbol)
        checks |= found
        problems += issues
    if problems:
        raise StudyError(
            "F-VT validate failed (nothing written): " + "; ".join(problems)
        )
    inputs: dict[str, str] = {}
    for symbol in SYMBOLS:
        for name, path in input_paths(daily, hourly, symbol).items():
            sha = file_sha256(path)
            if sha != checks[name].sha256:
                raise StudyError(f"{name}: changed during validation")
            inputs[name] = sha
    record = {
        "label": LABEL,
        "report_type": "FUTURES_VT_VALIDATE",
        "protocol_id": PROTOCOL_ID,
        "status": "PASS",
        "check": "claude-note:F-VT-final check (a)",
        "code_commit": commit,
        "validated_at": (now or datetime.now(UTC)).astimezone(UTC).isoformat(),
        "warmup_first_candle_latest": WARMUP_FIRST_CANDLE_LATEST,
        "holdout": {"start": HOLDOUT_START, "end_exclusive": HOLDOUT_END_EXCLUSIVE},
        "inputs": dict(sorted(inputs.items())),
        "files": {
            name: {
                "file": check.path,
                "first": iso(check.first_ms),
                "last": iso(check.last_ms),
                "rows": check.rows,
                "accepted_events": list(check.events),
            }
            for name, check in sorted(checks.items())
        },
        "returns_computed": False,
    }
    out.mkdir(parents=True, exist_ok=True)
    path = out / VALIDATE_NAME
    with path.open("w", encoding="utf-8", newline="\n") as handle:
        handle.write(json.dumps(record, sort_keys=True, indent=2) + "\n")
        handle.flush()
        os.fsync(handle.fileno())
    return record


def require_validated(out: Path, daily: Path, hourly: Path) -> Mapping[str, Any]:
    """For the holdout: a passing validate record for exactly these files."""
    path = out / VALIDATE_NAME
    try:
        record = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise StudyError(
            f"No F-VT validate record at {path}: run --stage validate first "
            "(check (a)); the holdout is not claimed."
        ) from None
    except ValueError:
        raise StudyError(f"{path} is unreadable; the holdout is not claimed.") from None
    if (
        not isinstance(record, dict)
        or record.get("status") != "PASS"
        or record.get("protocol_id") != PROTOCOL_ID
        or not isinstance(record.get("inputs"), dict)
    ):
        raise StudyError(f"{path} is not a passing F-VT validate record.")
    current = {
        name: file_sha256(item)
        for symbol in SYMBOLS
        for name, item in input_paths(daily, hourly, symbol).items()
    }
    changed = sorted(
        name
        for name in current.keys() | record["inputs"].keys()
        if current.get(name) != record["inputs"].get(name)
    )
    if changed:
        raise StudyError(
            "Input files changed after the passing validate record ("
            + ", ".join(changed)
            + "); run --stage validate again. The holdout is not claimed."
        )
    return record
