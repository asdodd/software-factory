import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from factory import inbox, recurring, recurring_run, turns
from factory.agent import Outcome, Runner
from factory.board_views import recurring_html
from factory.store import Halt, read_record, update_record, write_halt, write_record
from factory.supervisor import Supervisor
from factory.tracker import CLAIMED, READY, FileTracker, Scope

ME = "me"
AGENT = """
import json, re, subprocess, sys
prompt = sys.argv[1]
if "You can only read" in prompt:
    found = [{"repo": "portal", "title": "Split the big module", "plan": "Move the parser out."},
             {"repo": "portal", "title": "split the BIG module", "plan": "The same again."},
             {"repo": "elsewhere", "title": "Not a repo of this task", "plan": "No."},
             {"repo": "portal", "title": "Drop dead code", "plan": "Remove the unused helper."}]
    print(json.dumps({"result": "Here they are:\\n" + json.dumps(found)}))
else:
    clone, branch = re.search(r"change in (\\S+), which is on branch (\\S+)\\. ", prompt).groups()
    if "Drop dead code" not in prompt:
        git = ["git", "-C", clone, "-c", "user.name=a", "-c", "user.email=a@example.com"]
        subprocess.run([*git, "commit", "-q", "--allow-empty", "-m", "change"], check=True)
        subprocess.run([*git, "push", "-q", "origin", branch], check=True)
    print("{}")
"""


def git(*args):
    subprocess.run(
        ["git", "-c", "user.name=a", "-c", "user.email=a@example.com", *map(str, args)], check=True, capture_output=True
    )


class Launcher:
    def __init__(self):
        self.calls = []

    def start(self, key):
        self.calls.append(("start", key))

    def stop(self, key):
        self.calls.append(("stop", key))


class RecurringCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.state = self.dir / "state"
        self.tracker_path = self.dir / "tracker.json"
        self.tracker_path.write_text(json.dumps({"tickets": {}}))
        self.tracker = FileTracker(self.tracker_path, ME)
        self.launcher = Launcher()
        self.sv = Supervisor(
            self.tracker,
            self.launcher,
            self.state,
            scope=Scope("mine", ME, frozenset({"portal"}), frozenset({"portal"})),
        )

    def tearDown(self):
        self.tmp.cleanup()

    def add(self, **given):
        self.sv.recurring.command({"do": "add", "ask": "small debt", "repos": "portal", **given})
        return recurring.read_tasks(self.state)[-1]

    def item(self, task, **more):
        item = recurring.Item(
            id="ab12",
            task=task["id"],
            repo="portal",
            title="Drop dead code",
            plan="Remove it.",
            state="new",
            at=1.0,
            **more,
        )
        recurring.write_item(self.state, item)
        return item

    def data(self):
        return json.loads(self.tracker_path.read_text())


class TaskTest(RecurringCase):
    def test_a_task_is_saved_edited_and_removed(self):
        task = self.add()
        self.assertEqual((task["every_days"], task["output"], task["max_open"], task["on"]), (7, "suggest", 5, True))
        self.sv.recurring.command({"do": "edit", "id": task["id"], "every_days": "2", "on": ""})
        self.assertEqual(recurring.read_tasks(self.state)[0], {**task, "every_days": 2, "on": False})
        self.sv.recurring.command({"do": "remove", "id": task["id"]})
        self.assertEqual(recurring.read_tasks(self.state), [])

    def test_a_task_that_names_no_known_repo_or_no_work_is_refused(self):
        for given, why in (
            ({"repos": "billing"}, "repos"),
            ({"ask": " "}, "look for"),
            ({"every_days": 0}, "every"),
            ({"output": "merge"}, "output"),
        ):
            with self.assertRaisesRegex(SystemExit, why):
                self.add(**given)

    def test_a_paused_task_says_so_instead_of_promising_a_run(self):
        task = self.add(on="")
        with self.assertRaisesRegex(SystemExit, "paused"):
            self.sv.recurring.command({"do": "run", "id": task["id"]})

    def test_due_by_time_capped_by_open_items_and_run_on_request(self):
        task = self.add(max_open=1)
        now = time.time()
        self.assertTrue(recurring.has_work(self.state, task, now))
        recurring.write_run(self.state, task["id"], {"last": now})
        self.assertFalse(recurring.has_work(self.state, task, now + 6 * recurring.DAY))
        self.assertTrue(recurring.has_work(self.state, task, now + 30 * recurring.DAY))
        self.sv.recurring.command({"do": "run", "id": task["id"]})
        self.assertTrue(recurring.has_work(self.state, task, now))
        self.item(task)
        self.assertFalse(recurring.has_work(self.state, task, now + 30 * recurring.DAY))

    def test_a_pass_starts_due_runs_unless_halted_or_a_ticket_waits(self):
        task = self.add()
        key = recurring.PREFIX + task["id"]
        write_record(self.state, "portal-1", {"queued": 1.0, "heartbeat": time.time()})
        self.sv.tend_recurring()
        self.assertEqual(self.launcher.calls, [])
        self.assertIsNone(turns.spare(self.state, "", 2, 0))
        update_record(self.state, "portal-1", lambda r: r.pop("queued"))
        write_halt(self.state, Halt(repos=["portal"]))
        self.sv.tend_recurring()
        with recurring.running_lock(self.state, task["id"]):
            self.sv.tend_recurring()
        write_halt(self.state, Halt())
        self.sv.tend_recurring()
        self.assertEqual(self.launcher.calls, [("stop", key), ("start", key)])


