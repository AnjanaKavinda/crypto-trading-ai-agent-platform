"""The global trial ledger (#659; 3A of ``owner-answer:V2-design`` on #516).

``research/data/trial-ledger.jsonl`` holds one canonical JSON line per
candidate per study run, append-only and hash-chained (``prev_sha256`` is the
sha256 of the previous line; the first is 64 zeros). It is changed only by a
pull request.

**N** is the number of distinct strategy versions (strategy id + version) on
rows with ``counts_toward_n``: every version for which any result has ever
been computed, failures included. The same version on other data (C9, C2 on
PAXG, R1 on XAUUSDT) is a row that does not count again; benchmarks are not
trials. A V2 runner loads the ledger, fails closed if the chain or any line
is broken or if N is below the figure its pre-registration states, and binds
the ledger's sha256 and N into its report.

Facts with no full record on #516 (a report digest held only in the owner's
verdict store, a commit recorded only as a short hash) are ``null``, never
guessed.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Sequence
from dataclasses import asdict, dataclass, fields
from pathlib import Path
from typing import Any

LEDGER_PATH = Path(__file__).with_name("data") / "trial-ledger.jsonl"
GENESIS = "0" * 64
_DIGEST = re.compile(r"[0-9a-f]{64}")
_COMMIT = re.compile(r"[0-9a-f]{40}")
_DATE = re.compile(r"\d{4}-\d{2}-\d{2}")
_SOURCE = re.compile(
    r"https://github\.com/AnjanaKavinda/crypto-trading-ai-agent-platform/"
    r"issues/\d+#issuecomment-\d+"
)
MARKETS = ("spot", "usdm")


class LedgerError(ValueError):
    """The trial ledger is broken or does not support the run: fail closed."""


@dataclass(frozen=True, slots=True)
class TrialRow:
    seq: int
    prev_sha256: str
    study_id: str
    protocol_id: str
    protocol_version: str
    candidate: str
    strategy_id: str
    strategy_version: str
    strategy_sha256: str | None
    market: str
    timeframe: str
    data_set: str
    run_date: str
    verdict: str | None
    report_sha256: str | None
    code_commit: str | None
    counts_toward_n: bool
    source: str
    note: str = ""

    def __post_init__(self) -> None:
        if type(self.seq) is not int or self.seq < 1:
            raise LedgerError("seq must be a positive integer.")
        if not _DIGEST.fullmatch(self.prev_sha256):
            raise LedgerError("prev_sha256 must be a sha256.")
        for name in (
            "study_id",
            "protocol_id",
            "protocol_version",
            "candidate",
            "strategy_id",
            "strategy_version",
            "timeframe",
            "data_set",
        ):
            value = getattr(self, name)
            if type(value) is not str or not value.strip() or len(value) > 128:
                raise LedgerError(f"{name} must be bounded non-empty text.")
        for name in ("strategy_sha256", "report_sha256"):
            value = getattr(self, name)
            if value is not None and not _DIGEST.fullmatch(value):
                raise LedgerError(f"{name} must be a full sha256 or null.")
        if self.code_commit is not None and not _COMMIT.fullmatch(self.code_commit):
            raise LedgerError("code_commit must be a full 40-hex SHA or null.")
        if self.market not in MARKETS:
            raise LedgerError("Unknown market.")
        if not _DATE.fullmatch(self.run_date):
            raise LedgerError("run_date must be YYYY-MM-DD.")
        if self.verdict is not None and not re.fullmatch(r"[A-Z_]{2,40}", self.verdict):
            raise LedgerError("verdict must be a status code or null.")
        if type(self.counts_toward_n) is not bool:
            raise LedgerError("counts_toward_n must be true or false.")
        if not _SOURCE.fullmatch(self.source):
            raise LedgerError("source must link the GitHub comment the row comes from.")
        if type(self.note) is not str or len(self.note) > 300:
            raise LedgerError("note must be text of at most 300 characters.")

    def line(self) -> str:
        return json.dumps(
            asdict(self), sort_keys=True, separators=(",", ":"), ensure_ascii=True
        )

    @property
    def version_key(self) -> tuple[str, str]:
        return (self.strategy_id, self.strategy_version)


def line_sha256(line: str) -> str:
    return hashlib.sha256(line.encode("ascii")).hexdigest()


def parse(text: str) -> list[TrialRow]:
    """Every row, checking canonical form, sequence and hash chain."""
    rows: list[TrialRow] = []
    previous = GENESIS
    names = {f.name for f in fields(TrialRow)}
    if text and not text.endswith("\n"):
        raise LedgerError("The ledger must end with a newline.")
    for number, line in enumerate(text.splitlines(), start=1):
        try:
            raw = json.loads(line)
        except json.JSONDecodeError as exc:
            raise LedgerError(f"Line {number} is not JSON.") from exc
        if type(raw) is not dict or set(raw) != names:
            raise LedgerError(f"Line {number} does not have the ledger fields.")
        row = TrialRow(**raw)
        if row.line() != line:
            raise LedgerError(f"Line {number} is not in canonical form.")
        if row.seq != number:
            raise LedgerError(f"Line {number} is out of sequence.")
        if row.prev_sha256 != previous:
            raise LedgerError(f"The hash chain is broken at line {number}.")
        previous = line_sha256(line)
        rows.append(row)
    if not rows:
        raise LedgerError("The trial ledger is empty.")
    return rows


def trial_count(rows: Sequence[TrialRow]) -> int:
    """N: distinct strategy versions with a result that counts."""
    return len({row.version_key for row in rows if row.counts_toward_n})


def load(path: Path = LEDGER_PATH) -> tuple[list[TrialRow], str]:
    """The rows and the ledger file's sha256 (bound into V2 reports)."""
    try:
        data = path.read_bytes()
    except OSError as exc:
        raise LedgerError("The trial ledger cannot be read.") from exc
    try:
        text = data.decode("ascii")
    except UnicodeDecodeError as exc:
        raise LedgerError("The trial ledger must be ASCII.") from exc
    return parse(text), hashlib.sha256(data).hexdigest()


def require(path: Path, expected_n: int) -> dict[str, Any]:
    """For a V2 runner: the ledger binding, or fail closed if N is below the
    pre-registered figure."""
    rows, digest = load(path)
    count = trial_count(rows)
    if count < expected_n:
        raise LedgerError(
            f"The trial ledger counts {count} strategy versions; the "
            f"pre-registration expects at least {expected_n}."
        )
    return {"ledger_sha256": digest, "ledger_n": count, "ledger_rows": len(rows)}


def next_row(rows: Sequence[TrialRow], **values: Any) -> TrialRow:
    """The row that would be appended next (for a pull request)."""
    previous = line_sha256(rows[-1].line()) if rows else GENESIS
    return TrialRow(seq=len(rows) + 1, prev_sha256=previous, **values)


def render(rows: Sequence[TrialRow]) -> str:
    return "".join(row.line() + "\n" for row in rows)
