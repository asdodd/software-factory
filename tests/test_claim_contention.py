"""Factories on several computers, of one person or several, going for the same ticket on each hosted tracker.

The fakes list comments newest first, so that nothing rests on a service's own order, and the factories run
through the orders their reads and writes can fall in."""

import os
import random
import tempfile
import threading
import time
import unittest
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from unittest import mock

from factory.claims import claim_text
from factory.services import make_tracker
from factory.shared import Action
from factory.store import factory_id, read_record
from factory.supervisor import Supervisor
from factory.tracker import CLAIMED, READY, Scope, ServiceError
from tests.test_trackers import FakeService

USERS = ("me", "ann")


def stamp(number: int, ago: float = 0) -> str:
    return datetime.fromtimestamp(time.time() - ago - 60 + number / 1000, UTC).isoformat()


class Host:
    """One ticket, served to each user by a server of their own, so that what they write is signed by them."""

    key = ""
    project = ""
    header = "Authorization"

    def __init__(self) -> None:
        self.labels = [READY]
        self.assignee: str | None = None
        self.said: list[tuple[str, str, str]] = []
        self.lock = threading.Lock()
        no_work_yet = {("GET", r".*/(pulls|merge_requests|branches|matching-refs/heads/.+)"): lambda m, q, b: []}
        self.servers = {user: FakeService({**self.routes(user), **no_work_yet}, self.header) for user in USERS}

    def say(self, user: str, text: str) -> dict:
        with self.lock:
            self.said.append((user, stamp(len(self.said)), text))
        return {}

    def age(self, seconds: float) -> None:
        self.said = [(who, stamp(number, seconds), text) for number, (who, _, text) in enumerate(self.said, 1)]

    def listed(self) -> list[tuple[int, str, str, str]]:
        with self.lock:
            return [(number, *one) for number, one in enumerate(self.said, 1)][::-1]

    def routes(self, user: str) -> dict:
        raise NotImplementedError

    def settings(self, user: str) -> dict:
        raise NotImplementedError


class GitHub(Host):
    key, project = "portal-12", "portal"

    def routes(self, user: str) -> dict:
        issue = r"/repos/org/portal/issues/12"
        return {
            ("GET", issue): lambda m, q, b: {
                "number": 12,
                "state": "open",
                "title": "Fix it",
                "body": "",
                "labels": [{"name": name} for name in self.labels],
                "assignees": [{"login": self.assignee}] if self.assignee else [],
            },
            ("POST", issue + "/labels"): lambda m, q, b: self.labels.extend(b["labels"]) or {},
            ("POST", issue + "/assignees"): lambda m, q, b: (
                setattr(self, "assignee", self.assignee or b["assignees"][0]) or {}
            ),
            ("GET", issue + "/comments"): lambda m, q, b: [
                {"id": n, "user": {"login": who}, "created_at": at, "body": text} for n, who, at, text in self.listed()
            ],
            ("POST", issue + "/comments"): lambda m, q, b: self.say(user, b["body"]),
        }

    def settings(self, user: str) -> dict:
        code = {"kind": "github", "url": self.servers[user].url, "projects": {"portal": "org/portal"}}
        return {"code": {**code, "token_env": f"TOKEN_{user}"}}


class GitLab(Host):
    key, project, header = "portal-12", "portal", "PRIVATE-TOKEN"

    def routes(self, user: str) -> dict:
        issue = r"/api/v4/projects/web/portal/issues/12"

        def notes(match, query, body):
            found = [
                {"id": n, "author": {"username": who}, "created_at": at, "body": text, "system": False}
                for n, who, at, text in self.listed()
            ]
            return found

        def update(match, query, body):
            if added := body.get("add_labels"):
                self.labels += added.split(",")
            if ids := body.get("assignee_ids"):
                self.assignee = USERS[ids[0]]
            return {}

        return {
            ("GET", issue): lambda m, q, b: {
                "iid": 12,
                "state": "opened",
                "title": "Fix it",
                "description": "",
                "labels": list(self.labels),
                "assignees": [{"username": self.assignee}] if self.assignee else [],
                "created_at": stamp(0),
                "web_url": "",
            },
            ("PUT", issue): update,
            ("GET", issue + "/notes"): notes,
            ("POST", issue + "/notes"): lambda m, q, b: self.say(user, b["body"]),
            ("GET", r"/api/v4/users"): lambda m, q, b: [{"id": USERS.index(q["username"])}],
        }

    def settings(self, user: str) -> dict:
        code = {"kind": "gitlab", "url": self.servers[user].url, "projects": {"portal": "web/portal"}}
        return {"code": {**code, "token_env": f"TOKEN_{user}"}}


