"""Tickets a person works on in their own conversation: tracking one, and handing it to the factory."""

import subprocess
import time
from pathlib import Path

from factory import inbox
from factory.agent import FINISHED, MR_REVIEW, NOBODY, parse_state
from factory.claims import Claims
from factory.driver import FACTORY as THE_FACTORY
from factory.driver import PERSON, is_draft, person_drives
from factory.lifecycle import Lifecycle
from factory.shared import Shared
from factory.store import log_event, one_pass, read_record, update_record, write_record
from factory.tracker import CLAIMED, KEY, Ticket

HANDOVER_SECONDS = 60


class Conversations:
    def __init__(self, shared: Shared, claims: Claims, lifecycle: Lifecycle, tickets_dir: str | Path):
        self.shared = shared
        self.claims = claims
        self.lifecycle = lifecycle
        self.tickets_dir = Path(tickets_dir)

    def adopt(
        self,
        key: str,
        repos: list[str],
        session: str | None = None,
        branch: str | None = None,
        requested: bool = False,
        draft: str | None = None,
        now: float | None = None,
    ) -> None:
        """Track a person's own conversation. Given a draft, move its record and folder to the ticket."""
        now = time.time() if now is None else now
        if not KEY.fullmatch(key):
            raise SystemExit(f"{key!r} is not a ticket key")
        with one_pass(self.shared.state):
            old = read_record(self.shared.state, draft or key)
            if draft and (not is_draft(draft) or is_draft(key) or not old):
                raise SystemExit(f"{draft} is not a tracked draft that can become {key}")
            if draft and (read_record(self.shared.state, key) or (self.tickets_dir / key).exists()):
                raise SystemExit(f"{key} is already tracked, or {self.tickets_dir / key} already exists")
            if old and not person_drives(old):
                raise SystemExit(f"the factory is driving {key}; take it back first")
            named = () if is_draft(key) else self.claims.hold(key, now).repos
            record = {
                "started": now,
                **old,
                "key": key,
                "driver": PERSON,
                "heartbeat": now,
                "repos": repos or list(named) or old.get("repos", []),
                "branch": branch or old.get("branch"),
                "requested": requested or bool(old.get("requested") and session in (None, old.get("chat"))),
            }
            if session:
                record["chat"] = session
            write_record(self.shared.state, key, record)
            if draft:
                if (self.tickets_dir / draft).exists():
                    (self.tickets_dir / draft).rename(self.tickets_dir / key)
                self.lifecycle.forget(draft)
            log_event(self.shared.state, "adopt", key, draft=draft)

    def _next_event(self, key: str, review_due: bool = False) -> tuple[tuple[str, str] | None, str | None]:
        """(the event that starts the factory's first run, what the ticket waits on), from STATE.md."""
        path = self.tickets_dir / key / "STATE.md"
        if not path.exists():
            raise SystemExit(f"write {path} first, so the factory knows where the work stands")
        fields = parse_state(path.read_text())
        waiting, following = fields.get("waiting on", ""), fields.get("next", "")
        rests = waiting.lower() == MR_REVIEW.lower() or (waiting.lower() in NOBODY and following.lower() in FINISHED)
        if review_due and rests:
            waiting, following = "", "review"
        if waiting.lower() not in NOBODY:
            return None, waiting
        if following.lower() == "review":
            return ("review", "The MR is open; review it."), None
        if following.lower() in FINISHED:
            return None, None
        return ("continue", f"A person handed this over. Next: {following}"), None

    def _refuse_handoff(self, key: str, record: dict, confirmed: bool) -> Ticket:
        if not person_drives(record):
            raise SystemExit(f"{key} is not a conversation a person is driving")
        if is_draft(key):
            raise SystemExit(f"{key} has no ticket yet; make one, then adopt it with --from {key}")
        ticket = self.shared.tracker.get(key)
        if self.shared.halt().covers(key, [*ticket.repos, *record.get("repos", [])]):
            raise SystemExit(f"{key} is halted")
        if ticket.closed or CLAIMED not in ticket.labels:
            raise SystemExit(f"{key} is closed, or no longer claimed")
        if self.shared.scope is None or self.shared.scope.problem() or not self.shared.scope.admits(ticket):
            raise SystemExit(
                f"{key} is outside the factory's scope: check its project and assignee, and any repo it names"
            )
        asked_for = record.get("requested") and not record.get("taken_back")
        if not confirmed and not (asked_for and any(mr.state == "open" for mr in self.shared.tracker.mrs(ticket))):
            raise SystemExit(f"ask the person whether to hand {key} over; after their yes, add --confirmed")
        return ticket

    def handoff(self, key: str, confirmed: bool = False, now: float | None = None) -> None:
        """Make the factory the driver. Without the person's yes, only for a ticket they asked for with an open MR."""
        now = time.time() if now is None else now
        with one_pass(self.shared.state):
            record = read_record(self.shared.state, key)
            ticket = self._refuse_handoff(key, record, confirmed)
            event, waiting = self._next_event(key, bool(record.get("review_due")))

            def change(r: dict) -> None:
                for name in (
                    "taken_back",
                    "failures",
                    "last_error",
                    "no_verdict",
                    "auto_wakes",
                    "restarts",
                    "restarted",
                    "waiting",
                    "halted",
                ):
                    r.pop(name, None)
                r.update(driver=THE_FACTORY, repos=list(ticket.repos), heartbeat=now, retry_at=now + HANDOVER_SECONDS)
                r["person_worked"] = True
                if waiting:
                    r["waiting"] = waiting
                if r.get("chat"):
                    r["sessions"] = {**r.get("sessions", {}), "work": r["chat"]}

            update_record(self.shared.state, key, change)
            try:
                self.lifecycle.launcher.start(key)
            except (OSError, subprocess.CalledProcessError) as e:
                write_record(self.shared.state, key, record)
                raise SystemExit(f"could not start the agent for {key}, so you are still driving: {e}") from e
            inbox.drop_own(self.shared.state, key)
            if event:
                inbox.enqueue(self.shared.state, key, *event, at=now)
            log_event(self.shared.state, "handoff", key, confirmed=confirmed)

    def news(self, key: str) -> list[dict]:
        """Give the person's conversation the news that arrived while they drive, once."""
        if not person_drives(read_record(self.shared.state, key)):
            raise SystemExit(f"{key} is not a conversation a person is driving")
        waiting = inbox.pending(self.shared.state, key)
        inbox.ack([path for path, _ in waiting])
        return [event for _, event in waiting]

    def untrack(self, key: str) -> None:
        with one_pass(self.shared.state):
            if not person_drives(read_record(self.shared.state, key)):
                raise SystemExit(f"{key} is not a conversation a person is driving")
            if is_draft(key):
                self.lifecycle.forget(key)
            else:
                self.lifecycle.stop(key, "the person stopped tracking it", time.time())
            log_event(self.shared.state, "untrack", key)
