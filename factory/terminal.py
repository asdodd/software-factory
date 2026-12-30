"""A terminal inside the board's page, on the conversation of one agent's session.

The page names only a ticket, the check of operations or the setup conversation. The command is the agent
program's own resume command for that session, run in a pseudo terminal, so there is no shell behind it: when
the program ends, the terminal ends. One terminal or agent run drives a session at a time, as with
factory.attach, whose take-over this shares.
"""

import base64
import fcntl
import os
import select
import shlex
import signal
import struct
import subprocess
import sys
import termios
import threading
import time
from collections.abc import Callable, Generator
from contextlib import suppress
from dataclasses import dataclass, field
from pathlib import Path
from typing import IO, Any

from factory import attach, env_keys, ops, recurring, services, setup_chat
from factory.agent import DEFAULT_AGENT, told_guard
from factory.config import load_config
from factory.driver import awake, person_drives, take_hold
from factory.hook import FACTORY_RUN
from factory.lifecycle import Launcher
from factory.merge_rules import deny
from factory.store import environment_keys_dir, read_halt, read_record
from factory.tracker import KEY
from factory.version import KIT

KEPT_BYTES = 1_000_000
CHUNK = 65536
BEAT_SECONDS = 3
LEFT_SECONDS = 10
END_SECONDS = 3
STOP_SECONDS = 180
SETUPS = {f"{setup_chat.PREFIX}{topic}": topic for topic in setup_chat.TOPICS}
"""The conversations of Set Up With Agent, by their keys."""
WRITE_SECONDS = 5
MOST_CELLS = 500
ON_TTY = "import os,sys; os.login_tty(0); os.execvp(sys.argv[1], sys.argv[1:])"
SHELL_KEYS = (b"!", b"\x1b[Z")
"""Left out of what is typed into a session with narrow limits: "!" starts Claude Code's own shell mode, and
Shift+Tab changes its permission mode. It has no setting that turns either off."""


class Refused(Exception):
    pass


@dataclass
class Subject:
    """What a terminal would open."""

    key: str
    command: list[str]
    cwd: Path
    repos: list[str]
    narrow: bool
    running: bool


def interactive(parts: list[str], values: dict[str, str]) -> list[str] | None:
    """A run's command as the person's own session: the same limits, without the prompt and the JSON answer.
    None for a program whose command is not of this shape."""
    at = parts.index("{prompt}") if "{prompt}" in parts else 0
    if not at or parts[at - 1] != "-p":
        return None
    parts = parts[: at - 1] + parts[at + 1 :]
    if "--output-format" in parts[:-1]:
        at = parts.index("--output-format")
        del parts[at : at + 2]
    parts = ["--resume" if part == "--session-id" else part for part in parts]
    if not any("{session}" in part for part in parts):
        return None
    for name, value in values.items():
        parts = [part.replace(f"{{{name}}}", value) for part in parts]
    return parts


@dataclass
class Live:
    subject: Subject
    proc: subprocess.Popen
    master: int
    hold: IO[str]
    offer: bool
    """Whether closing it offers to hand the session back to the factory."""
    output: bytearray = field(default_factory=bytearray)
    dropped: int = 0
    ended: str = ""
    readers: int = 0
    reader: int = 0
    left: float = field(default_factory=time.monotonic)
    changed: threading.Condition = field(default_factory=threading.Condition)
    over: threading.Event = field(default_factory=threading.Event)
    thread: threading.Thread | None = None

    def end(self, why: str) -> None:
        with self.changed:
            self.ended = self.ended or why
            self.changed.notify_all()
        self.over.set()
        if self.thread and self.thread is not threading.current_thread():
            self.thread.join()

    def keep(self, data: bytes) -> None:
        with self.changed:
            self.output += data
            if len(self.output) > KEPT_BYTES:
                cut = len(self.output) - KEPT_BYTES
                del self.output[:cut]
                self.dropped += cut
            self.changed.notify_all()

    def _signal(self, sig: int) -> None:
        with suppress(ProcessLookupError, PermissionError):
            os.killpg(self.proc.pid, sig)

    def shut(self) -> None:
        """End the program and give the session up. What it still prints is read, and its terminal closed before the
        last wait: a program can't end while its terminal holds output that nobody reads."""
        self._signal(signal.SIGHUP)
        until = time.monotonic() + END_SECONDS
        while self.proc.poll() is None and time.monotonic() < until:
            try:
                data = os.read(self.master, CHUNK)
            except OSError:
                data = b""
            if data:
                self.keep(data)
            else:
                time.sleep(0.02)
        self._signal(signal.SIGKILL)
        if self.proc.poll() is None:
            self.proc.kill()
        os.close(self.master)
        self.proc.wait()
        self.hold.close()