class Jira(Host):
    key, project = "P-1", "P"

    def routes(self, user: str) -> dict:
        issue = r"/rest/api/2/issue/P-1"

        def comments(match, query, body):
            found = [
                {"id": str(n), "author": {"name": who}, "created": at, "body": text}
                for n, who, at, text in self.listed()
            ]
            start = int(query.get("startAt", 0))
            return {"total": len(found), "comments": found[start : start + 2]}

        def update(match, query, body):
            self.labels += [change["add"] for change in body["update"]["labels"] if "add" in change]
            return {}

        return {
            ("GET", issue): lambda m, q, b: {
                "key": "P-1",
                "fields": {
                    "labels": list(self.labels),
                    "assignee": {"name": self.assignee} if self.assignee else None,
                    "description": "Repo: web/portal",
                    "status": {"name": "Open", "statusCategory": {"key": "new"}},
                },
            },
            ("GET", r"/rest/api/2/priority"): lambda m, q, b: [],
            ("PUT", issue): update,
            ("PUT", issue + "/assignee"): lambda m, q, b: setattr(self, "assignee", b["name"]) or {},
            ("GET", issue + "/comment"): comments,
            ("POST", issue + "/comment"): lambda m, q, b: self.say(user, b["body"]),
        }

    def settings(self, user: str) -> dict:
        return {
            "tickets": {"kind": "jira", "url": self.servers[user].url, "token_env": f"TOKEN_{user}"},
            "code": {
                "kind": "gitlab",
                "url": self.servers[user].url,
                "token_env": f"TOKEN_{user}",
                "projects": {"portal": "web/portal"},
            },
        }


class Turns:
    """Lets one factory at a time read or write the ticket, in the order `choose` picks."""

    def __init__(self, choose: Callable[[int], int]) -> None:
        self.choose = choose
        self.ready = threading.Condition()
        self.waiting: dict[int, threading.Event] = {}
        self.running = 0
        self.local = threading.local()

    def wait(self) -> None:
        go = threading.Event()
        with self.ready:
            self.waiting[self.local.number] = go
            self.running -= 1
            self.ready.notify_all()
        if not go.wait(10):
            raise TimeoutError("a factory never got its turn")

    def held(self, call: Callable) -> Callable:
        def taking_turns(*args):
            self.wait()
            return call(*args)

        return taking_turns

    def run(self, jobs: list[Callable[[], object]]) -> None:
        def one(number: int, job: Callable[[], object]) -> None:
            self.local.number = number
            try:
                job()
            finally:
                with self.ready:
                    self.running -= 1
                    self.ready.notify_all()

        self.running = len(jobs)
        threads = [threading.Thread(target=one, args=each, daemon=True) for each in enumerate(jobs)]
        for thread in threads:
            thread.start()
        while True:
            with self.ready:
                if not self.ready.wait_for(lambda: self.running == 0, 10):
                    raise TimeoutError("a factory stopped answering")
                if not self.waiting:
                    break
                numbers = sorted(self.waiting)
                go = self.waiting.pop(numbers[self.choose(len(numbers))])
                self.running += 1
                go.set()
        for thread in threads:
            thread.join()


def every_order(run: Callable[[Callable[[int], int]], None]) -> int:
    """Run `run` once for each way its choices can go, and count them."""
    path: list[list[int]] = []
    count = 0
    while True:
        depth = 0

        def choose(options: int) -> int:
            nonlocal depth
            if depth == len(path):
                path.append([0, options])
            depth += 1
            return path[depth - 1][0]

        run(choose)
        count += 1
        while path and path[-1][0] + 1 == path[-1][1]:
            path.pop()
        if not path:
            return count
        path[-1][0] += 1


class QuietLauncher:
    def start(self, key):
        pass

    stop = restart = start


