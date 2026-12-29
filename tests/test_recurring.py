import json
import os
import re
import subprocess
import sys
import tempfile
import time
import unittest
from datetime import datetime
from pathlib import Path
from unittest import mock

from factory import inbox, recurring, recurring_run, sign_in, turns
from factory.agent import Outcome, Runner
from factory.board_views import recurring_html
from factory.extra_task_ideas import IDEAS
from factory.store import Halt, read_record, update_record, write_halt, write_record
from factory.supervisor import Supervisor
from factory.tracker import CLAIMED, READY, FileTracker, Scope

ME = "me"
WEEK = {"kind": "every", "n": 7, "unit": "days"}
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


class ViewTest(unittest.TestCase):
    def test_backticks_in_a_plan_are_code_and_the_rest_stays_text(self):
        item = recurring.Item(
            id="a", task="gone", repo="portal", title="T", plan="Use `<b>` not ```\nold()\n```", state="new", at=1.0
        )
        page = recurring_html([], [item], {}, set(), frozenset(), 0)
        self.assertIn("Use <code>&lt;b&gt;</code> not <code>old()\n</code>", page)
        self.assertIn("From a removed task", page)


class TaskTest(RecurringCase):
    def test_a_task_is_saved_edited_and_removed(self):
        task = self.add()
        self.assertEqual((task["schedule"], task["output"], task["max_open"], task["on"]), (WEEK, "suggest", 5, True))
        two = {"kind": "every", "n": "2", "unit": "hours"}
        self.sv.recurring.command({"do": "edit", "id": task["id"], "schedule": two, "on": ""})
        saved = recurring.read_tasks(self.state)[0]
        self.assertEqual(saved, {**task, "schedule": {**two, "n": 2}, "on": False, "since": saved["since"]})
        self.sv.recurring.command({"do": "remove", "id": task["id"]})
        self.assertEqual(recurring.read_tasks(self.state), [])

    def test_a_task_that_names_no_known_repo_or_no_work_is_refused(self):
        for given, why in (
            ({"repos": "billing"}, "repos"),
            ({"ask": " "}, "look for"),
            ({"schedule": {"kind": "every", "n": 0, "unit": "days"}}, "every"),
            ({"schedule": {"kind": "every", "n": 1, "unit": "years"}}, "every"),
            ({"schedule": {"kind": "every", "n": 2.7, "unit": "days"}}, "whole number"),
            ({"schedule": {"kind": "weekly", "days": [], "at": "09:00"}}, "day of the week"),
            ({"schedule": {"kind": "weekly", "days": [7], "at": "09:00"}}, "day of the week"),
            ({"schedule": {"kind": "weekly", "days": [0], "at": "25:00"}}, "time of day"),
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


def at(*when):
    return datetime(*when).timestamp()


class ScheduleTest(RecurringCase):
    def setUp(self):
        super().setUp()
        zone = mock.patch.dict(os.environ, {"TZ": "America/Chicago"})
        zone.start()
        time.tzset()
        self.addCleanup(time.tzset)
        self.addCleanup(zone.stop)

    def task(self, schedule, since=0.0):
        return {**self.add(), "schedule": schedule, "since": since}

    def test_every_counts_elapsed_time_from_the_last_run(self):
        task = self.task({"kind": "every", "n": 3, "unit": "hours"})
        self.assertEqual(recurring.next_run(task, {"last": 1000.0}), 1000 + 3 * 3600)
        self.assertLess(recurring.next_run(task, {}), time.time())

    def test_a_new_weekly_task_waits_for_its_first_time(self):
        monday = {"kind": "weekly", "days": [0], "at": "09:00"}
        task = self.task(monday, since=at(2026, 12, 21, 9, 30))
        self.assertEqual(recurring.next_run(task, {}), at(2026, 12, 28, 9))
        self.assertFalse(recurring.due(self.state, task, at(2026, 12, 28, 8, 59)))
        self.assertTrue(recurring.due(self.state, task, at(2026, 12, 28, 9)))

    def test_weekly_runs_once_for_all_the_times_it_missed(self):
        task = self.task({"kind": "weekly", "days": [0, 3], "at": "09:00"})
        recurring.write_run(self.state, task["id"], {"last": at(2026, 12, 7, 9)})
        now = at(2026, 12, 25, 12)
        self.assertTrue(recurring.due(self.state, task, now))
        recurring.write_run(self.state, task["id"], {"last": now})
        self.assertFalse(recurring.due(self.state, task, now + 60))
        self.assertEqual(recurring.next_run(task, {"last": now}), at(2026, 12, 28, 9))

    def test_weekly_keeps_the_clock_time_when_daylight_saving_starts_and_ends(self):
        sunday = {"kind": "weekly", "days": [6], "at": "09:00"}
        task = self.task(sunday)
        for before, after, hours in (
            ((2027, 3, 7, 9), (2027, 3, 14, 9), 167),
            ((2027, 10, 31, 9), (2027, 11, 7, 9), 169),
        ):
            found = recurring.next_run(task, {"last": at(*before)})
            self.assertEqual(found, at(*after))
            self.assertEqual(found - at(*before), hours * 3600)

    def test_a_time_the_clock_skips_or_repeats_runs_once_that_day(self):
        for day, then, clock in (((2027, 3, 14), (2027, 3, 21), "02:30"), ((2027, 11, 7), (2027, 11, 14), "01:30")):
            task = self.task({"kind": "weekly", "days": [6], "at": clock})
            first = recurring.next_run(task, {"last": at(*day, 0)})
            self.assertEqual(datetime.fromtimestamp(first).date(), datetime(*day).date())
            after = recurring.next_run(task, {"last": first})
            self.assertEqual(datetime.fromtimestamp(after).date(), datetime(*then).date())

    def test_a_manual_task_runs_only_when_asked(self):
        task = self.add(schedule={"kind": "manual"})
        self.assertFalse(recurring.has_work(self.state, task, time.time()))
        self.sv.recurring.command({"do": "run", "id": task["id"]})
        self.assertTrue(recurring.has_work(self.state, task, time.time()))


class OldTaskTest(RecurringCase):
    OLD = {
        "tasks": [{
            "id": "t1",
            "ask": "debt",
            "repos": ["portal"],
            "every_days": 3,
            "output": "branch",
            "max_open": 2,
            "on": True,
        }]
    }

    def setUp(self):
        super().setUp()
        self.path = self.state / "recurring.json"
        self.state.mkdir(exist_ok=True)
        self.text = json.dumps(self.OLD)
        self.path.write_text(self.text)
        self.kept = self.state / "recurring.json.before-schedules"

    def test_it_keeps_its_schedule_and_reading_it_changes_nothing(self):
        (task,) = recurring.read_tasks(self.state)
        self.assertEqual(task["schedule"], {"kind": "every", "n": 3, "unit": "days"})
        recurring.write_run(self.state, "t1", {"last": 1000.0})
        self.assertEqual(recurring.next_run(task, recurring.read_run(self.state, "t1")), 1000 + 3 * recurring.DAY)
        self.assertEqual(self.path.read_text(), self.text)
        self.assertFalse(self.kept.exists())

    def test_one_copy_of_the_old_file_is_kept_and_never_overwritten(self):
        self.sv.recurring.command({"do": "edit", "id": "t1", "on": ""})
        self.assertEqual(self.kept.read_text(), self.text)
        self.assertIn("schedule", json.loads(self.path.read_text())["tasks"][0])
        self.path.write_text(json.dumps({"tasks": [{**self.OLD["tasks"][0], "ask": "later"}]}))
        self.sv.recurring.command({"do": "edit", "id": "t1", "on": "yes"})
        self.assertEqual(self.kept.read_text(), self.text)


class RewordTest(RecurringCase):
    def reword(self, **given):
        return self.sv.recurring.command({"do": "reword", "item": "ab12", "title": "New", "plan": "Do  it.", **given})

    def test_the_ticket_gets_the_edited_text_and_the_old_title_stays_known(self):
        self.item(self.add())
        self.assertEqual(self.reword(), "Saved.")
        self.reword(title="Newer")
        saved = recurring.read_item(self.state, "ab12")
        self.assertEqual((saved["title"], saved["plan"], saved["found_as"]), ("Newer", "Do  it.", "Drop dead code"))
        self.sv.recurring.command({"do": "ticket", "item": "ab12", "as": "mr"})
        ticket = self.data()["tickets"]["portal-1"]
        self.assertEqual(ticket["title"], "Newer")
        self.assertIn("Do  it.", ticket["text"])

    def test_refused_once_built_being_built_given_a_ticket_or_left_empty(self):
        task = self.add(output="branch")
        for more, why in (({"branch": "ai/recur-ab12"}, "already built"), ({"ticket": "portal-1"}, "being made")):
            self.item(task, **more)
            with self.assertRaisesRegex(SystemExit, why):
                self.reword()
        self.item(task)
        with recurring.running_lock(self.state, "ab12"), self.assertRaisesRegex(SystemExit, "being built now"):
            self.reword()
        with self.assertRaisesRegex(SystemExit, "title and a plan"):
            self.reword(plan=" ")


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
        self.assertEqual(recurring.read_run(self.state, task["id"])["found"], 2)
        for item in recurring.items(self.state):
            self.sv.recurring.command(
                {"do": "reword", "item": item["id"], "title": f"Other {item['id']}", "plan": "Changed."}
            )
        self.sv.recurring.command({"do": "run", "id": task["id"]})
        self.run_task(task)
        self.assertEqual(len(recurring.items(self.state)), 2)
        self.assertEqual(recurring.read_run(self.state, task["id"])["found"], 0)

    def test_a_suggestions_run_can_read_the_last_commits_with_the_files_they_changed(self):
        clone = self.dir / "repos" / "portal"
        (clone / "test_login.py").write_text("x\n")
        git("-C", clone, "add", ".")
        git("-C", clone, "commit", "-q", "-m", "Retry the login test")
        git("-C", clone, "push", "-q", "origin", "HEAD:main")
        seen = self.dir / "seen.txt"
        script = self.dir / "reader.py"
        script.write_text(
            "import pathlib, re, sys\n"
            "path = re.search(r'commits of the last weeks: (\\S+)', sys.argv[1])[1]\n"
            f"pathlib.Path({str(seen)!r}).write_text(pathlib.Path(path).read_text())\n"
            "print('[]')\n"
        )
        self.cfg["agent"]["suggest"] = [sys.executable, str(script), "{prompt}"]
        self.run_task(self.add())
        self.assertRegex(seen.read_text(), r"Retry the login test\s+test_login\.py")
        self.assertEqual(list((self.dir / "worktrees").iterdir()), [])

    def test_a_task_idea_runs_the_batch_retro_on_the_corrections_the_retro_records(self):
        asks = [ask for _, ask, _ in IDEAS if "batch retro" in ask]
        self.assertEqual(len(asks), 1)
        skill = Path(__file__).parent.parent / ".claude/skills/retro/SKILL.md"
        self.assertIn("the retro skill that comes with the factory", asks[0])
        for shared in ("state/corrections.tsv", "recurring task"):
            self.assertIn(shared, asks[0])
            self.assertIn(shared, " ".join(skill.read_text().split()))
        self.assertIn("First add a line to `state/corrections.tsv`", " ".join(skill.read_text().split()))

    def test_no_task_idea_needs_a_path_that_only_the_kit_has(self):
        ours = re.compile(
            r"(\.claude|\.software-factory|state|tickets|repo_profiles|factory|hooks|evals|repos|worktrees|builds)/"
            r"|factory\.toml"
        )
        for name, ask, _ in IDEAS:
            for sentence in re.split(r"(?<=\.) ", ask):
                paths = len(ours.findall(sentence))
                if paths:
                    with self.subTest(name, sentence=sentence):
                        self.assertIn("each if there is one" if paths > 1 else "if there is one", sentence)

    def test_every_skill_a_task_idea_names_is_one_a_run_can_read(self):
        skills = Path(__file__).parent.parent / ".claude/skills"
        asks = {name: ask for name, ask, _ in IDEAS}
        named = {found for ask in asks.values() for found in re.findall(r"the ([a-z-]+) skill\b", ask)}
        upkeep = asks["Weekly Maintenance"].partition("where they fit: ")[2].partition(". ")[0]
        named |= set(re.findall(r"(?:^|, |and )([a-z]+(?:-[a-z]+)+|unslop) (?:to|for) ", upkeep))
        for name, ask in asks.items():
            for sentence in re.split(r"(?<=\.) ", ask):
                if re.search(r"the [a-z-]+ skill\b|these skills", sentence):
                    with self.subTest(name, sentence=sentence):
                        self.assertRegex(sentence, "comes? with the factory")
        self.assertGreaterEqual(named, {"retro", "improve-codebase-architecture", "unslop", "writing-for-agents"})
        for skill in named:
            with self.subTest(skill):
                self.assertTrue((skills / skill / "SKILL.md").is_file())

    def test_every_task_idea_can_be_saved_as_it_is(self):
        for name, ask, schedule in IDEAS:
            with self.subTest(name):
                task = recurring.clean_task(
                    {"name": name, "ask": ask, "schedule": schedule, "repos": ["portal"]}, frozenset({"portal"})
                )
                self.assertEqual((task["name"], task["ask"]), (name, ask))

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
        run = {task["id"]: recurring.read_run(self.state, task["id"])}
        page = recurring_html(
            recurring.read_tasks(self.state),
            recurring.items(self.state),
            run,
            set(),
            frozenset({"portal"}),
            time.time(),
        )
        self.assertIn("Delete Branch", page)
        self.assertIn("could not be built", page)
        self.assertEqual(self.data()["tickets"], {})

    def test_a_failed_run_says_when_and_why(self):
        task = self.add()
        self.cfg["agent"]["suggest"] = [sys.executable, "-c", "raise SystemExit(3)", "{prompt}"]
        self.run_task(task)
        run = recurring.read_run(self.state, task["id"])
        page = recurring_html([task], [], {task["id"]: run}, set(), frozenset({"portal"}), time.time())
        self.assertRegex(page, r"Last run \d{4}-\d\d-\d\d \d\d:\d\d failed: ")
        self.assertIn(f"Next run {time.strftime('%Y-%m-%d %H:%M', time.localtime(run['retry_at']))}", page)

    def test_a_signed_out_program_uses_up_no_try_of_an_item(self):
        task = self.add(output="branch")
        self.run_task(task)
        item = recurring.unbuilt(self.state, task)
        out = 'print(\'{"is_error": true, "result": "Not logged in · Please run /login"}\'); raise SystemExit(1)'
        self.cfg["agent"]["first"] = [sys.executable, "-c", out, "{prompt}"]
        recurring.write_run(self.state, task["id"], {**recurring.read_run(self.state, task["id"]), "retry_at": 0})
        self.sv.recurring.command({"do": "run", "id": task["id"]})
        before = recurring.read_run(self.state, task["id"])
        self.run_task(task)
        self.assertEqual(recurring.read_item(self.state, item["id"]), item)
        self.assertEqual(recurring.read_run(self.state, task["id"]), before)
        self.assertTrue(sign_in.read(self.state))
        self.assertFalse(recurring_run.Recurring(task["id"], self.cfg, self.dir).step())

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

    def test_a_suggestion_cannot_be_edited_while_its_branch_is_being_built(self):
        task = self.add(output="branch")
        item = self.item(task)
        one = recurring_run.Recurring(task["id"], self.cfg, self.dir)

        def edited_meanwhile(*_):
            with self.assertRaisesRegex(SystemExit, "being built now"):
                self.sv.recurring.command({"do": "reword", "item": item["id"], "title": "New", "plan": "New."})
            return Outcome(-15)

        with (
            mock.patch.object(one, "_ask", edited_meanwhile),
            mock.patch.dict(os.environ, {"GIT_CONFIG_GLOBAL": os.devnull}),
            self.assertRaises(recurring_run.ServiceError),
        ):
            one.build(item)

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
