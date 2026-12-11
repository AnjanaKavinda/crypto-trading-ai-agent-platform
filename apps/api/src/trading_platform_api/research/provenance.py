"""V2 report provenance (#659; 4A of ``owner-answer:V2-design`` on #516, with
``claude-correction:v2-report-commit``).

Every V2 study report records the exact code it ran on and the digest of
every input, and the run stops **before any computation** when that cannot be
stated honestly:

- ``code_commit``: the full 40-hex ``git rev-parse HEAD``;
- ``dirty``: always ``False`` in a report, because a run is refused when a
  tracked file is modified or an untracked file sits under ``apps/api/src``;
- the protocol and strategy sha256, the sha256 of every input file, and the
  trial ledger's sha256 and N.

There is no override flag (4A). A missing git, a detached work tree without a
commit, or an unreadable input file also stops the run.
"""

from __future__ import annotations

import hashlib
import re
import subprocess
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any

COMMIT = re.compile(r"[0-9a-f]{40}")
DIGEST = re.compile(r"[0-9a-f]{64}")
SOURCE_ROOT = "apps/api/src/"
Git = Callable[[Sequence[str]], str]


class ProvenanceError(RuntimeError):
    """The run's code or inputs cannot be stated exactly: nothing is computed."""


def run_git(repo: Path) -> Git:
    def git(arguments: Sequence[str]) -> str:
        try:
            done = subprocess.run(
                ["git", "-C", str(repo), *arguments],
                check=True,
                capture_output=True,
                text=True,
                timeout=30,
            )
        except (OSError, subprocess.SubprocessError) as exc:
            raise ProvenanceError("git is unavailable or failed.") from exc
        return done.stdout

    return git


def code_commit(git: Git) -> str:
    """The checked-out commit, refusing a modified or unclean source tree."""
    commit = git(["rev-parse", "HEAD"]).strip()
    if not COMMIT.fullmatch(commit):
        raise ProvenanceError("The code commit is not a full 40-hex git SHA.")
    status = git(["status", "--porcelain", "--untracked-files=all"])
    for line in status.splitlines():
        if not line.strip():
            continue
        path = line[3:]
        if not line.startswith("??"):
            raise ProvenanceError(f"A tracked file is modified: {path}")
        if path.startswith(SOURCE_ROOT):
            raise ProvenanceError(f"An untracked source file is present: {path}")
    return commit


def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    try:
        with path.open("rb") as handle:
            for block in iter(lambda: handle.read(1 << 20), b""):
                digest.update(block)
    except OSError as exc:
        raise ProvenanceError(f"An input file cannot be read: {path.name}") from exc
    return digest.hexdigest()


def provenance(
    *,
    git: Git,
    protocol_sha256: str,
    strategy_sha256: Mapping[str, str],
    inputs: Mapping[str, Path],
    ledger_sha256: str,
    ledger_n: int,
) -> dict[str, Any]:
    """The ``provenance`` block of a V2 report, computed before the study."""
    for value in (protocol_sha256, ledger_sha256, *strategy_sha256.values()):
        if not DIGEST.fullmatch(value):
            raise ProvenanceError("Digests must be 64-hex sha256 values.")
    if type(ledger_n) is not int or ledger_n < 1:
        raise ProvenanceError("The trial ledger N must be a positive integer.")
    if not inputs:
        raise ProvenanceError("A V2 report must bind at least one input file.")
    return {
        "code_commit": code_commit(git),
        "dirty": False,
        "protocol_sha256": protocol_sha256,
        "strategy_sha256": dict(sorted(strategy_sha256.items())),
        "inputs": {name: file_sha256(path) for name, path in sorted(inputs.items())},
        "ledger_sha256": ledger_sha256,
        "ledger_n": ledger_n,
    }


def _digest_map(value: object, name: str) -> None:
    if not isinstance(value, Mapping) or not value:
        raise ProvenanceError(f"The report's {name} digests are missing.")
    for key, digest in value.items():
        if type(key) is not str or type(digest) is not str:
            raise ProvenanceError(f"The report's {name} digests are malformed.")
        if not DIGEST.fullmatch(digest):
            raise ProvenanceError(f"The report's {name} digests are malformed.")


def check_report_provenance(report: Mapping[str, Any]) -> None:
    """Import rule for V2 reports: every provenance field present and
    well-formed (a valid commit, a clean tree, the protocol, strategy, input
    and ledger digests and N), or refuse."""
    block = report.get("provenance")
    if not isinstance(block, Mapping):
        raise ProvenanceError("The report has no provenance block.")
    commit = block.get("code_commit")
    if type(commit) is not str or not COMMIT.fullmatch(commit):
        raise ProvenanceError("The report records no valid code commit.")
    if block.get("dirty") is not False:
        raise ProvenanceError("The report was produced from a modified tree.")
    for name in ("protocol_sha256", "ledger_sha256"):
        value = block.get(name)
        if type(value) is not str or not DIGEST.fullmatch(value):
            raise ProvenanceError(f"The report's {name} is missing or malformed.")
    _digest_map(block.get("strategy_sha256"), "strategy")
    _digest_map(block.get("inputs"), "input file")
    count = block.get("ledger_n")
    if type(count) is not int or count < 1:
        raise ProvenanceError("The report's ledger_n is missing or invalid.")
