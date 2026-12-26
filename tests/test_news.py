"""News in seconds at a low cost: conditional requests, what changed, one ticket tended, and the long-running loop."""

import json
import socket
import tempfile
import threading
import time
import unittest
from contextlib import suppress
from unittest import mock

from factory import board, inbox, line_up, loop
from factory.agent import Runner
from factory.measure import FakeGitHub
from factory.remote import Answers, Rest
from factory.services import make_tracker
from factory.store import Halt, halting, one_pass, read_events, read_record, update_record
from factory.tracker import Budget, MergeRequest, ServiceError
from tests.test_supervisor import ME, SupervisorCase, scope
from tests.test_trackers import FakeService

TOKEN = {"T": "x"}


def github_cfg(url):
    tool = {"kind": "github", "url": url, "token_env": "T"}
    return {"tickets": {**tool, "issues": "o/r", "project": "T"}, "code": {**tool, "projects": {"r": "o/r"}}}


class ConditionalRequestTest(unittest.TestCase):
    def setUp(self):
        self.github = FakeGitHub(1)
        self.addCleanup(self.github.close)
        patch = mock.patch.dict("os.environ", TOKEN)
        patch.start()
        self.addCleanup(patch.stop)

    def test_an_unchanged_answer_is_reused_and_not_counted(self):
        api = Rest(self.github.url, "T")
        first = api.call("GET", "/repos/o/r/issues/1")
        self.assertEqual(api.call("GET", "/repos/o/r/issues/1"), first)
        self.assertEqual(len(self.github.counted), 1)
        self.github.comment(1, "bob", "hello")
        self.assertNotEqual(api.call("GET", "/repos/o/r/issues/1"), first)
        self.assertEqual(len(self.github.counted), 2)

    def test_gets_share_a_connection_and_a_closed_one_is_opened_again(self):
        api = Rest(self.github.url, "T")
        api.call("GET", "/user")
        kept = api.line.open
        api.call("GET", "/repos/o/r")
        self.assertIs(api.line.open, kept)
        kept.sock.shutdown(socket.SHUT_RDWR)
        self.assertEqual(api.call("GET", "/user"), {"login": "me"})

    def test_a_wait_is_noted_and_the_answer_after_it_clears_it(self):
        api = Rest(self.github.url, "T")
        self.github.retry_after = 30
        with self.assertRaises(ServiceError):
            api.call("GET", "/user")
        self.assertGreater(api.budget.wait_until, time.time() + 20)
        self.github.retry_after, self.github.left = 0, 10
        api.call("GET", "/user")
        self.assertTrue(api.budget.low(time.time()))
        self.github.left = 4000
        api.call("GET", "/user")
        self.assertFalse(api.budget.low(time.time()))

    def test_a_glance_changes_only_with_news_and_costs_nothing_without(self):
        tracker = make_tracker(github_cfg(self.github.url))
        watched = {"T-1": [MergeRequest("r", 101, "open", "sha1")]}
        seen = tracker.glance(watched)
        counted = len(self.github.counted)
        self.assertEqual(tracker.glance(watched), seen)
        self.assertEqual(len(self.github.counted), counted)
        for news in (
            lambda: self.github.comment(1, "bob", "on the ticket"),
            lambda: self.github.comment(101, "bob", "on the MR"),
            lambda: self.github.finish_ci(1, "failure"),
            lambda: self.github.merge(1),
        ):
            news()
            after = tracker.glance(watched)
            self.assertNotEqual(after, seen)
            seen = after


class BusyRepoTest(unittest.TestCase):
    def test_ci_is_seen_to_finish_on_an_mr_older_than_the_recent_list(self):
        github = FakeGitHub(2)
        self.addCleanup(github.close)
        with mock.patch.dict("os.environ", TOKEN), mock.patch("factory.github.RECENT", 1):
            tracker = make_tracker(github_cfg(github.url))
            watched = {"T-1": [MergeRequest("r", 101, "open", "sha1")]}
            github.comment(102, "bob", "newer than MR 101")
            seen = tracker.glance(watched)
            github.finish_ci(1, "failure")
            self.assertNotEqual(tracker.glance(watched), seen)


