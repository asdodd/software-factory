"""Which ready tickets the factory may claim, and claiming one before anybody else does.

A claim is a comment. The first one since its owner's last release wins, and
one that never got the ai-claimed label expires with the lease. It ends with the
factory's own number, because one person can run factories on two computers.
"""

import re

from factory import line_up, overnight, plans
from factory.complete import DONE
from factory.driver import person_drives
from factory.shared import FACTORY, Action, Shared
from factory.store import factory_id, read_record
from factory.tracker import CLAIMED, READY, Scope, ServiceError, Ticket, TicketGone

CLAIM = f"{FACTORY} claim:"
RELEASED = f"{FACTORY} released:"
BACKED_OFF = f"{FACTORY} backed off:"
BY_PERSON = "a person released it"
UNLABELLED = "a person removed ai-claimed"
NUMBER = re.compile(r"\(factory ([0-9a-f]+)\)")


def claim_text(user: str, number: str) -> str:
    return f"{CLAIM} {user}'s factory agent is taking this ticket. (factory {number})"


def _claims(comments: list[dict], lease: float = float("inf")) -> tuple[dict | None, dict | None]:
    """(the last claim that won, the one that holds now), replayed from the claim, release and finished comments.
    With a lease, a claim posted after the one before had expired takes its place."""
    last = current = None
    for c in comments:
        if current and c["text"].startswith((RELEASED, DONE)) and c["author"] == current["author"]:
            current = None
        elif c["text"].startswith(CLAIM) and (current is None or c["at"] - current["at"] > lease):
            last = current = c
    return last, current


def owners(comments: list[dict]) -> tuple[str | None, str | None]:
    """(last owner, current owner)"""
    last, current = _claims(comments)
    return last["author"] if last else None, current["author"] if current else None


def _once(names: list[str]) -> list[str]:
    """Without the empty and the repeated ones."""
    return [name for name in dict.fromkeys(names) if name]


def waits(unfinished: list[str]) -> str:
    return f"it waits for {', '.join(unfinished)} to be closed"


