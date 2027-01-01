"""Makes the changes a pass planned: start, stop, halt and restart agents, and tell the ticket."""

import subprocess
import time

from factory import choosing, complete, inbox
from factory.claims import BY_PERSON, RELEASED, UNLABELLED, Claims
from factory.driver import person_drives
from factory.shared import FACTORY, Action, Shared
from factory.store import (
    MERGED,
    MERGED_OPEN,
    Finished,
    delete_record,
    delete_watch,
    log_event,
    read_record,
    read_watch,
    update_record,
    write_finished,
    write_record,
    write_watch,
)
from factory.tracker import CLAIMED, COMPLETE, STATUS_PREFIX, UNRANKED, TicketGone, named_branches, shown

ATTENTION = f"{STATUS_PREFIX}needs-attention"
PASSED = f"{STATUS_PREFIX}passed"


class Launcher:
    def __init__(self, start: list[str], stop: list[str], restart: list[str] | None = None):
        self.start_cmd, self.stop_cmd, self.restart_cmd = start, stop, restart

    def _run(self, cmd: list[str], key: str) -> None:
        subprocess.run([part.replace("{key}", key) for part in cmd], check=True)

    def start(self, key: str) -> None:
        self._run(self.start_cmd, key)

    def stop(self, key: str) -> None:
        self._run(self.stop_cmd, key)

    def restart(self, key: str) -> None:
        if self.restart_cmd:
            self._run(self.restart_cmd, key)
        else:
            self.stop(key)
            self.start(key)