class Contention:
    host_class: type[Host]

    def setUp(self):
        patch = mock.patch.dict(os.environ, {f"TOKEN_{user}": user for user in USERS})
        patch.start()
        self.addCleanup(patch.stop)

    def host(self) -> Host:
        host = self.host_class()
        self.addCleanup(lambda: [server.close() for server in host.servers.values()])
        return host

    def factory(self, host: Host, root: str, computer: str, user: str = "me", turns: Turns | None = None):
        tracker = make_tracker(host.settings(user))
        for name in ("comments", "comment", "assign", "add_label") if turns else ():
            setattr(tracker, name, turns.held(getattr(tracker, name)))
        scope = Scope("mine+unassigned", user, frozenset({host.project}), frozenset({"portal"}))
        return Supervisor(tracker, QuietLauncher(), Path(root) / computer, scope=scope)

    def race(self, computers: dict[str, str], choose: Callable[[int], int]) -> None:
        host, turns = self.host(), Turns(choose)
        with tempfile.TemporaryDirectory() as root:
            factories = [self.factory(host, root, name, user, turns) for name, user in computers.items()]
            start = [Action("start", host.key, "")]
            turns.run([lambda sv=sv: sv.apply(start, now=time.time()) for sv in factories])
            holders = [name for name, sv in zip(computers, factories, strict=True) if read_record(sv.state, host.key)]
            self.assertEqual([sv.errors for sv in factories], [[]] * len(factories))
            self.assertEqual(len(holders), 1, [text for *_, text in host.said])
            self.assertEqual(host.labels.count(CLAIMED), 1)
            self.assertEqual(host.assignee, computers[holders[0]])
        for server in host.servers.values():
            server.close()

    def test_two_computers_of_one_person_never_both_claim(self):
        self.assertGreater(every_order(lambda choose: self.race({"laptop": "me", "studio": "me"}, choose)), 20)

    def test_two_people_never_both_claim(self):
        self.assertGreater(every_order(lambda choose: self.race({"mine": "me", "hers": "ann"}, choose)), 20)

    def test_three_computers_of_two_people_never_share_a_ticket(self):
        for seed in range(30):
            with self.subTest(seed=seed):
                self.race({"laptop": "me", "studio": "me", "hers": "ann"}, random.Random(seed).randrange)

    def test_a_released_ticket_is_claimed_by_one_computer_again(self):
        host = self.host()
        with tempfile.TemporaryDirectory() as root:
            laptop, studio, hers = (
                self.factory(host, root, name, user)
                for name, user in (("laptop", "me"), ("studio", "me"), ("hers", "ann"))
            )
            laptop.claim(host.key)
            host.labels.remove(CLAIMED)
            host.assignee = None
            host.say("me", "[factory] released: a person released it.")
            studio.claim(host.key)
            host.labels.remove(CLAIMED)
            with self.assertRaisesRegex(SystemExit, "me claimed it first|assigned|scope"):
                hers.claim(host.key)

    def test_taking_over_a_conversation_never_shares_a_ticket_with_another_computer(self):
        host = self.host()
        with tempfile.TemporaryDirectory() as root:
            laptop, studio = (self.factory(host, root, name) for name in ("laptop", "studio"))
            laptop.claim(host.key)
            with self.assertRaisesRegex(SystemExit, "another computer"):
                studio.conversations.adopt(host.key, [])
            self.assertEqual(read_record(studio.state, host.key), {})

    def test_a_start_planned_before_the_ticket_was_labelled_never_claims_it_again(self):
        host = self.host()
        with tempfile.TemporaryDirectory() as root:
            laptop, studio = (self.factory(host, root, name) for name in ("laptop", "studio"))
            laptop.claim(host.key)
            host.age(2 * studio.lease)
            studio.apply([Action("start", host.key, "")], now=time.time())
            self.assertEqual(read_record(studio.state, host.key), {})

    def test_the_computer_that_took_over_an_expired_claim_still_holds_the_ticket(self):
        host = self.host()
        with tempfile.TemporaryDirectory() as root:
            laptop, studio = (self.factory(host, root, name) for name in ("laptop", "studio"))
            host.say("me", claim_text("me", factory_id(laptop.state)))
            host.age(2 * studio.lease)
            studio.claim(host.key)
            with self.assertRaisesRegex(SystemExit, "another computer"):
                laptop.conversations.adopt(host.key, [])
            self.assertEqual(read_record(laptop.state, host.key), {})

    def test_a_computer_that_slept_while_claiming_leaves_the_ticket_to_the_one_that_took_over(self):
        for how in (lambda sv, key: sv.claim(key), lambda sv, key: sv.conversations.adopt(key, [])):
            host = self.host()
            with tempfile.TemporaryDirectory() as root:
                laptop, studio = (self.factory(host, root, name) for name in ("laptop", "studio"))

                def wake(*args, label=laptop.tracker.add_label, host=host, studio=studio):
                    host.age(2 * studio.lease)
                    studio.claim(host.key)
                    label(*args)

                laptop.tracker.add_label = wake
                with self.assertRaisesRegex(SystemExit, "claimed by someone else just now"):
                    how(laptop, host.key)
                self.assertEqual(read_record(laptop.state, host.key), {})
                self.assertTrue(read_record(studio.state, host.key))
                self.assertIn(CLAIMED, host.labels)

    def test_a_claim_stands_when_the_second_look_fails(self):
        host = self.host()
        with tempfile.TemporaryDirectory() as root:
            laptop = self.factory(host, root, "laptop")

            def label(*args, add=laptop.tracker.add_label):
                add(*args)
                laptop.tracker.comments = mock.Mock(side_effect=ServiceError("down"))

            laptop.tracker.add_label = label
            laptop.claim(host.key)
            self.assertTrue(read_record(laptop.state, host.key))


class GitHubContentionTest(Contention, unittest.TestCase):
    host_class = GitHub


class GitLabContentionTest(Contention, unittest.TestCase):
    host_class = GitLab


class JiraContentionTest(Contention, unittest.TestCase):
    host_class = Jira


if __name__ == "__main__":
    unittest.main()
