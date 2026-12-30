"""The supervisor's long-running process: today's passes, and two cheap looks between them.

Every second it reads local files, and tends the one ticket that changed. Every look_seconds it asks each project
what changed, and tends those tickets. A pass still goes over everything every minute. One that fails, or a look,
is reported and tried again; it never ends the process.
"""

import hashlib
import math
import random
import signal
import time
import tomllib
from collections.abc import Callable
from pathlib import Path

from factory import (
    catalog,
    environments,
    finding,
    go_between,
    line_up,
    plans,
    ready,
    services,
    setup,
    supervisor,
    team,
    team_look,
)
from factory.config import load_config, team_stamp
from factory.naps import Naps
from factory.store import Health, Problem, halt_path, read_record, tracked, write_health

PASS_SECONDS = 60
SLOW_PASS_SECONDS = 300
SLOW_LOOKS = 6
TICK_SECONDS = 1
BUSY_TICK_SECONDS = 0.2
RELOAD_SECONDS = 3600
JITTER_SECONDS = 2
LINED_UP_SECONDS = 2


def _mtime(path: Path) -> int:
    try:
        return path.stat().st_mtime_ns
    except OSError:
        return 0


def _say(*what: object) -> None:
    print(time.strftime("%Y-%m-%d %H:%M:%S"), *what, flush=True)


class NotReady(SystemExit):
    """A setting that is needed is missing or wrong, so nothing is claimed and no agent is started.

    `supervisor` goes by the new settings, where one can be made of them.
    """

    def __init__(self, why: str, made: supervisor.Supervisor | None = None):
        super().__init__(why)
        self.supervisor = made


def load_when_ready(config: str) -> supervisor.Supervisor:
    team_look.first(config)
    cfg = load_config(config)
    services.adopt_tokens(cfg, setup.env_file())
    if unmet := ready.unmet(cfg):
        try:
            made = supervisor.load(config)
        except (Exception, SystemExit):
            made = None
        raise NotReady(f"Nothing starts yet. {unmet[0]['text']}.", made)
    return supervisor.load(config)