class Lifecycle:
    def __init__(self, shared: Shared, launcher: Launcher, claims: Claims, lease: float):
        self.shared = shared
        self.launcher = launcher
        self.claims = claims
        self.lease = lease

    def apply(self, actions: list[Action], now: float | None = None) -> None:
        now = time.time() if now is None else now
        for action in actions:
            if action.kind == "skip":
                continue
            try:
                done = getattr(self, f"_do_{action.kind}")(action, now)
            except Exception as e:
                reason = self.shared.error(f"{action.kind} {action.key}", e, action.key)
                log_event(self.shared.state, "error", action.key, reason=reason)
                continue
            if done is not False:
                log_event(self.shared.state, action.kind, action.key, reason=action.reason, topic=action.topic)

    def restarts(self, record: dict) -> int:
        """Restarts since the agent last stayed up for a whole lease."""
        healthy = record.get("heartbeat", 0) - record.get("restarted", 0) > self.lease
        return 0 if healthy else record.get("restarts", 0)

    def _do_start(self, action: Action, now: float) -> bool:
        key = action.key
        if read_record(self.shared.state, key):
            return False
        ticket = self.shared.tracker.get(key)
        repos = ticket.repos
        scope = self.shared.scope
        if scope is None or self.shared.halt().covers(key, repos) or not self.claims.take(key, scope, now):
            return False
        if not self.claims.label(key, scope):
            return False
        if COMPLETE in ticket.labels:
            self.shared.tracker.remove_label(key, COMPLETE)
        record = {"key": key, "repos": list(repos), "started": now, "heartbeat": now}
        if branches := named_branches(ticket.text):
            record["branches"] = list(branches)
        write_record(self.shared.state, key, record)
        write_watch(self.shared.state, key, {**read_watch(self.shared.state, key), **shown(ticket)})
        inbox.enqueue(self.shared.state, key, "start", "Ticket claimed for you; start it.", at=now)
        self.launcher.start(key)
        if self.shared.halt().covers(key, repos):
            self._do_halt(action, now)
        return True

    def _do_halt(self, action: Action, now: float) -> None:
        self.launcher.stop(action.key)
        update_record(self.shared.state, action.key, lambda r: r.update(halted=True))

    def _do_resume(self, action: Action, now: float) -> bool:
        lifted = False

        def lift(r: dict) -> None:
            nonlocal lifted
            lifted = bool(r.pop("halted", None))
            if lifted:
                r["heartbeat"] = now

        update_record(self.shared.state, action.key, lift)
        if lifted:
            try:
                self.launcher.start(action.key)
            except (OSError, subprocess.CalledProcessError):
                update_record(self.shared.state, action.key, lambda r: r.update(halted=True))
                raise
        return lifted

    def _do_restart(self, action: Action, now: float) -> None:
        update_record(
            self.shared.state,
            action.key,
            lambda r: r.update(restarts=self.restarts(r) + 1, restarted=now, heartbeat=now),
        )
        self.launcher.restart(action.key)

    def _do_unread(self, action: Action, now: float) -> None:
        update_record(self.shared.state, action.key, lambda r: r.update(unread=True))

    def _overtaken(self, action: Action) -> bool:
        """Whether a run dealt with this question after the pass planned it, or a person's message awaits the agent."""
        if action.topic in ("heartbeat", "failures"):
            return False
        record = read_record(self.shared.state, action.key)
        asked = action.topic.removeprefix("waiting:")
        if asked != action.topic and record.get("waiting") != asked:
            return True
        return any(event["from_person"] for _, event in inbox.pending(self.shared.state, action.key))

    def _mark(self, key: str, status: str) -> None:
        """Show the status on the ticket's MRs, and take off one that an older factory put on the ticket. Whatever
        goes wrong here, the rest of the action goes on: a token may not be allowed to label MRs, or see them."""
        tracker = self.shared.tracker
        try:
            for old in sorted(x for x in tracker.get(key).labels if x.startswith(STATUS_PREFIX)):
                tracker.remove_label(key, old)
            tracker.mark(key, status)
        except Exception as e:
            self.shared.error(f"labelling the MRs of {key}", e, key)

    def _do_flag(self, action: Action, now: float) -> bool:
        if self._overtaken(action):
            return False
        ready = action.topic == "ready"
        passed = ready and not read_record(self.shared.state, action.key).get("unreviewed")
        self._mark(action.key, PASSED if passed else ATTENTION)
        said = action.topic == "unposted" or (ready and read_record(self.shared.state, action.key).get("said_ready"))
        if not said:
            self.shared.tracker.comment(action.key, f"{FACTORY} {action.reason}")
        update_record(
            self.shared.state,
            action.key,
            lambda r: r.update(asked=action.topic, **({"said_ready": True} if ready else {})),
        )
        return True

    def _do_clear(self, action: Action, now: float) -> None:
        self._mark(action.key, "")
        update_record(self.shared.state, action.key, lambda r: r.pop("asked", None))

    def _stop_agent(self, key: str) -> None:
        record = read_record(self.shared.state, key)
        if not person_drives(record) or record.get("taken_back"):
            self.launcher.stop(key)

    def _do_interrupt(self, action: Action, now: float) -> None:
        self.launcher.stop(action.key)

    def stop(self, key: str, reason: str, now: float) -> None:
        """Give a ticket up, and say why on it."""
        self._do_stop(Action("stop", key, reason), now)

    def _do_stop(self, action: Action, now: float) -> None:
        self._stop_agent(action.key)
        update_record(self.shared.state, action.key, lambda r: r.update(stopped=action.reason))
        self._do_release(action, now)

    def _do_release(self, action: Action, now: float) -> None:
        try:
            self.shared.tracker.remove_label(action.key, CLAIMED)
            self.shared.tracker.comment(action.key, f"{RELEASED} {action.reason}.")
            if action.reason in (BY_PERSON, UNLABELLED):
                self._mark(action.key, "")
        except TicketGone:
            pass
        self.forget(action.key)

    def _do_drop(self, action: Action, now: float) -> None:
        self.launcher.stop(action.key)
        self._do_release(action, now)

    def _do_wrap(self, action: Action, now: float) -> None:
        """Wake the agent once more after the merge, while it still knows what it did."""

        def begin(r: dict) -> None:
            r.update(wrapping=now, auto_wakes=0)
            r.pop("waiting", None)

        update_record(self.shared.state, action.key, begin)
        inbox.enqueue(
            self.shared.state,
            action.key,
            "cleanup",
            "Every MR of the ticket is merged. List what a person "
            'should clean up, and look back on the kit: see factory-run, "After the merge".',
            at=now,
        )

    def _do_retire(self, action: Action, now: float) -> None:
        self._stop_agent(action.key)
        task = self._finished(action.key, action.reason, now)
        if action.reason in (MERGED, MERGED_OPEN):
            self._tell(task)
        write_finished(self.shared.state, task)
        self.forget(action.key)

    def _tell(self, task: Finished) -> None:
        """Tell the person's other factories. A closed ticket may be locked, and that must not keep its agent."""
        try:
            complete.tell(self.shared.tracker, task)
        except Exception as e:
            if task["reason"] == MERGED_OPEN:
                raise
            self.shared.error(f"marking {task['key']} as complete", e, task["key"])

    def _finished(self, key: str, reason: str, now: float) -> Finished:
        """What the board needs to list what a finished ticket left behind."""
        try:
            watch = read_watch(self.shared.state, key)
        except ValueError as e:
            self.shared.error(f"listing what {key} left behind", e, key)
            watch = {}
        record = read_record(self.shared.state, key)
        task = Finished(
            key=key,
            at=now,
            reason=reason,
            url=watch.get("url", ""),
            title=watch.get("title", ""),
            priority=watch.get("priority", ""),
            rank=watch.get("rank", UNRANKED),
            repos=record.get("repos", []),
            branch=record.get("branch") or f"ai/{key}",
            mrs={name: mr.get("url", "") for name, mr in watch.get("mrs", {}).items()},
        )
        if record.get("clones"):
            task["clones"] = record["clones"]
        if models := choosing.told(record.get("worked", [])):
            task["models"] = models
        return task

    def forget(self, key: str) -> None:
        delete_record(self.shared.state, key)
        inbox.drop(self.shared.state, key)
        delete_watch(self.shared.state, key)
