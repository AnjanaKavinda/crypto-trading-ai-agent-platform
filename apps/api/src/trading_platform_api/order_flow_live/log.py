"""The live program's own files: a log that only grows, and two small files replaced
whole (its heartbeat and its saved state).

``live/YYYY-MM-DD.jsonl`` (UTC day of writing), one JSON line a fact, never changed or
deleted. A line cut short by a crash is closed with a line end on the next start; it
stays in the file and readers count it as broken instead of guessing.
"""

from __future__ import annotations

import json
import os
from collections.abc import Callable, Iterator, Mapping
from datetime import UTC, date, datetime
from hashlib import sha256
from pathlib import Path
from typing import Any

LIVE, HEALTH = "live", "health.json"


class StateUnreadable(ValueError):
    """The saved state is not whole. The program starts without one and says so."""


def day_of(moment: int) -> str:
    return datetime.fromtimestamp(moment / 1000, UTC).date().isoformat()


def run_name(mode: str, first: date) -> str:
    """One run. A rehearsal that starts its days again is another one."""
    return f"{mode} {first.isoformat()}"


class LiveLog:
    """One writer. ``now``: the corrected time in ms."""

    def __init__(self, root: Path, now: Callable[[], int]) -> None:
        self.run: str | None = None  # its name, on every line
        self.folder = root / LIVE
        self.now = now
        self.folder.mkdir(parents=True, exist_ok=True)
        for path in self.folder.glob("*.jsonl"):
            data = path.read_bytes()
            if data and not data.endswith(b"\n"):
                self._add(path, b"\n")

    def write(self, kind: str, **fields: Any) -> int:
        """One line, on the disk when this returns. Returns the time after that."""
        moment = self.now()
        line = {"kind": kind, "written_at": moment, "run": self.run, **fields}
        text = json.dumps(line, sort_keys=True, separators=(",", ":"), allow_nan=False)
        self._add(self.folder / f"{day_of(moment)}.jsonl", text.encode() + b"\n")
        return self.now()

    @staticmethod
    def _add(path: Path, data: bytes) -> None:
        with path.open("ab", buffering=0) as handle:
            size = handle.seek(0, os.SEEK_END)
            try:
                if handle.write(data) != len(data):
                    raise OSError("only a part of the line was written")
                os.fsync(handle.fileno())
            except OSError:
                handle.truncate(size)  # this line only: nothing kept is touched
                raise

    def health(self, body: Mapping[str, Any]) -> None:
        replace(self.folder / HEALTH, json.dumps(body, sort_keys=True))

    def save_state(self, coin: str, run: str, state: str) -> None:
        body = {"run": run, "sha256": sha256(state.encode()).hexdigest()}
        path = self.folder / f"state-{coin}.json"
        replace(path, json.dumps(body | {"state": state}))

    def load_state(self, coin: str, run: str) -> str | None:
        """This run's last state; None if there is none. Nothing of another run (the
        rehearsal, say) is ever carried into this one."""
        path = self.folder / f"state-{coin}.json"
        if not path.exists():
            return None
        try:
            body = json.loads(path.read_text("utf-8"))
            if body["run"] != run:
                return None
            state = body["state"]
            if sha256(state.encode()).hexdigest() != body["sha256"]:
                raise ValueError("changed")
        except (OSError, ValueError, LookupError, TypeError, AttributeError) as exc:
            raise StateUnreadable(type(exc).__name__) from exc
        return str(state)


def replace(path: Path, text: str) -> None:
    temporary = path.with_name(path.name + ".tmp")
    with temporary.open("w", encoding="utf-8", newline="\n") as handle:
        handle.write(text)
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(temporary, path)


def read_lines(path: Path) -> Iterator[dict[str, Any] | None]:
    """Every line of one day; None for one that does not read. The last line may still
    be being written: without its line end it is left out."""
    data = path.read_bytes()
    for raw in data[: data.rfind(b"\n") + 1].splitlines():
        if not raw.strip():
            continue
        try:
            line = json.loads(raw)
        except ValueError:
            line = None
        yield line if isinstance(line, dict) and "kind" in line else None