class CacheBoundTest(unittest.TestCase):
    def test_the_least_used_answers_are_dropped_by_count_and_by_size(self):
        answers = Answers(count=3, size=100)
        for name in "abc":
            answers.keep(name, "tag", b"x" * 10)
        answers.get("a")
        answers.keep("d", "tag", b"x" * 10)
        self.assertEqual(list(answers.kept), ["c", "a", "d"])
        answers.keep("e", "tag", b"x" * 90)
        self.assertEqual((list(answers.kept), answers.held), (["d", "e"], 100))
        answers.keep("f", "tag", b"x" * 101)
        answers.keep("e", "", b"x")
        self.assertEqual((list(answers.kept), answers.held), (["d"], 10))

    def test_thousands_of_requests_keep_memory_bounded(self):
        answers = Answers()
        for n in range(5000):
            answers.keep(str(n), "tag", b"x" * 100_000)
        self.assertLessEqual(answers.held, answers.size)
        self.assertEqual(answers.held, sum(len(data) for _, data in answers.kept.values()))


class OtherToolsGlanceTest(unittest.TestCase):
    """Against fakes only: what each tool is asked, and that its stamp follows the news."""

    def setUp(self):
        patch = mock.patch.dict("os.environ", TOKEN)
        patch.start()
        self.addCleanup(patch.stop)

    def serve(self, routes):
        service = FakeService(routes, "Authorization")
        self.addCleanup(service.close)
        return service.url

    def follows(self, tracker, watched, *changes):
        seen = tracker.glance(watched)
        for change in changes:
            self.assertEqual(tracker.glance(watched), seen)
            change()
            self.assertNotEqual(after := tracker.glance(watched), seen)
            seen = after

    def test_gitlab(self):
        issue = {"iid": 1, "updated_at": "a"}
        mr = {"iid": 7, "updated_at": "a"}
        runs = []
        url = self.serve({
            ("GET", r"/api/v4/projects/o/r/issues"): lambda m, q, b: [issue],
            ("GET", r"/api/v4/projects/o/r/merge_requests"): lambda m, q, b: [mr],
            ("GET", r"/api/v4/projects/o/r/pipelines"): lambda m, q, b: runs,
        })
        tool = {"kind": "gitlab", "url": url, "token_env": "T"}
        tracker = make_tracker(
            {"tickets": {**tool, "issues": "o/r", "project": "T"}, "code": {**tool, "projects": {"r": "o/r"}}}
        )
        self.follows(
            tracker,
            {"T-1": [MergeRequest("r", 7, "open", "abc")]},
            lambda: issue.update(updated_at="b"),
            lambda: mr.update(updated_at="b"),
            lambda: runs.append({"id": 3, "sha": "abc", "ref": "ai/T-1", "status": "failed"}),
        )

    def test_jira_and_bitbucket(self):
        issue = {"key": "T-1", "fields": {"updated": "a"}}
        pull = {"id": 7, "updatedDate": 1, "properties": {"commentCount": 0}}
        builds = []
        url = self.serve({
            ("GET", r"/rest/api/2/search"): lambda m, q, b: {"issues": [issue]},
            ("GET", r"/rest/api/latest/projects/o/repos/r/pull-requests"): lambda m, q, b: {"values": [pull]},
            ("GET", r"/rest/build-status/latest/commits/abc"): lambda m, q, b: {"values": builds, "isLastPage": True},
        })
        tracker = make_tracker({
            "tickets": {"kind": "jira", "url": url, "token_env": "T", "repo_field": "f"},
            "code": {"kind": "bitbucket", "url": url, "token_env": "T", "projects": {"r": "o/r"}},
        })
        self.follows(
            tracker,
            {"T-1": [MergeRequest("r", 7, "open", "abc")]},
            lambda: issue["fields"].update(updated="b"),
            lambda: pull["properties"].update(commentCount=1),
            lambda: builds.append({"key": "ci", "state": "FAILED"}),
        )

    def test_bitbucket_cloud(self):
        issue = {"key": "T-1", "fields": {"updated": "a"}}
        pull = {"id": 7, "updated_on": "a", "comment_count": 0}
        builds = []
        url = self.serve({
            ("GET", r"/rest/api/2/search"): lambda m, q, b: {"issues": [issue]},
            ("GET", r"/repositories/o/r/pullrequests"): lambda m, q, b: {"values": [pull]},
            ("GET", r"/repositories/o/r/commit/abc/statuses"): lambda m, q, b: {"values": builds},
        })
        tracker = make_tracker({
            "tickets": {"kind": "jira", "url": url, "token_env": "T", "repo_field": "f"},
            "code": {"kind": "bitbucket-cloud", "url": url, "token_env": "T", "projects": {"r": "o/r"}},
        })
        self.follows(
            tracker,
            {"T-1": [MergeRequest("r", 7, "open", "abc")]},
            lambda: issue["fields"].update(updated="b"),
            lambda: pull.update(comment_count=1),
            lambda: builds.append({"key": "ci", "state": "FAILED"}),
        )


