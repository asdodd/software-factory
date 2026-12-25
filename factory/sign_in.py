"""Whether the agent's program is signed out, learnt from its own runs: nothing asks how an account is signed in.

While it is, one run at a time tries again, and no try counts as a failed run.
"""

import json
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from factory.store import sign_in_try, signed_out_path, write_atomic

RETRY_SECONDS = 300
PROVEN_SECONDS = 120


def read(state_dir: str | Path) -> dict:
    try:
        return json.loads(signed_out_path(state_dir).read_text())
    except (FileNotFoundError, ValueError):
        return {}


def _write(state_dir: str | Path, program: str, at: float) -> None:
    mark = {"program": program, "at": at, "retry_at": time.time() + RETRY_SECONDS}
    write_atomic(signed_out_path(state_dir), json.dumps(mark))


def _works(state_dir: str | Path, started: float) -> None:
    """A run that began before the sign-out was seen says nothing about now."""
    mark = read(state_dir)
    if mark and started >= mark["at"]:
        signed_out_path(state_dir).unlink(missing_ok=True)


def seen(state_dir: str | Path, program: str, started: float, ok: bool, signed_out: bool) -> None:
    """Take in how a run ended. One that failed for another reason leaves the answer as it was."""
    if signed_out:
        _write(state_dir, Path(program).name, time.time())
    elif ok:
        _works(state_dir, started)
    else:
        mark = read(state_dir)
        if mark and started >= mark["at"]:
            _write(state_dir, mark["program"], mark["at"])


@contextmanager
def proving(state_dir: str | Path, started: float) -> Iterator[None]:
    """A signed-out program ends at once, so a run still going after a while is signed in and frees the others."""
    timer = threading.Timer(PROVEN_SECONDS, _works, (state_dir, started))
    timer.daemon = True
    timer.start()
    try:
        yield
    finally:
        timer.cancel()


@contextmanager
def attempt(state_dir: str | Path) -> Iterator[bool]:
    """Whether a run may start now. While signed out, one holds the only try until the block ends."""
    if not read(state_dir):
        yield True
        return
    with sign_in_try(state_dir) as mine:
        yield mine and time.time() >= read(state_dir).get("retry_at", 0)
