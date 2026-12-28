"""The practice board that Getting Started starts: factory.board_sim as a process of its own, one at a time."""

import os
import queue
import subprocess
import sys
import tempfile
import threading
from pathlib import Path

KIT = Path(__file__).parent.parent
MINUTES = 20
START_SECONDS = 30
PASSED_ON = ("PATH", "LANG", "LC_ALL", "LC_CTYPE", "TMPDIR")
SAYS = "Simulated board: "


class Practice:
    """It is given no token and no settings, and stops when its input ends: that is, when the board does."""

    def __init__(self, minutes: float = MINUTES) -> None:
        self.minutes = minutes
        self.running: subprocess.Popen[str] | None = None
        self.link = ""
        self.lock = threading.Lock()

    def __call__(self, asked: str, port: int) -> tuple[bool, str]:
        """(whether it was done, the practice board's link or what went wrong). `asked` of "" only looks."""
        with self.lock:
            if asked == "stop":
                self._stop()
            elif self.running and self.running.poll() is not None:
                self._stop()
            if asked == "start" and not self.running:
                return self._start(port)
            return True, self.link

    def _start(self, port: int) -> tuple[bool, str]:
        env = {name: os.environ[name] for name in PASSED_ON if name in os.environ}
        self.running = subprocess.Popen(
            [
                sys.executable,
                "-B",
                "-m",
                "factory.board_sim",
                "--practice",
                "--follow",
                "--no-open",
                "--limits",
                "requests",
            ]
            + ["--port", str(port), "--minutes", str(self.minutes)],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            errors="replace",
            cwd=tempfile.gettempdir(),
            env={**env, "PYTHONPATH": str(KIT)},
        )
        found: queue.Queue[str] = queue.Queue()
        threading.Thread(target=_read, args=(self.running, found), daemon=True).start()
        try:
            said = found.get(timeout=START_SECONDS)
        except queue.Empty:
            said = f"it said nothing for {START_SECONDS} seconds"
        if not said.startswith(SAYS):
            self._stop()
            return False, f"Not done: the practice board didn't start: {said}"
        self.link = said.removeprefix(SAYS)
        return True, self.link

    def _stop(self) -> None:
        if self.running and self.running.stdin:
            self.running.stdin.close()
            try:
                self.running.wait(START_SECONDS)
            except subprocess.TimeoutExpired:
                self.running.kill()
                self.running.wait()
        self.running, self.link = None, ""

    def stop(self) -> None:
        self("stop", 0)


def _read(running: "subprocess.Popen[str]", found: "queue.Queue[str]") -> None:
    """Take all it prints, so that it is never stuck writing, and pass on the link or its last words."""
    last = "it stopped"
    for line in running.stdout or ():
        line = line.strip()
        if line.startswith(SAYS):
            found.put(line)
        last = line or last
    found.put(last)