class LoopCase(SupervisorCase):
    def setUp(self):
        super().setUp()
        self.sv = self.make(scope(), max_tickets=2)
        self.reconcile(0)
        self.config = self.dir / "factory.toml"
        self.config.write_text("[supervisor]\n")
        self.loop = loop.Loop(str(self.config), lambda _: self.sv)

    def comment(self, key):
        data = self.tickets()
        data[key].setdefault("comments", []).append({"at": time.time(), "author": "bob", "text": f"news on {key}"})
        self.write_tickets(data)

    def news(self, key):
        return [
            e["text"] for _, e in inbox.pending(self.sv.state, key) if e["kind"] == "comment" and e["author"] == "bob"
        ]


class TendTest(LoopCase):

    def test_a_persons_comment_is_logged_as_a_correction(self):
        data = self.tickets()
        data["A-1"].setdefault("comments", []).append({"at": time.time(), "author": ME, "text": "not that one"})
        self.write_tickets(data)
        self.sv.tend("A-1")
        logged = [(e["kind"], e["key"]) for e in read_events(self.sv.state, 0)]
        self.assertEqual(logged.count(("correction", "A-1")), 1)

    def test_a_comment_read_again_after_a_failed_poll_is_logged_once(self):
        data = self.tickets()
        data["A-1"].setdefault("comments", []).append({"at": time.time(), "author": ME, "text": "not that one"})
        self.write_tickets(data)
        with mock.patch("factory.watcher.write_watch", side_effect=OSError("disk full")), suppress(OSError):
            self.sv.tend("A-1")
        self.sv.tend("A-1")
        logged = [e["kind"] for e in read_events(self.sv.state, 0)]
        self.assertEqual(logged.count("correction"), 1)

    def test_only_the_ticket_asked_for_is_looked_at(self):
        self.comment("A-1")
        self.comment("A-2")
        self.sv.tend("A-1")
        self.assertEqual((self.news("A-1"), self.news("A-2")), (["news on A-1"], []))

    def test_it_gives_way_while_a_command_holds_the_lock(self):
        with one_pass(self.sv.state):
            self.assertIsNone(self.sv.tend("A-1"))
        self.sv.set_halt(Halt(all=True))
        with halting(self.sv.control):
            self.assertIsNone(self.sv.tend("A-1"))
        self.assertNotIn(("stop", "A-1"), self.launcher.calls)


