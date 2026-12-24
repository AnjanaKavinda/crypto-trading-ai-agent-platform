"""What the read-only measurement commands of #516 share: a report pair with its
sha256, and messages that carry no local path."""

from __future__ import annotations

import hashlib
import json
import sys
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any

from trading_platform_api.research import provenance
from trading_platform_api.research.crowded_positioning import CrowdedError
from trading_platform_api.research.orderflow0_rules import Step0Error
from trading_platform_api.research.signal_targets import TargetsError

Markdown = Callable[[Mapping[str, Any], str], str]


class ReadOnlyError(TargetsError):
    """The report cannot be made honestly: nothing is written."""


def write_pair(
    out: Path, name: str, report: Mapping[str, Any], markdown: Markdown
) -> tuple[str, str]:
    """``<name>.json`` and ``<name>.md``; returns the json's sha256, which the
    markdown also states, and the markdown."""
    data = (json.dumps(report, indent=1, sort_keys=True) + "\n").encode()
    digest = hashlib.sha256(data).hexdigest()
    text = markdown(report, digest)
    out.mkdir(parents=True, exist_ok=True)
    (out / f"{name}.json").write_bytes(data)
    (out / f"{name}.md").write_bytes(text.encode())
    return digest, text


def without_paths(message: str, folders: Sequence[Path | None]) -> str:
    """The message with every given folder replaced, however it is written."""
    spellings = {
        spelling
        for folder in folders
        if folder is not None
        for path in (folder, folder.absolute())
        for text in (str(path), path.as_posix())
        for spelling in (text, text.replace("\\", "\\\\"))
        if spelling not in (".", "")
    }
    for spelling in sorted(spellings, key=len, reverse=True):
        message = message.replace(spelling, "<folder>")
    return message


def guarded(work: Callable[[str], None], folders: Sequence[Path | None]) -> int:
    """Run ``work`` with the clean code commit. Exit 0: done; 2: refused."""
    return guarded_plain(
        lambda: work(provenance.code_commit(provenance.run_git(Path(__file__).parent))),
        folders,
    )


def guarded_plain(work: Callable[[], None], folders: Sequence[Path | None]) -> int:
    """The same for work that checks its own code."""
    try:
        work()
        return 0
    except OSError as exc:
        problem = type(exc).__name__  # its text would name the file's full path
    except (TargetsError, Step0Error, CrowdedError, provenance.ProvenanceError) as exc:
        problem = without_paths(str(exc), folders)
    print(f"refused (fail closed): {problem}", file=sys.stderr)
    return 2