class TicketTest(RecurringCase):
    def test_a_built_branch_becomes_one_claimed_ticket_and_the_agent_is_told_how_to_deliver(self):
        item = self.item(self.add(output="branch"), branch="ai/recur-ab12")
        said = self.sv.recurring.command({"do": "ticket", "item": item["id"], "as": "branch"})
        self.assertEqual(said, "Made portal-1 and claimed it.")
        ticket = self.data()["tickets"]["portal-1"]
        self.assertEqual((ticket["assignee"], sorted(ticket["labels"])), (ME, sorted([CLAIMED, READY])))
        self.assertEqual(self.data()["moved"], [["portal", "ai/recur-ab12", "ai/portal-1"]])
        self.assertEqual(self.launcher.calls, [("start", "portal-1")])
        self.assertEqual(recurring.read_item(self.state, "ab12")["state"], "ticket")
        with self.assertRaisesRegex(SystemExit, "already dealt with"):
            self.sv.recurring.command({"do": "ticket", "item": "ab12", "as": "mr"})
        told = []

        def converse(prompt, *_):
            told.append(prompt)
            raise KeyboardInterrupt

        runner = Runner("portal-1", self.state, 1, {"tickets_dir": str(self.dir / "tickets")})
        with mock.patch.object(runner, "_converse", converse), self.assertRaises(KeyboardInterrupt):
            runner.wake([event for _, event in inbox.pending(self.state, "portal-1")])
        self.assertIn("push the branch and open no MR", told[0])
        self.assertTrue(read_record(self.state, "portal-1"))

    def test_a_move_that_failed_is_finished_on_the_same_ticket(self):
        item = self.item(self.add(output="branch"), branch="ai/recur-ab12")
        with (
            mock.patch.object(self.tracker, "move_branch", side_effect=RuntimeError("down")),
            self.assertRaises(RuntimeError),
        ):
            self.sv.recurring.ticket(item["id"], "mr")
        self.sv.recurring.ticket(item["id"], "mr")
        self.assertEqual(list(self.data()["tickets"]), ["portal-1"])
        self.assertEqual(len(self.data()["moved"]), 1)

    def test_a_draft_task_makes_its_ticket_on_a_pass_and_other_tasks_do_not(self):
        self.item(self.add(output="branch"), branch="ai/recur-ab12")
        self.sv.reconcile()
        self.assertEqual(self.data()["tickets"], {})
        recurring.write_item(
            self.state, {**recurring.read_item(self.state, "ab12"), "task": self.add(output="draft_mr")["id"]}
        )
        self.sv.reconcile()
        self.assertEqual(list(self.data()["tickets"]), ["portal-1"])
        self.assertEqual(recurring.delivery(self.state, "portal-1"), "draft")

    def test_dismissing_deletes_the_branch_and_keeps_the_title_as_known(self):
        item = self.item(self.add(), branch="ai/recur-ab12")
        self.sv.recurring.command({"do": "dismiss", "item": item["id"]})
        self.assertEqual(self.data()["deleted"], [["portal", "ai/recur-ab12"]])
        self.assertEqual(recurring.read_item(self.state, "ab12")["state"], "dismissed")