class LoopTest(LoopCase):
    def test_a_change_is_tended_at_the_next_look(self):
        now = time.time()
        self.loop.step(now)
        self.loop.next_pass = now + 3600
        self.loop.next_look = 0
        self.loop.step(now)
        with mock.patch.object(self.sv, "reconcile", side_effect=AssertionError("no pass of all tickets")):
            self.comment("A-2")
            self.loop.next_look = 0
            self.loop.step(now + 10)
        self.assertEqual(self.news("A-2"), ["news on A-2"])

    def test_an_agent_that_ends_its_run_and_a_halt_are_acted_on_at_the_next_step(self):
        now = time.time()
        self.loop.step(now)
        self.loop.next_pass = self.loop.next_look = now + 3600
        self.comment("A-1")
        update_record(self.sv.state, "A-1", lambda r: r.update(last_wake=now))
        self.loop.step(now + 1)
        self.assertEqual(self.news("A-1"), ["news on A-1"])
        self.sv.set_halt(Halt(tickets=["A-2"]))
        self.loop.step(now + 2)
        self.assertTrue(read_record(self.sv.state, "A-2")["halted"])

    def test_a_ticket_put_in_line_brings_the_next_pass_forward_only_when_there_is_room(self):
        now = time.time()
        for room, soon in ((2, False), (3, True)):
            with self.subTest(room):
                self.sv.claims.max_tickets = room
                line_up.drop(self.sv.control, "A-3")
                self.loop.step(now)
                self.loop.next_pass = self.loop.next_look = now + 3600
                line_up.add(self.sv.control, "A-3")
                self.loop.step(now + 1)
                self.assertEqual(self.loop.next_pass < now + 10, soon)

    def test_an_error_in_any_one_look_does_not_end_it(self):
        now = time.time()
        for target, name in ((self.sv, "reconcile"), (self.sv.watcher, "glance"), (self.sv, "follow_halt")):
            with self.subTest(name), mock.patch.object(target, name, side_effect=RuntimeError("boom")):
                self.loop.next_pass, self.loop.next_look = (0, 0) if name == "reconcile" else (now + 3600, 0)
                self.loop.halted = -1
                self.loop.step(now)
        self.comment("A-1")
        self.loop.next_pass = 0
        self.loop.step(now + 120)
        self.assertEqual(self.news("A-1"), ["news on A-1"])

    def test_settings_that_stop_loading_keep_the_last_ones(self):
        now = time.time()
        self.loop.step(now)
        self.config.write_text("[supervisor\n")
        self.loop.step(now + 1)
        self.assertIs(self.loop.sv, self.sv)

    def test_a_command_gets_the_lock_soon_while_the_loop_is_busy(self):
        got = []

        def command():
            began = time.monotonic()
            with one_pass(self.sv.state):
                got.append(time.monotonic() - began)

        def slow(key):
            with one_pass(self.sv.state, wait=False) as mine:
                if mine:
                    time.sleep(0.3)
                return [] if mine else None

        self.loop.step()
        self.loop.next_pass = self.loop.next_look = time.time() + 3600
        with mock.patch.object(self.sv, "tend", side_effect=slow):
            runner = threading.Thread(target=self.loop.run)
            self.loop.pending = dict.fromkeys(map(str, range(50)))
            runner.start()
            time.sleep(0.1)
            waiting = threading.Thread(target=command)
            waiting.start()
            waiting.join(5)
            self.loop.stop()
            runner.join(5)
        self.assertLess(got[0], 1)

    def test_it_slows_down_near_the_limit_says_so_and_speeds_up_again(self):
        now = time.time()
        low = [("GitHub", Budget(left=10, limit=5000))]
        with mock.patch.object(self.tracker, "budgets", return_value=low):
            self.loop.step(now)
            self.assertGreater(self.loop.next_pass, now + 100)
            said = [p["text"] for p in json.loads((self.sv.state / "health.json").read_text())["problems"]]
            self.assertIn("GitHub is near its request limit, so the factory looks less often", said)
        self.loop.next_pass = 0
        self.loop.step(now + 1)
        self.assertLess(self.loop.next_pass, now + 100)
        self.assertEqual(json.loads((self.sv.state / "health.json").read_text())["problems"], [])

    def test_told_to_wait_it_asks_nothing(self):
        waiting = [("GitHub", Budget(wait_until=time.time() + 60))]
        self.loop.pending = {"A-1": None}
        with (
            mock.patch.object(self.tracker, "budgets", return_value=waiting),
            mock.patch.object(self.sv, "reconcile") as reconcile,
            mock.patch.object(self.sv, "tend") as tend,
            mock.patch.object(self.sv, "look_at_heads") as heads,
            mock.patch.object(self.tracker, "glance") as glance,
        ):
            for _ in range(3):
                self.loop.step()
        for asked in (reconcile, tend, heads, glance):
            asked.assert_not_called()
        self.assertEqual(list(self.loop.pending), ["A-1"])
        self.assertGreater(self.loop.next_pass, time.time() + 30)

    def test_a_wait_outlasts_reading_the_settings_again(self):
        now = time.time()
        later = [("GitHub", Budget(wait_until=now + 7200))]
        loads = []

        def load(_):
            loads.append(self.make(scope()))
            return loads[-1]

        self.loop.load = load
        self.loop.step(now)
        self.loop.sv.carried = later
        self.loop.step(now + loop.RELOAD_SECONDS + 1)
        self.assertEqual(len(loads), 2)
        self.assertEqual(self.loop._waits(loads[-1], now + loop.RELOAD_SECONDS + 1), [now + 7200])

    def test_factories_in_two_folders_keep_different_offsets(self):
        other = loop.Loop(str(self.config), lambda _: self.make(scope()))
        self.loop.step()
        with mock.patch.object(self, "dir", self.dir / "other"):
            other.step()
        self.assertNotEqual(self.loop.phase, other.phase)


class SideBySideTest(unittest.TestCase):
    def test_a_second_board_takes_another_port(self):
        with socket.socket() as taken:
            taken.bind(("127.0.0.1", 0))
            taken.listen()
            port = taken.getsockname()[1]
            example = "factory/factory.example.toml"
            with mock.patch.object(board, "PORT", port), mock.patch.object(board.Setup, "watch"):
                server, link = board.make_board(board.Sources.from_config(example), example, port, 5)
            server.server_close()
        self.assertNotIn(f":{port}/", link)


class AgentNapTest(unittest.TestCase):
    def test_news_ends_a_long_sleep_at_once(self):
        with tempfile.TemporaryDirectory() as state:
            runner = Runner("A-1", state, 1, {"sleep_seconds": 30})
            marks = runner._marks()
            timer = threading.Timer(0.3, inbox.enqueue, (state, "A-1", "user", "hello"))
            timer.start()
            began = time.monotonic()
            runner._sleep(marks)
            timer.join()
        self.assertLess(time.monotonic() - began, 3)


if __name__ == "__main__":
    unittest.main()
