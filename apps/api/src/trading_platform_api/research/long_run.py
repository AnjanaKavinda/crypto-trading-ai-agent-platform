"""A run of several days on the owner's PC, kept out of everyone's way (#516).

- **The code is the one meant.** The run is told its checkout and commit, and
  refuses when Python has imported the package from anywhere else.
- **One at a time.** The operating system holds the lock, so a crash or a power
  cut frees it by itself.
- **Low priority,** so that other programs always go first.
- **A stop on request** through a file, beside Ctrl+C.
"""

from __future__ import annotations

import os
import re
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from trading_platform_api.research.provenance import code_commit, run_git
from trading_platform_api.research.read_only_report import ReadOnlyError

PACKAGE = "trading_platform_api"
SOURCE = Path("apps/api/src") / PACKAGE


class StopRequested(Exception):
    """The operator asked for a stop: nothing is wrong."""


def imported_from() -> set[Path]:
    """The folders that every loaded module of the package came from."""
    found = set()
    for name, module in list(sys.modules.items()):
        if name != PACKAGE and not name.startswith(f"{PACKAGE}."):
            continue
        file = getattr(module, "__file__", None)
        if file:
            parts = Path(file).resolve()
            depth = name.count(".") + (parts.name == "__init__.py")
            found.add(parts.parents[max(depth - 1, 0)] if depth else parts.parent)
    return found


def check_code(checkout: Path, commit: str) -> str:
    """The imported code is ``checkout``'s, clean, and at ``commit``."""
    if not re.fullmatch(r"[0-9a-f]{40}", commit):
        raise ReadOnlyError("WRONG_CODE: --commit needs the full 40-character commit")
    wanted = (checkout / SOURCE).resolve()
    if imported_from() != {wanted}:
        raise ReadOnlyError(
            "WRONG_CODE: Python imported the package from another folder than"
            " --checkout. Set PYTHONPATH to that checkout's apps/api/src, as in the"
            " operator's command"
        )
    git = run_git(checkout)
    top = Path(git(["rev-parse", "--show-toplevel"]).strip()).resolve()
    if top != checkout.resolve():
        raise ReadOnlyError("WRONG_CODE: --checkout is not the top of a checkout")
    found = code_commit(git)
    if found != commit:
        raise ReadOnlyError(f"WRONG_CODE: the checkout is at {found}, not {commit}")
    return found


@contextmanager
def only_one(path: Path) -> Iterator[None]:
    """Hold ``path`` for this process alone. The file stays; the lock does not
    outlive the process, however it ends."""
    path.parent.mkdir(parents=True, exist_ok=True)
    handle = os.open(path, os.O_RDWR | os.O_CREAT)
    try:
        try:
            if sys.platform == "win32":
                import msvcrt

                msvcrt.locking(handle, msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            raise ReadOnlyError("ALREADY_RUNNING: another run holds the lock") from None
        yield
    finally:
        os.close(handle)  # frees the lock too


def is_running(path: Path) -> bool:
    """Whether another process holds the lock."""
    try:
        with only_one(path):
            return False
    except ReadOnlyError:
        return True


def low_priority() -> str:
    """Other programs go first. Returns what was set, for the operator.

    Below normal, not idle: an idle process gets almost no time while anything else
    is busy, which would also distort the two timed coin-days."""
    if sys.platform == "win32":
        import ctypes
        from ctypes import wintypes

        below_normal_priority_class = 0x4000
        kernel = ctypes.WinDLL("kernel32")
        kernel.GetCurrentProcess.restype = wintypes.HANDLE
        kernel.SetPriorityClass.argtypes = [wintypes.HANDLE, wintypes.DWORD]
        kernel.GetPriorityClass.argtypes = [wintypes.HANDLE]
        kernel.GetPriorityClass.restype = wintypes.DWORD
        process = kernel.GetCurrentProcess()
        kernel.SetPriorityClass(process, below_normal_priority_class)
        # Read back, so that what is printed is what holds.
        now = kernel.GetPriorityClass(process)
        return "below normal" if now == below_normal_priority_class else f"{now:#x}"
    try:
        return f"nice {os.nice(10)}"
    except OSError:
        return "unchanged"


def write_whole(path: Path, data: bytes) -> None:
    """On disk whole or not at all, also across a power cut."""
    path.parent.mkdir(parents=True, exist_ok=True)
    part = path.with_name(path.name + ".part")
    with part.open("wb") as handle:
        handle.write(data)
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(part, path)
