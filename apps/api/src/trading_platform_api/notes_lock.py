"""A lock for the owner's notes that also holds between two processes (#516,
``telegram-answers-v1``, section 7).

The operating system holds it on the file ``notes.lock`` beside the notes, and lets it go
by itself when a process dies. ``works`` shows it with a second real process on the very
folder that is used: only then may answers from the phone be saved. Standard library
only; nothing but the lock's own file is opened.
"""

from __future__ import annotations

import subprocess
import sys
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

try:
    import fcntl
except ImportError:  # Windows itself; the API runs in a Linux container
    fcntl = None  # type: ignore[assignment]

LOCK_FILE = "notes.lock"  # the nightly backup leaves out *.lock
WAIT_SECONDS = 10.0
CHILD_SECONDS = 20.0
_THREADS = threading.Lock()  # one writer at a time in this process
_HOLD = """
import fcntl, sys
with open(sys.argv[1], "ab") as handle:
    fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
    print("held", flush=True)
    sys.stdin.read()
"""


class Busy(OSError):
    """Another process kept the lock for too long. Nothing was written."""


@contextmanager
def alone(place: Path, wait: float = WAIT_SECONDS) -> Iterator[None]:
    """Reading and adding by one writer at a time. Where the folder cannot be locked by
    the operating system, it holds inside this process only, as before; ``works`` is
    false there, and no second channel is let in."""
    with _THREADS:
        if fcntl is None:
            yield
            return
        with (place / LOCK_FILE).open("ab") as handle:
            until = time.monotonic() + wait
            while True:
                try:
                    fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
                except BlockingIOError:
                    if time.monotonic() >= until:
                        raise Busy("the notes are in use") from None
                    time.sleep(0.02)
                except OSError:
                    break  # this folder knows no such lock
                else:
                    break
            yield  # closing the file lets the lock go


def works(place: Path) -> bool:
    """Whether a second process is kept out while a first one holds the lock, and let in
    once the first one was killed."""
    if fcntl is None:
        return False
    path = place / LOCK_FILE
    with _THREADS:
        try:
            child = subprocess.Popen(  # noqa: S603 - this program's own words
                [sys.executable, "-I", "-c", _HOLD, str(path)],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
            )
        except OSError:
            return False
        timer = threading.Timer(CHILD_SECONDS, child.kill)
        timer.start()
        try:
            assert child.stdout is not None
            if child.stdout.readline().strip() != b"held":
                return False
            with path.open("ab") as handle:
                try:
                    fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
                except BlockingIOError:
                    pass
                else:
                    return False  # two holders at the same time
                child.kill()
                child.wait()
                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
                return True
        except OSError:
            return False
        finally:
            timer.cancel()
            child.kill()
            child.communicate()


if __name__ == "__main__":
    print("LOCK WORKS" if works(Path(sys.argv[1])) else "LOCK DOES NOT WORK")