class Terminals:
    def __init__(self, config: str, supervisor: Callable[..., int]):
        self.config, self.supervisor = config, supervisor
        self.live: dict[str, Live] = {}
        self.closing: dict[str, Live] = {}
        """The last one closed of each key. A program may take END_SECONDS to end, and holds its session until then."""
        self.lock = threading.Lock()

    def _cfg(self) -> tuple[dict, Path, Path]:
        cfg = load_config(self.config)
        sup = cfg["supervisor"]
        return cfg, KIT / sup["state_dir"], KIT / sup["control_dir"]

    def _subject(self, key: str) -> Subject:
        cfg, state, control = self._cfg()
        if not cfg["supervisor"]["terminal"]:
            raise Refused("The terminal is turned off in Settings.")
        agent = {**DEFAULT_AGENT, **cfg.get("agent", {})}
        root = (KIT / agent["tickets_dir"]).resolve().parent
        if key == ops.KEY:
            talk = ops.read(state)
            session = talk and (talk["session"] or talk.get("begun", ""))
            values = {
                "session": session or "",
                "key": key,
                "tool": f"python3 -B -m factory.tool --config {shlex.quote(str(Path(self.config).resolve()))}",
                "keys": environment_keys_dir(control).resolve().as_posix(),
            }
            command = interactive(deny(agent["ops_resume"]), values) if session else None
            running = recurring.running(state, ops.TASK)
            return self._found(key, command, root, [], True, running, session)
        if key in SETUPS:
            chat = setup_chat.read(state, SETUPS[key])
            session = chat.get("session", "") if chat else ""
            limited = deny(setup_chat.limited(agent, SETUPS[key], state, control))
            command = interactive(limited, {"session": session, "key": key}) if session else None
            return self._found(key, command, root, [], True, setup_chat.running(state, SETUPS[key]), session)
        record = read_record(state, key) if KEY.fullmatch(key) else None
        if not record:
            raise Refused("There is no conversation to open here.")
        session = attach.session_of(record)
        command = attach.resume_command(cfg, session) if session else None
        return self._found(key, command, KIT, record.get("repos", []), False, bool(awake(state, key)), session)

    def _found(
        self,
        key: str,
        command: list[str] | None,
        cwd: Path,
        repos: list[str],
        narrow: bool,
        running: bool,
        session: str | None,
    ) -> Subject:
        if not session:
            raise Refused("There is no conversation to open yet: its agent hasn't run.")
        if command is None:
            raise Refused("Your agent program can't open this conversation with the same limits.")
        return Subject(key, command, cwd, repos, narrow, running)

    def _halted(self, key: str, repos: list[str]) -> str:
        halt = read_halt(self._cfg()[2])
        narrow = key == ops.KEY or key in SETUPS
        return ("all tickets are halted" if halt.all else "") if narrow else halt.why(key, repos)

    def handle(self, asked: dict) -> tuple[bool, dict[str, Any]]:
        """One request of the page, other than reading what the program prints: (whether it was done, the answer)."""
        act, key = asked.get("act"), str(asked.get("key", ""))
        try:
            if act == "open":
                return True, self._open(key, asked.get("stop") is True)
            if act == "input":
                self._input(key, str(asked.get("data", "")))
            elif act == "resize":
                self._resize(self._running_one(key).master, asked.get("cols"), asked.get("rows"))
            elif act == "close":
                return True, {"said": self.close(key, asked.get("handback") is True)}
            else:
                raise Refused("That isn't something the terminal does.")
        except Refused as e:
            return False, {"error": str(e)}
        except (OSError, ValueError, SystemExit, subprocess.SubprocessError) as e:
            return False, {"error": f"It didn't work: {e}"}
        return True, {}

    def status(self, key: str) -> dict[str, bool]:
        """Whether a panel gets the button, and whether its terminal is running."""
        with self.lock:
            live = self.live.get(key)
        if live and not live.ended:
            return {"can": True, "open": True}
        try:
            self._subject(key)
        except Refused:
            return {"can": False}
        return {"can": True, "open": False}

    def _open(self, key: str, stop: bool) -> dict[str, Any]:
        with self.lock:
            live, closing = self.live.get(key), self.closing.pop(key, None)
        if closing:
            closing.end("Closed.")
        if live and not live.ended:
            return {"open": True, "narrow": live.subject.narrow, "offer": live.offer}
        offered = bool(live and live.offer)
        if live:
            self.close(key, False, decline=False)
        subject = self._subject(key)
        if halted := self._halted(key, subject.repos):
            raise Refused(f"No terminal opens while {halted}. Resume first.")
        if subject.running and not stop:
            return {"open": False, "running": True}
        cfg, state, _ = self._cfg()
        narrow = key == ops.KEY or key in SETUPS
        waiting = narrow and self._stop_run(cfg, state, subject)
        hold = take_hold(state, key)
        if hold is None:
            raise Refused("It is already open in a terminal. Close that one first.")
        try:
            offer = (waiting if narrow else self._take(cfg, state, key)) or offered
            live = self._start(cfg, state, self._subject(key), hold, offer)
        except BaseException:
            hold.close()
            raise
        with self.lock:
            self.live[key] = live
        return {"open": True, "narrow": live.subject.narrow, "offer": offer}

    def _take(self, cfg: dict, state: Path, key: str) -> bool:
        """End the ticket's run, if there is one. Whether there is something to hand back afterwards."""
        was_factorys = attach.take(state, key, cfg, read_record(state, key), self.supervisor)
        if was_factorys is None:
            raise Refused(f"{key} could not be taken back from the factory.")
        return was_factorys

    def _stop_run(self, cfg: dict, state: Path, subject: Subject) -> bool:
        """End the run of a conversation with narrow limits, which holds the session while it goes, so this comes
        before taking the hold. Whether there is something to hand back afterwards."""
        key = subject.key
        if key == ops.KEY:
            waiting = ops.waits(ops.read(state))
        else:
            chat = setup_chat.read(state, SETUPS[key])
            waiting = bool(chat and chat["asked"])
        if subject.running:
            Launcher(cfg["launcher"]["start"], cfg["launcher"]["stop"]).stop(key)
            until = time.monotonic() + STOP_SECONDS
            while self._subject(key).running:
                if time.monotonic() > until:
                    raise Refused("Its agent did not stop. Try again.")
                time.sleep(0.2)
        return waiting or subject.running

    def _environment(self, cfg: dict, subject: Subject) -> dict[str, str]:
        theirs = dict(os.environ)
        env_keys.leave_out(theirs, cfg)
        for name in (*services.token_names(cfg), "CLAUDECODE", FACTORY_RUN):
            theirs.pop(name, None)
        theirs["TERM"] = "xterm-256color"
        if subject.narrow:
            theirs.update(told_guard(subject.command))
            theirs.update({FACTORY_RUN: subject.key, "PYTHONPATH": str(KIT), "EDITOR": "false", "VISUAL": "false"})
        return theirs

    def _start(self, cfg: dict, state: Path, subject: Subject, hold: IO[str], offer: bool) -> Live:
        master, slave = os.openpty()
        try:
            self._resize(master, 80, 24)
            proc = subprocess.Popen(
                [sys.executable, "-I", "-c", ON_TTY, *subject.command],
                cwd=subject.cwd,
                env=self._environment(cfg, subject),
                stdin=slave,
                stdout=slave,
                stderr=slave,
            )
        except BaseException:
            os.close(master)
            raise
        finally:
            os.close(slave)
        os.set_blocking(master, False)
        live = Live(subject, proc, master, hold, offer)
        live.thread = threading.Thread(target=self._follow, args=(live, state), daemon=True)
        live.thread.start()
        return live

    def _reason_to_end(self, live: Live, state: Path) -> str:
        key = live.subject.key
        cfg = self._cfg()[0]
        if not cfg["supervisor"]["terminal"]:
            return "The terminal was turned off."
        if halted := self._halted(key, live.subject.repos):
            return f"Closed, because {halted}."
        if not live.subject.narrow and not person_drives(read_record(state, key) or {}):
            return "Closed, because the factory has the ticket again."
        if not live.readers and time.monotonic() - live.left > LEFT_SECONDS:
            return "Closed, because no page showed it."
        return ""

    def _follow(self, live: Live, state: Path) -> None:
        """Keep what the program prints, and end it when it ends or there is a reason to."""
        looked, why = time.monotonic(), ""
        try:
            while not live.over.is_set() and not why:
                ready, _, _ = select.select([live.master], [], [], 0.5)
                if ready:
                    try:
                        data = os.read(live.master, CHUNK)
                    except BlockingIOError:
                        continue
                    except OSError:
                        data = b""
                    if data:
                        live.keep(data)
                        continue
                if ready or live.proc.poll() is not None:
                    why = "The agent program ended."
                elif time.monotonic() - looked >= 1:
                    looked, why = time.monotonic(), self._reason_to_end(live, state)
        finally:
            live.shut()
            with live.changed:
                live.ended = live.ended or why or "It ended."
                live.changed.notify_all()

    def read(self, key: str) -> Generator[dict[str, Any]] | None:
        """What the program printed and prints, for one page. A newer page takes over from this one."""
        with self.lock:
            live = self.live.get(key)
        return None if live is None else self._frames(live)

    def _frames(self, live: Live) -> Generator[dict[str, Any]]:
        with live.changed:
            live.reader += 1
            mine = live.reader
            live.readers += 1
            live.changed.notify_all()
        at = live.dropped
        try:
            while True:
                with live.changed:
                    if at >= live.dropped + len(live.output) and not live.ended and mine == live.reader:
                        live.changed.wait(BEAT_SECONDS)
                    at = max(at, live.dropped)
                    data = bytes(live.output[at - live.dropped :])
                    at += len(data)
                    ended, taken = live.ended, mine != live.reader
                if taken:
                    yield {"end": "It is open in another page now.", "taken": True}
                    return
                yield {"data": base64.b64encode(data).decode()}
                if ended and at >= live.dropped + len(live.output):
                    yield {"end": ended, "offer": live.offer}
                    return
        finally:
            with live.changed:
                live.readers -= 1
                live.left = time.monotonic()

    def _running_one(self, key: str) -> Live:
        with self.lock:
            live = self.live.get(key)
        if live is None or live.ended:
            raise Refused("No terminal is open for it.")
        return live

    def _input(self, key: str, data: str) -> None:
        live = self._running_one(key)
        left = data.encode(errors="replace")
        if live.subject.narrow:
            for keys in SHELL_KEYS:
                left = left.replace(keys, b"")
        until = time.monotonic() + WRITE_SECONDS
        while left and not live.ended:
            if time.monotonic() > until:
                raise Refused("The agent program is not reading what you type.")
            if select.select([], [live.master], [], 0.2)[1]:
                left = left[os.write(live.master, left) :]

    @staticmethod
    def _resize(master: int, cols: Any, rows: Any) -> None:
        if not all(isinstance(one, int) and 1 < one <= MOST_CELLS for one in (cols, rows)):
            raise Refused("That is no size for a terminal.")
        fcntl.ioctl(master, termios.TIOCSWINSZ, struct.pack("HHHH", rows, cols, 0, 0))

    def close(self, key: str, handback: bool, decline: bool = True) -> str:
        """End the terminal, and hand the session back to the factory if the person says so."""
        with self.lock:
            live = self.live.pop(key, None)
            if live:
                self.closing[key] = live
        if live is None:
            return ""
        live.end("Closed.")
        if not live.offer:
            return ""
        state = self._cfg()[1]
        if key == ops.KEY:
            if handback:
                return "Its agent goes on with its answer."
            if decline:
                ops.command(state, {"do": "stop"})
            return "Stopped."
        if key in SETUPS:
            if handback or decline:
                setup_chat.go_on(self.config, handback, SETUPS[key])
            return "Its agent goes on with its answer." if handback else "Left as it is."
        if not handback:
            return f"{key} is yours now. Hand to the Factory gives it back."
        if self.supervisor("handoff", key, "--confirmed"):
            raise Refused(f"{key} could not be handed back. Press Hand to the Factory on its card.")
        return f"Handed {key} back to the factory."

    def close_all(self) -> None:
        with self.lock:
            every = list(self.live.values())
        for live in every:
            live.end("The board stopped.")