class RunTest(RecurringCase):
    def setUp(self):
        super().setUp()
        remote = self.dir / "remote.git"
        git("init", "-q", "--bare", "-b", "main", remote)
        git("clone", "-q", remote, self.dir / "repos" / "portal")
        git("-C", self.dir / "repos" / "portal", "commit", "-q", "--allow-empty", "-m", "first")
        git("-C", self.dir / "repos" / "portal", "push", "-q", "origin", "HEAD:main")
        self.remote = remote
        script = self.dir / "agent.py"
        script.write_text(AGENT)
        command = [sys.executable, str(script), "{prompt}"]
        self.cfg = {
            "supervisor": {
                "state_dir": str(self.state),
                "control_dir": str(self.state),
                "max_agents": 1,
                "max_per_model": 0,
            },
            "agent": {"suggest": command, "first": command, "model_args": []},
        }

    def run_task(self, task):
        one = recurring_run.Recurring(task["id"], self.cfg, self.dir)
        with mock.patch.dict(os.environ, {"GIT_CONFIG_GLOBAL": os.devnull}):
            while one.step():
                pass

    def branches(self):
        return subprocess.run(
            ["git", "-C", str(self.remote), "branch", "--format=%(refname:short)"], capture_output=True, text=True
        ).stdout.split()

    def test_a_suggestions_run_lists_new_work_and_leaves_nothing_behind(self):
        task = self.add()
        self.run_task(task)
        self.assertEqual(
            [one["title"] for one in recurring.items(self.state)], ["Split the big module", "Drop dead code"]
        )
        self.assertEqual(self.branches(), ["main"])
        self.assertEqual(list((self.dir / "worktrees").iterdir()), [])
        self.sv.recurring.command({"do": "run", "id": task["id"]})
        self.run_task(task)
        self.assertEqual(len(recurring.items(self.state)), 2)

    def test_a_branch_run_pushes_each_item_and_gives_up_on_one_after_two_tries(self):
        task = self.add(output="branch")
        for _ in range(3):
            self.run_task(task)
            recurring.write_run(self.state, task["id"], {**recurring.read_run(self.state, task["id"]), "retry_at": 0})
        found = {one["title"]: one for one in recurring.items(self.state)}
        built, failed = found["Split the big module"], found["Drop dead code"]
        self.assertEqual(self.branches(), [built["branch"], "main"])
        self.assertEqual((failed.get("branch"), failed["tries"]), (None, 2))
        self.assertEqual(failed["error"], "the run ended without pushing its branch")
        page = recurring_html(recurring.read_tasks(self.state), recurring.items(self.state), {}, set())
        self.assertIn("Delete Branch", page)
        self.assertIn("could not be built", page)
        self.assertEqual(self.data()["tickets"], {})

    def test_a_halted_task_does_not_run(self):
        task = self.add()
        write_halt(self.state, Halt(all=True))
        self.run_task(task)
        self.assertEqual(recurring.items(self.state), [])

    def test_a_placeholder_model_is_counted_under_the_name_the_run_uses(self):
        self.cfg["supervisor"].update(max_agents=2, max_per_model=1)
        self.cfg["agent"]["models"] = {"work": "<standard model>"}
        task = self.add()
        with turns.spare(self.state, "", 2, 1):
            self.run_task(task)
        self.assertEqual(recurring.items(self.state), [])

    def test_a_run_stopped_by_a_halt_records_no_error(self):
        task = self.add()
        one = recurring_run.Recurring(task["id"], self.cfg, self.dir)

        def stopped(*_):
            one.stop()
            return Outcome(-15)

        with mock.patch.object(one, "_ask", stopped):
            self.assertFalse(one.step())
        self.assertEqual(recurring.read_run(self.state, task["id"]), {})

    def test_a_branch_pushed_after_its_item_was_dismissed_is_deleted(self):
        task = self.add(output="branch")
        item = self.item(task)
        one = recurring_run.Recurring(task["id"], self.cfg, self.dir)
        ask = one._ask

        def dismissed_meanwhile(*args):
            self.sv.recurring.command({"do": "dismiss", "item": item["id"]})
            return ask(*args)

        item = {**item, "title": "Split it"}
        recurring.write_item(self.state, item)
        with (
            mock.patch.object(one, "_ask", dismissed_meanwhile),
            mock.patch.dict(os.environ, {"GIT_CONFIG_GLOBAL": os.devnull}),
        ):
            one.build(item)
        self.sv.reconcile()
        self.assertEqual(self.data()["deleted"], [["portal", "ai/recur-ab12"]])
        self.assertEqual(recurring.read_item(self.state, "ab12")["branch"], "")

    def test_a_compare_link_for_each_code_host(self):
        link = recurring_run.compare_link
        self.assertEqual(link("git@github.com:o/r.git", "ai/x", "github"), "https://github.com/o/r/compare/ai/x")
        self.assertEqual(
            link("https://git.example.com/g/r", "ai/x", "gitlab"), "https://git.example.com/g/r/-/compare/HEAD...ai/x"
        )
        self.assertEqual(link("/tmp/remote.git", "ai/x", "github"), "")