class Loop:

    def __init__(
        self,
        config: str,
        load: Callable[[str], supervisor.Supervisor] = load_when_ready,
        look: Callable[[str, float], bool] = finding.tend,
    ):
        self.config, self.load, self.look = config, load, look
        self.next_find = self.next_team = 0.0
        self.found_for = 0
        self.sv: supervisor.Supervisor | None = None
        self.settings: dict = {}
        self.loaded = 0.0
        self.changed: tuple[int, int] | int = 0
        self.failed: tuple[int, int] | int = 0
        self.retry = 0.0
        self.next_pass = self.next_look = self.next_environments = self.next_models = 0.0
        self.pending: dict[str, None] = {}
        self.ran: dict[str, float] | None = None
        self.halted = 0
        self.lined: set[str] | None = None
        self.phase = 0.0
        self.stopping = False
        self.naps = Naps()
        self.between: go_between.Server | None = None

    def _listen(self) -> None:
        """Open the go-between for agents' factory.tool."""
        if self.between:
            return
        try:
            cfg = load_config(self.config)
            path = go_between.address(cfg, self.config)
            names = services.token_names(cfg) | set(setup.TOKENS.values())
            self.between = go_between.Server(path, self.config, names)
        except (Exception, SystemExit) as e:
            _say("factory.tool can't reach the supervisor:", type(e).__name__, e)

    def _reload(self, now: float) -> None:
        """Read the settings again after an edit. Each hour too, so nothing a tool once said is kept for days."""
        changed = (_mtime(Path(self.config)), team_stamp(self.config))
        keep = PASS_SECONDS if self.sv and self.sv.held else RELOAD_SECONDS
        if self.sv and changed == self.changed and now - self.loaded < keep:
            return
        if changed == self.failed and now < self.retry:
            return
        self.failed, self.retry = changed, now + PASS_SECONDS
        self.settings = load_config(self.config)["supervisor"]
        held = ""
        try:
            new = self.load(self.config)
        except NotReady as e:
            made, held = e.supervisor or self.sv, str(e)
            if not made:
                problem = Problem(key="", text=held, service="", since=now - 1)
                write_health(self.settings["state_dir"], Health(at=now, problems=[problem]))
                raise
            new = made
            _say(held)
        new.held = held
        self.failed = 0
        if self.sv:
            new.watcher.stamps = self.sv.watcher.stamps
        if self.sv and new is not self.sv:
            new.carried = [(name, b) for name, b in self.sv.budgets() if b.wait_until > now]
        else:
            self.halted = _mtime(halt_path(new.control))
        self.sv, self.loaded, self.changed = new, now, changed
        where = str(new.state.resolve()).encode()
        self.phase = int(hashlib.sha256(where).hexdigest()[:8], 16) / 16**8

    def _after(self, now: float, every: float) -> float:
        """The next time of this kind. Each factory keeps its own offset, so that several don't ask at once."""
        slot = (math.floor(now / every - self.phase) + 1 + self.phase) * every
        return slot + (every if slot - now < every / 2 else 0) + random.uniform(0, min(JITTER_SECONDS, every / 10))

    def _local(self, sv: supervisor.Supervisor, now: float) -> None:
        halted = _mtime(halt_path(sv.control))
        if halted != self.halted and sv.follow_halt(wait=False) is not None:
            self.halted = halted
        lined = {*line_up.read(sv.control), *plans.lined(sv.control)}
        if self.lined is not None and lined - self.lined and sv.claims.slots(*sv.records()) > 0:
            self.next_pass = min(self.next_pass, now + LINED_UP_SECONDS)
        self.lined = lined
        ran = {}
        for key in tracked(sv.state):
            try:
                ran[key] = read_record(sv.state, key).get("last_wake", 0)
            except (OSError, ValueError):
                continue
        if self.ran is not None:
            self.pending.update({key: None for key, at in ran.items() if self.ran.get(key) != at})
        self.ran = ran

    def _waits(self, sv: supervisor.Supervisor, now: float) -> list[float]:
        return [b.wait_until for _, b in sv.budgets() if b.wait_until > now]

    def _pass(self, sv: supervisor.Supervisor, now: float) -> None:
        limited = sv.limited(now)
        waiting = self._waits(sv, now)
        claimed = bool(tracked(sv.state))
        look = self.settings["look_seconds"] * (SLOW_LOOKS if limited else 1)
        every = PASS_SECONDS if claimed else self.settings["idle_look_seconds"]
        every = max(every, SLOW_PASS_SECONDS) if limited else every
        if waiting:
            if now >= self.next_pass:
                sv.errors, sv.problems = [], []
                sv.note_limits(now)
                sv.reports.save_health(now)
                self.next_pass = min(max(waiting), now + SLOW_PASS_SECONDS)
            return
        self.next_pass = min(self.next_pass, now + every + JITTER_SECONDS)
        if now >= self.next_pass:
            self.next_pass = self._after(now, every)
            actions = sv.reconcile()
            if [a.reason for a in actions[:1]] == [supervisor.BUSY]:
                self.next_pass = now + TICK_SECONDS
            else:
                _say("pass", *actions, *sv.errors)
        elif claimed and now >= self.next_look:
            self.next_look = self._after(now, look)
            moved = sv.look_at_heads()
            if moved:
                _say(*moved)
            self.pending.update(dict.fromkeys(sorted(sv.watcher.glance())))

    def _tend(self, sv: supervisor.Supervisor, now: float) -> None:
        """One ticket a step, so that a command waiting for the lock gets it in between. It waits while a tool
        asked the factory to."""
        if not self.pending or self._waits(sv, now):
            return
        key = next(iter(self.pending))
        del self.pending[key]
        actions = sv.tend(key)
        if actions is None:
            self.pending[key] = None
        elif actions or sv.errors:
            _say(*actions, *sv.errors)

    def _find(self, now: float) -> None:
        """Look up what the file leaves out, when due. A tool that asked the factory to wait isn't asked."""
        changed = _mtime(Path(self.config))
        if (changed == self.found_for and now < self.next_find) or (self.sv and self._waits(self.sv, now)):
            return
        self.found_for, self.next_find = changed, now + PASS_SECONDS
        if self.look(self.config, now):
            self.loaded = 0.0

    def _environments(self, now: float) -> None:
        if now >= self.next_environments:
            self.next_environments = now + TICK_SECONDS * 10
            environments.tend(self.config, now)

    def _models(self, now: float) -> None:
        if now >= self.next_models:
            self.next_models = now + PASS_SECONDS
            catalog.tend(self.config, now)

    def _team(self, now: float) -> None:
        if now >= self.next_team:
            src = team.source(tomllib.loads(Path(self.config).read_text(encoding="utf-8")))
            self.next_team = now + (team_look.GIT_SECONDS if src and "repo" in src else team_look.PATH_SECONDS)
            team_look.tend(self.config, now)

    def step(self, now: float | None = None) -> None:
        now = time.time() if now is None else now
        try:
            self._team(now)
        except (Exception, SystemExit) as e:
            _say("the team file wasn't read:", type(e).__name__, e)
        try:
            self._find(now)
        except (Exception, SystemExit) as e:
            _say("what the settings leave out wasn't looked up:", type(e).__name__, e)
        try:
            self._reload(now)
        except (Exception, SystemExit) as e:
            _say("the settings can't be used:", type(e).__name__, e)
        if not self.sv:
            return
        for part in (
            lambda sv: self._local(sv, now),
            lambda sv: self._pass(sv, now),
            lambda sv: self._tend(sv, now),
            lambda sv: self._environments(now),
            lambda sv: self._models(now),
        ):
            try:
                part(self.sv)
            except (Exception, SystemExit) as e:
                _say("failed, and will be tried again:", type(e).__name__, e)

    def stop(self, *_: object) -> None:
        self.stopping = True

    def run(self) -> None:
        self._listen()
        while not self.stopping:
            self.step()
            if not self.stopping:
                busy = self.pending and self.sv and not self._waits(self.sv, time.time())
                time.sleep(BUSY_TICK_SECONDS if busy else TICK_SECONDS)
            if self.sv:
                self.naps.look(self.sv.state, time.time(), time.monotonic())
        if self.between:
            self.between.close()


def run(config: str) -> None:
    loop = Loop(config)
    signal.signal(signal.SIGTERM, loop.stop)
    loop.run()