class Claims:
    def __init__(self, shared: Shared, max_tickets: int, lease: float, auto_claim: bool):
        self.shared = shared
        self.max_tickets = max_tickets
        self.lease = lease
        self.auto_claim = auto_claim
        self.up_next: list[Ticket] | None = None
        self.held_back: dict[str, list[str]] = {}
        self.past: dict[str, set[str]] = {}

    def slots(self, running: dict[str, dict], damaged: list[str]) -> int:
        return self.max_tickets - sum(not person_drives(r) for r in running.values()) - len(damaged)

    def waiting(self, held: set[str], scope: Scope) -> list[Ticket]:
        """The ready tickets nobody has claimed, most urgent first, and in `held_back` what each still waits for."""
        found = sorted(
            (
                t
                for t in self.shared.tracker.ready(scope)
                if t.key not in held and CLAIMED not in t.labels and scope.admits(t)
            ),
            key=lambda t: t.rank,
        )
        lined, before = line_up.read(self.shared.control), plans.before(self.shared.control, self.shared.state)
        wanted = {key for t in found for key in (*t.waits_for, *before.get(t.key, []))}
        named = {key: self._unfinished(key) for key in wanted}
        self.past = plans.let_past(self.shared.control, self.shared.state)
        self.held_back = {t.key: self._holds(t, [named[key] for key in t.waits_for] + self._linked(t)) for t in found}
        for key in self.held_back.keys() & before.keys():
            drawn = [named[one] or ("" if key in lined else self._no_merge(one)) for one in before[key]]
            self.held_back[key] = _once([*self.held_back[key], *drawn])
        return found

    def _no_merge(self, closed: str) -> str:
        return "" if self.shared.tracker.get(closed).merged else f"{closed} (closed, and the factory saw no merge)"

    def _holds(self, ticket: Ticket, unfinished: list[str]) -> list[str]:
        """Without what is merged already, for a ticket of a plan that is going."""
        return [key for key in _once(unfinished) if key not in self.past.get(ticket.key, ())]

    def _linked(self, ticket: Ticket, fresh: bool = False) -> list[str]:
        """What the tracker's own links say blocks it. Links that can't be read may name an open ticket."""
        try:
            return self.shared.tracker.blockers(ticket, fresh)
        except ServiceError as e:
            self.shared.error(f"reading what blocks {ticket.key}", e, ticket.key)
            return ["tickets that can't be read now"]

    def _unfinished(self, key: str) -> str:
        """Empty once this ticket is closed. One that can't be read may still be open, so it counts as open."""
        try:
            return "" if self.shared.tracker.get(key).closed else key
        except TicketGone:
            return f"{key} (which does not exist)"
        except ServiceError:
            return f"{key} (which can't be read now)"

    def starts(self, held: set[str], slots: int, now: float) -> list[Action]:
        if self.shared.scope is None:
            return [Action("skip", "-", "no [scope] in config; starting nothing")]
        problem = self.shared.scope.problem()
        if problem:
            return [Action("skip", "-", problem)]
        try:
            self.up_next = self.waiting(held, self.shared.scope)
        except Exception as e:
            self.shared.error("listing ready tickets", e)
            return []
        halt = self.shared.halt()
        lined, planned = line_up.read(self.shared.control), plans.lined(self.shared.control)
        every = self.auto_claim or overnight.on(self.shared.control, now)
        if halt.all or not (every or lined or planned):
            return []
        actions = []
        for ticket in self._in_order([*lined, *(key for key in planned if key not in lined)], every):
            if slots <= 0:
                break
            if halt.covers(ticket.key, ticket.repos):
                continue
            if self.held_back.get(ticket.key):
                actions.append(Action("skip", ticket.key, waits(self.held_back[ticket.key])))
                continue
            try:
                blocked = self._blocked(ticket, self.shared.scope.user, now, auto=ticket.key not in lined)
            except Exception as e:
                self.shared.error(f"checking {ticket.key}", e, ticket.key)
                continue
            if blocked:
                actions.append(Action("skip", ticket.key, blocked))
                continue
            if linked := self._holds(ticket, self._linked(ticket, fresh=True)):
                self.held_back[ticket.key] = linked
                actions.append(Action("skip", ticket.key, waits(linked)))
                continue
            actions.append(Action("start", ticket.key, f"ai-ready, unclaimed, in scope ({self.shared.scope.mode})"))
            slots -= 1
        return actions

    def _in_order(self, lined: list[str], every: bool) -> list[Ticket]:
        """The tickets a person lined up or planned, and after them the rest when the factory claims by itself."""
        listed = {t.key: t for t in self.up_next or []}
        first = [listed[key] for key in lined if key in listed]
        apart = {*lined, *plans.resting(self.shared.control)}
        return first + [t for t in listed.values() if every and t.key not in apart]

    def _blocked(self, ticket: Ticket, user: str, now: float, auto: bool = False) -> str | None:
        comments = self.shared.tracker.comments(ticket.key)
        turns = [c["text"] for c in comments if c["text"].startswith((CLAIM, RELEASED))]
        if auto and turns and turns[-1] in (f"{RELEASED} {BY_PERSON}.", f"{RELEASED} {UNLABELLED}."):
            return "a person released it, so only a person claims it again"
        claimant = self._claimant(comments, now)
        if claimant and claimant != user:
            return f"{claimant} claimed it first"
        if owners(comments)[0] != user and self.shared.tracker.has_ai_work(ticket):
            return "an ai/<KEY> branch or MR already exists"
        return None

    def _claimant(self, comments: list[dict], now: float) -> str | None:
        """Who holds a ticket that has no ai-claimed label: a claim that never got its label expires with the lease.
        A person's factory on another computer is somebody else."""
        claim = _claims([c for c in comments if now - c["at"] <= self.lease])[1]
        if claim is None:
            return None
        if self.shared.scope and claim["author"] == self.shared.scope.user and self._elsewhere(claim):
            return f"{claim['author']}'s factory on another computer"
        return claim["author"]

    def _elsewhere(self, claim: dict) -> bool:
        number = NUMBER.search(claim["text"])
        return bool(number and number[1] != factory_id(self.shared.state))

    def take(self, key: str, scope: Scope, now: float) -> bool:
        if CLAIMED in self.shared.tracker.get(key).labels:
            return False
        if self._claimant(self.shared.tracker.comments(key), now) is None:
            self.shared.tracker.comment(key, claim_text(scope.user, factory_id(self.shared.state)))
        winner = self._claimant(self.shared.tracker.comments(key), now)
        if winner != scope.user:
            self.shared.tracker.comment(key, f"{BACKED_OFF} {scope.user}'s agent left it; {winner} got there first.")
            return False
        ticket = self.shared.tracker.get(key)
        if CLAIMED in ticket.labels:
            self.shared.tracker.comment(key, f"{BACKED_OFF} {scope.user}'s agent left it; it is claimed already.")
            return False
        if ticket.assignee is None:
            self.shared.tracker.assign(key, scope.user)
        assignee = self.shared.tracker.get(key).assignee
        if scope.mode != "any" and assignee != scope.user:
            self.shared.tracker.comment(key, f"{RELEASED} it is now assigned to {assignee}.")
            return False
        return True

    def label(self, key: str, scope: Scope) -> bool:
        """Put ai-claimed on a ticket just taken, then look again: a computer that slept in between may have lost it
        to another. The other one's label stays."""
        self.shared.tracker.add_label(key, CLAIMED)
        try:
            claim = _claims(self.shared.tracker.comments(key), self.lease)[1]
        except ServiceError as e:
            self.shared.error(f"checking the claim on {key}", e, key)
            return True
        if claim is None or (claim["author"] == scope.user and not self._elsewhere(claim)):
            return True
        self.shared.tracker.comment(key, f"{BACKED_OFF} {scope.user}'s agent left it; it was taken over meanwhile.")
        return False

    def _refuse_if_held(self, ticket: Ticket, user: str) -> None:
        comments = self.shared.tracker.comments(ticket.key)
        last, owner = owners(comments)
        if ticket.closed:
            raise SystemExit(f"{ticket.key} is closed")
        if ticket.assignee not in (None, user):
            raise SystemExit(f"{ticket.key} is assigned to {ticket.assignee}")
        if CLAIMED in ticket.labels and owner != user and (owner or ticket.assignee != user):
            raise SystemExit(f"{ticket.key} is claimed by {owner or 'someone else'}")
        claim = _claims(comments, self.lease)[1]
        ours = claim and claim["author"] == user and self._elsewhere(claim)
        if CLAIMED in ticket.labels and ours and not read_record(self.shared.state, ticket.key):
            raise SystemExit(
                f"{ticket.key} is claimed by your factory on another computer; release it there, "
                f"or take {CLAIMED} off it"
            )
        if last not in (None, user) and self.shared.tracker.has_ai_work(ticket):
            raise SystemExit(f"{last} already has an ai/{ticket.key} branch or MR")

    def hold(self, key: str, now: float) -> Ticket:
        if self.shared.scope is None or not self.shared.scope.user:
            raise SystemExit("set [scope] user in the config first")
        ticket = self.shared.tracker.get(key)
        self._refuse_if_held(ticket, self.shared.scope.user)
        scope = self.shared.scope
        if CLAIMED not in ticket.labels and not (self.take(key, scope, now) and self.label(key, scope)):
            raise SystemExit(f"{key} was claimed by someone else just now")
        return ticket

    def refuse(self, key: str, scope: Scope, now: float) -> None:
        running, damaged = self.shared.records()
        if key in running or key in damaged:
            raise SystemExit(f"{key} is already tracked")
        if self.slots(running, damaged) <= 0:
            raise SystemExit(f"the factory already holds {self.max_tickets} ticket(s), its max_tickets")
        try:
            ticket = self.shared.tracker.get(key)
        except TicketGone:
            raise SystemExit(f"{key} does not exist") from None
        if CLAIMED in ticket.labels:
            raise SystemExit(f"{owners(self.shared.tracker.comments(key))[1] or 'someone else'} already claimed {key}")
        if ticket.closed or READY not in ticket.labels:
            raise SystemExit(f"{key} is not up next any more: it is closed, being worked on, or no longer {READY}")
        if not scope.admits(ticket):
            raise SystemExit(
                f"{key} is outside the factory's scope: check its project and assignee, and any repo it names"
            )
        halted = self.shared.halt().why(key, ticket.repos)
        if halted:
            raise SystemExit(f"{key} can't start: {halted}")
        self.past = plans.let_past(self.shared.control, self.shared.state)
        found = [*map(self._unfinished, ticket.waits_for), *self._linked(ticket, fresh=True)]
        unfinished = self._holds(ticket, found)
        if unfinished:
            raise SystemExit(f"{key} can't start yet: {waits(unfinished)}")
        blocked = self._blocked(ticket, scope.user, now)
        if blocked:
            raise SystemExit(f"{key} can't be claimed: {blocked}")
