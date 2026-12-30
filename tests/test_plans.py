import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from html import unescape
from pathlib import Path
from unittest import mock

from factory import board_sim, diagrams, line_up, plan_run, plans, tab_execute, tab_planning, turns
from factory.board_tab import Source
from factory.claims import BY_PERSON, CLAIM, RELEASED, Claims
from factory.reports import Reports
from factory.shared import Shared
from factory.store import (
    MERGED_OPEN,
    Finished,
    Halt,
    update_record,
    write_finished,
    write_halt,
    write_record,
    write_watch,
)
from factory.tracker import READY, FileTracker, Scope, ServiceError

ME = "me"
SCOPE = Scope("mine", ME, frozenset({"portal"}), frozenset({"portal", "billing"}))
AGENT = """
import json, pathlib, re, sys
prompt = sys.argv[1]
assert "You can only read" in prompt
clone = re.search(r"- portal: (\\S+)", prompt)[1]
found = pathlib.Path(clone, "main.py").read_text().strip()
print(json.dumps({"result": "Here:\\n" + json.dumps({"tickets": [
    {"id": "a", "title": "Read the rates", "text": found, "done": ["One", "Two"], "repo": "portal", "why": "Saw it."}
]})}))
"""


def git(*args):
    subprocess.run(
        ["git", "-c", "user.name=a", "-c", "user.email=a@example.com", *map(str, args)], check=True, capture_output=True
    )


def box(name, **more):
    return {
        "id": name,
        "title": f"Do {name}",
        "text": "Why.",
        "done": "It works",
        "repo": "portal",
        "x": 0,
        "y": 0,
        **more,
    }


class Launcher:
    def __init__(self):
        self.calls = []

    def start(self, key):
        self.calls.append(("start", key))

    def stop(self, key):
        self.calls.append(("stop", key))


class PlanCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.state, self.control = self.dir / "state", self.dir / "control"
        (self.dir / "tracker.json").write_text(json.dumps({"tickets": {}}))
        self.tracker = FileTracker(self.dir / "tracker.json", ME)
        self.launcher = Launcher()

    def ask(self, do, **given):
        return plans.command({"do": do, **given}, self.control, self.state, SCOPE, self.tracker, self.launcher)

    def plan(self, *boxes, links=()):
        name = self.ask("new", name="Taxes")
        self.save(name, boxes, links)
        return name

    def save(self, name, boxes, links=(), **more):
        seen = plans.read(self.control, name)["seen"]
        return self.ask("save", **{"id": name, "seen": seen, "boxes": list(boxes), "links": list(links), **more})


def answer(**more):
    ticket = {"text": "Why.", "done": ["It works"], "repo": "portal", "part": "API"}
    given = {
        "name": "Exports",
        "description": "Customers download invoices.",
        "architecture": "An API and a button.",
        "tickets": [{"id": f"t{n}", "title": f"Ticket {n}", **ticket} for n in range(1, 5)],
        "links": [["t1", "t2"], ["t1", "t3"], ["t2", "t4"]],
        "questions": [{"question": "Which format?", "guess": "CSV."}],
    }
    return {**given, **more}


class DraftTest(PlanCase):
    def draft(self, **more):
        return self.ask("draft", want="Let customers download invoices.", **more)

    def finish(self, name, given):
        """What the run leaves behind, then what the supervisor does with it."""
        found = plans.explored(self.state, name)
        try:
            found["result"] = plan_run.parse_draft(json.dumps(given), ["portal", "billing"])
        except ValueError as e:
            found = {"at": 1.0, "draft": True, "error": str(e)}
        plans.write_explored(self.state, name, found)
        plans.take_drafts(self.control, self.state)
        return plans.read(self.control, name), plans.explored(self.state, name)

    def test_a_draft_becomes_the_plan_laid_out_with_its_fields(self):
        name = self.draft()
        plan, found = self.finish(name, answer())
        self.assertEqual(
            (plan["name"], plan["description"], plan["architecture"], len(plan["boxes"]), len(plan["links"])),
            ("Exports", "Customers download invoices.", "An API and a button.", 4, 3),
        )
        first, second, third, _ = plan["boxes"]
        self.assertEqual((second["x"], third["x"] > first["x"], second["y"] != third["y"]), (third["x"], True, True))
        self.assertEqual((first["part"], plan["want"]["text"]), ("API", "Let customers download invoices."))
        self.assertEqual(found["questions"], ["Which format? Best guess: CSV."])
        self.assertEqual(plan["before"]["boxes"], [])
        self.assertEqual(json.loads((self.dir / "tracker.json").read_text())["tickets"], {})

    def test_a_name_the_person_gave_stays(self):
        plan, _ = self.finish(self.draft(name="Mine"), answer())
        self.assertEqual(plan["name"], "Mine")

    def test_a_save_keeps_the_fields_and_ends_the_way_back(self):
        name = self.draft()
        plan, _ = self.finish(name, answer())
        self.save(name, plan["boxes"], plan["links"], architecture="Changed.")
        saved = plans.read(self.control, name)
        self.assertEqual((saved["architecture"], saved["description"]), ("Changed.", "Customers download invoices."))
        self.assertEqual(("before" in saved, saved["boxes"][0]["part"]), (False, "API"))

    def test_a_ticket_says_which_part_of_the_architecture_it_is(self):
        name = self.draft()
        self.finish(name, answer())
        self.ask("make", id=name)
        self.assertIn("Part of the architecture: API", self.tracker.get("portal-1").text)

    def test_once_tickets_are_made_the_draft_can_not_be_undone(self):
        name = self.draft()
        self.finish(name, answer())
        self.ask("make", id=name)
        self.assertNotIn("before", plans.read(self.control, name))

    def test_a_bad_answer_is_said_in_plain_words_and_the_prompt_is_kept(self):
        many = [{"id": f"t{n}", "title": "x", "text": "x", "done": "x"} for n in range(plans.MOST_BOXES + 1)]
        for given, why in (
            (answer(tickets=many), "has 101 tickets. A plan has at most 100"),
            (answer(links=[["t1", "t2"], ["t2", "t1"]]), "arrows go in a loop"),
            (answer(links=[["t1", "t9"]]), "names a ticket that isn't there"),
            (answer(tickets="none"), "can't be read"),
            (answer(tickets=[{"id": "t1", "title": "A", "text": "B"}]), '"A" has no acceptance criteria'),
            (answer(architecture=""), "has no architecture"),
        ):
            with self.subTest(why):
                name = self.draft()
                plan, found = self.finish(name, given)
                self.assertIn(why, found["error"])
                self.assertEqual((plan["boxes"], plan["want"]["text"]), ([], "Let customers download invoices."))
                self.assertEqual(self.ask("draft", id=name), name)
                self.assertIn("asked", plans.explored(self.state, name))

    def test_planning_one_ticket_of_a_draft_is_not_another_draft(self):
        name = self.draft()
        plan, _ = self.finish(name, answer())
        self.ask("explore", id=name, only=[plan["boxes"][0]["id"]])
        self.assertEqual(plans.explored(self.state, name).keys() & {"draft", "made"}, set())

    def test_stop_drops_a_finished_draft_and_a_drawn_plan_is_not_overwritten(self):
        name = self.draft()
        self.save(name, [box("a")])
        plan, found = self.finish(name, answer())
        self.assertIn("got tickets while the agent worked", found["error"])
        self.assertEqual([one["id"] for one in plan["boxes"]], ["a"])
        name = self.draft()
        plans.write_explored(self.state, name, {**plans.explored(self.state, name), "result": {}})
        self.ask("stop", id=name)
        self.assertEqual(plans.explored(self.state, name).keys() & {"asked", "result"}, set())

    def test_what_is_asked_is_checked(self):
        for given, why in (({"want": " "}, "say what you want"), ({"want": "x", "repos": ["nope"]}, "not one of")):
            with self.subTest(why), self.assertRaisesRegex(SystemExit, why):
                self.ask("draft", **given)
        with self.assertRaisesRegex(SystemExit, "only a described plan"):
            self.ask("draft", id=self.plan(box("a")))

    def test_a_plan_saved_before_opens_as_it_is(self):
        name = self.plan(box("a"))
        was = plans.read(self.control, name)
        page = tab_planning.view(Source(str(self.config()), self.state, self.control, self.dir), 0)
        [given] = json.loads(unescape(page.partition('data-plans="')[2].partition('"')[0]))["plans"]
        self.assertEqual(
            {
                **was,
                "explored": {"running": False},
                "progress": {"a": {"state": "none", "says": "Not Made", "url": ""}},
            },
            given,
        )

    def config(self):
        path = self.dir / "factory.toml"
        path.write_text('[scope]\nname = "mine"\nuser = "me"\nrepos = ["portal"]\n')
        return path


class EditTest(PlanCase):
    def test_a_save_keeps_the_drawing_and_refuses_an_older_copy(self):
        name = self.plan(box("a"), box("b", x=30.4, y=-5), links=[["a", "b"], ["a", "b"], ["a", "gone"], ["b", "b"]])
        found = plans.read(self.control, name)
        self.assertEqual([(one["id"], one["x"], one["y"]) for one in found["boxes"]], [("a", 0, 0), ("b", 30, 0)])
        self.assertEqual((found["links"], found["name"], found["seen"]), ([["a", "b"]], "Taxes", 2))
        with self.assertRaisesRegex(SystemExit, "changed somewhere else"):
            self.save(name, [], seen=1)
        self.assertEqual(plans.read(self.control, name), found)

    def test_what_makes_no_plan_is_refused(self):
        name = self.plan(box("a"), box("b"))
        for boxes, links, why in (
            ([box("a"), box("b")], [["a", "b"], ["b", "a"]], "wait for each other"),
            ([box("a", repo="other")], [], "not one of the repos"),
            ([box("a"), box("a")], [], "can't be read"),
            ([box("../up")], [], "can't be read"),
            ([box(f"n{n}") for n in range(plans.MOST_BOXES + 1)], [], "at most"),
        ):
            with self.subTest(why), self.assertRaisesRegex(SystemExit, why):
                self.save(name, boxes, links)
        with self.assertRaisesRegex(SystemExit, "no plan"):
            self.ask("explore", id="../../x")

    def test_a_plan_saved_earlier_opens_with_its_texts(self):
        stored = (
            '{"id": "0a1b2c3d", "name": "Taxes", "at": 1.0, "seen": 2, "links": [], "boxes": [{"id": "a",'
            ' "title": "Read the rates", "text": "Ask for each rate.", "done": "A test covers it", "repo": "portal",'
            ' "x": 0, "y": 0}]}'
        )
        plans.plans_dir(self.control).mkdir(parents=True, exist_ok=True)
        (plans.plans_dir(self.control) / "0a1b2c3d.json").write_text(stored)
        (self.dir / "factory.toml").write_text('[scope]\nrepos = ["portal"]\n')
        page = tab_planning.view(Source(str(self.dir / "factory.toml"), self.state, self.control, self.dir), 0)
        [shown] = json.loads(unescape(page.partition('data-plans="')[2].partition('"')[0]))["plans"][0]["boxes"]
        self.assertEqual((shown["text"], shown["done"]), ("Ask for each rate.", "A test covers it"))
        self.save("0a1b2c3d", [shown])
        [saved] = plans.read(self.control, "0a1b2c3d")["boxes"]
        self.assertEqual((saved["text"], saved["done"]), ("Ask for each rate.", "A test covers it"))

    def test_the_page_gets_every_plan_and_what_was_suggested(self):
        name = self.plan(box("a", title="Say <hi> & 'bye'"))
        plans.write_explored(self.state, name, {"at": 5.0, "tickets": [], "links": [], "questions": ["Who?"]})
        (self.dir / "factory.toml").write_text('[scope]\nrepos = ["portal", "billing"]\n')
        page = tab_planning.view(Source(str(self.dir / "factory.toml"), self.state, self.control, self.dir), 0)
        given = json.loads(unescape(page.partition('data-plans="')[2].partition('"')[0]))
        self.assertEqual(given["repos"], ["billing", "portal"])
        self.assertEqual(given["plans"][0]["boxes"][0]["title"], "Say <hi> & 'bye'")
        self.assertEqual(given["plans"][0]["explored"]["questions"], ["Who?"])
        self.ask("forget", id=name)
        self.assertEqual(plans.explored(self.state, name), {})


class MakeTest(PlanCase):
    def test_tickets_are_made_in_order_and_wait_for_each_other(self):
        name = self.plan(box("b", done="- One\nTwo\n"), box("a"), box("c"), links=[["a", "b"], ["b", "c"], ["a", "c"]])
        self.assertEqual(self.ask("make", id=name), "Made portal-1, portal-2, portal-3. Start them on Execute Plan.")
        listed = {t.title: t for t in self.tracker.ready(SCOPE)}
        self.assertEqual({t.key: t.waits_for for t in listed.values()}, {
            "portal-1": [], "portal-2": ["portal-1"], "portal-3": ["portal-2", "portal-1"],
        })  # fmt: skip
        self.assertEqual(listed["Do c"].blockers, ("portal-2", "portal-1"))
        self.assertIn("## Acceptance criteria\n\n- One\n- Two\n\nRepo: portal", listed["Do b"].text)
        self.assertEqual({t.assignee for t in listed.values()}, {ME})
        self.assertEqual(
            self.ask("make", id=name), "Every ticket of this plan is already made. Start them on Execute Plan."
        )
        self.assertEqual(len(self.tracker.ready(SCOPE)), 3)

    def test_a_plan_with_something_missing_makes_nothing(self):
        for more, why in (({"title": ""}, "a title"), ({"done": ""}, "acceptance criteria")):
            with self.subTest(why), self.assertRaisesRegex(SystemExit, f"still needs {why}"):
                self.ask("make", id=self.plan(box("a"), box("b", **more)))
        self.assertEqual(json.loads((self.dir / "tracker.json").read_text())["tickets"], {})

    def test_a_ticket_without_a_repo_leaves_that_to_its_agent(self):
        self.ask("make", id=self.plan(box("a", repo="")))
        (ticket,) = self.tracker.ready(SCOPE)
        self.assertEqual((ticket.repos, "\n\nRepo: any\n" in ticket.text), ((), True))

    def test_after_a_failure_it_goes_on_without_making_one_twice(self):
        name = self.plan(box("a"), box("b"), links=[["a", "b"]])
        down = mock.patch.object(self.tracker, "assign", side_effect=ServiceError("Jira did not answer"))
        with down, self.assertRaises(ServiceError):
            self.ask("make", id=name)
        self.assertEqual(self.tracker.ready(SCOPE), [])
        self.assertEqual(self.ask("make", id=name), "Made portal-2. Start them on Execute Plan.")
        self.assertEqual([t.key for t in self.tracker.ready(SCOPE)], ["portal-1", "portal-2"])

    def test_a_tracker_without_links_still_gets_the_line(self):
        name = self.plan(box("a"), box("b"), links=[["a", "b"]])
        with mock.patch.object(self.tracker, "link", side_effect=ServiceError("GitLab has no such links here")):
            self.assertIn("But: portal-2 isn't linked to portal-1 (GitLab has no such", self.ask("make", id=name))
        self.assertEqual(self.tracker.get("portal-2").waits_for, ["portal-1"])

    def test_a_made_ticket_can_be_moved_but_not_changed_and_others_can_follow_it(self):
        name = self.plan(box("a"), box("b"), links=[["a", "b"]])
        self.ask("make", id=name)
        self.save(name, [box("a", title="Other", x=70), box("b"), box("c")], [["c", "b"], ["b", "c"]])
        found = plans.read(self.control, name)
        self.assertEqual((found["boxes"][0]["title"], found["boxes"][0]["x"]), ("Do a", 70))
        self.assertEqual(found["links"], [["a", "b"], ["b", "c"]])
        with self.assertRaisesRegex(SystemExit, "portal-2 is already a ticket"):
            self.save(name, [box("a")])
        self.assertEqual(self.ask("make", id=name), "Made portal-3. Start them on Execute Plan.")
        self.assertIn("Its tickets stay: portal-1", self.ask("delete", id=name))
        self.assertEqual(plans.every(self.control), [])


class CloneCase(PlanCase):
    """A clone of portal, and an agent that stands in for the model."""

    def setUp(self):
        super().setUp()
        remote, clone = self.dir / "remote.git", self.dir / "repos" / "portal"
        git("init", "-q", "--bare", "-b", "main", remote)
        git("clone", "-q", remote, clone)
        (clone / "main.py").write_text("rates live here\n")
        git("-C", clone, "add", ".")
        git("-C", clone, "commit", "-q", "-m", "first")
        git("-C", clone, "push", "-q", "origin", "HEAD:main")
        (self.dir / "agent.py").write_text(AGENT)
        self.cfg = {
            "supervisor": {
                "state_dir": str(self.state),
                "control_dir": str(self.control),
                "max_agents": 1,
                "max_per_model": 0,
            },
            "scope": {"user": ME, "projects": ["portal"], "repos": ["portal", "billing"]},
            "agent": {"suggest": [sys.executable, str(self.dir / "agent.py"), "{prompt}"], "model_args": []},
        }

    def run_it(self, name):
        with mock.patch.dict(os.environ, {"GIT_CONFIG_GLOBAL": os.devnull}):
            return plan_run.Explore(name, self.cfg, self.dir).step()

    def tend(self, halted=lambda repos: False):
        launcher = Launcher()
        plans.tend(self.control, self.state, halted, launcher, SCOPE.repos)
        return launcher.calls


class ExploreTest(CloneCase):
    def setUp(self):
        super().setUp()
        clone = self.dir / "repos" / "portal"
        (clone / "Jenkinsfile").write_text("pipeline {}\n")
        git("-C", clone, "add", ".")
        git("-C", clone, "commit", "-q", "-m", "ci")
        git("-C", clone, "push", "-q", "origin", "HEAD:main")

    def test_a_run_reads_the_code_and_leaves_the_plan_as_it_is(self):
        name = self.plan(box("a", title="Rates"))
        before = plans.read(self.control, name)
        self.assertFalse(self.run_it(name))
        self.ask("explore", id=name)
        self.assertEqual(self.tend(), [("start", plans.PREFIX + name)])
        self.assertTrue(self.run_it(name))
        found = plans.explored(self.state, name)
        self.assertEqual(
            [(one["title"], one["text"], one["done"], one["new"]) for one in found["tickets"]],
            [("Read the rates", "rates live here", "One\nTwo", False)],
        )
        self.assertEqual((plans.read(self.control, name), self.tend()), (before, []))
        self.assertEqual(list((self.dir / "worktrees").iterdir()), [])

    def test_a_failed_run_says_why_and_is_not_tried_again_by_itself(self):
        name = self.plan(box("a"))
        self.ask("explore", id=name)
        (self.dir / "agent.py").write_text("raise SystemExit(4)")
        self.run_it(name)
        self.assertEqual(plans.explored(self.state, name)["error"], "exit code 4")
        self.assertEqual(self.tend(), [])

    def test_deleting_the_plan_stops_its_run(self):
        name = self.plan(box("a"))
        self.ask("explore", id=name)
        with plans.running_lock(self.state, name):
            self.ask("delete", id=name)
        self.assertEqual(self.launcher.calls, [("stop", plans.PREFIX + name)])
        self.assertEqual(plans.explored(self.state, name), {})

    def test_it_waits_for_a_halt_and_for_the_tickets_in_line(self):
        name = self.plan(box("a"))
        self.ask("explore", id=name)
        self.assertEqual(self.tend(halted=lambda repos: "portal" in repos), [])
        with plans.running_lock(self.state, name):
            self.assertEqual(self.tend(halted=lambda repos: True), [("stop", plans.PREFIX + name)])
        write_halt(self.control, Halt(repos=["portal"]))
        self.assertFalse(self.run_it(name))
        write_halt(self.control, Halt())
        write_record(self.state, "portal-9", {"key": "portal-9"})
        with mock.patch.object(turns, "ALIVE_SECONDS", 1e12):
            update_record(self.state, "portal-9", lambda r: r.update(queued=1.0, heartbeat=1.0))
            self.assertEqual((self.tend(), self.run_it(name)), ([], False))
        self.assertIn("asked", plans.explored(self.state, name))

    def test_an_answer_is_cut_down_to_what_fits_the_plan(self):
        plan = plans.read(self.control, self.plan(box("a"), box("b"), box("m"), links=[["a", "b"]]))
        plan["boxes"][2]["ticket"] = "portal-7"
        ticket = {"text": "New", "done": "x", "repo": "elsewhere", "why": ""}
        given = {
            "tickets": [
                {"id": "a", "title": "A", **ticket},
                {"id": "m", "title": "Made already", **ticket},
                {"id": "b", "title": "", **ticket},
                {"id": "../x", "title": "Bad id", **ticket},
                *({"id": f"new{n}", "title": "N", **ticket} for n in range(plan_run.MOST_NEW + 3)),
                "nonsense",
            ],
            "links": [["b", "a"], ["new1", "a"], ["a", "m"], ["a", "nobody"], ["a", "b"], "x"],
            "questions": ["Who?", " "],
        }
        found = plan_run.parse(f"Sure {{}}: {json.dumps(given)}", plan, ["portal"])
        first, *others = [one["id"] for one in found["tickets"]]
        self.assertEqual((first, len(set(others)), found["tickets"][1]["new"]), ("a", plan_run.MOST_NEW, True))
        again = plan_run.parse(json.dumps(given), plan, ["portal"])
        self.assertEqual({one["id"] for one in again["tickets"]} & set(others), set())
        self.assertEqual([one["repo"] for one in found["tickets"][:2]], ["portal", ""])
        self.assertEqual((found["links"], found["questions"]), ([[others[1], "a"]], ["Who?"]))
        with self.assertRaisesRegex(ValueError, "no tickets"):
            plan_run.parse("I could not find anything.", plan, ["portal"])

    def more_than_asked(self):
        """An answer that also changes b and m, adds two tickets and draws arrows everywhere."""
        ticket = {"text": "Better.", "done": "x", "repo": "portal"}
        return {
            "tickets": [
                {"id": "a", "title": "A", "why": "Saw it.", **ticket},
                {"id": "b", "title": "B changed", "why": "It will clash.", **ticket},
                {"id": "new1", "title": "Split out", "why": "Storage.", **ticket},
                {"id": "new2", "title": "Loose", "why": "Also missing.", **ticket},
            ],
            "links": [["new1", "a"], ["b", "m"], ["new2", "b"], ["m", "a"], ["a", "m"]],
            "questions": ["Who?"],
        }

    def test_an_answer_about_one_ticket_changes_only_that_ticket_and_its_arrows(self):
        plan = plans.read(self.control, self.plan(box("a"), box("b"), box("m")))
        found = plan_run.parse(json.dumps(self.more_than_asked()), plan, ["portal"], ["a"])
        self.assertEqual([one["id"] for one in found["tickets"]], ["a"])
        self.assertEqual(found["links"], [["m", "a"], ["a", "m"]][:1])
        self.assertEqual(
            found["questions"],
            [
                "Who?",
                "About [[b]]: It will clash.",
                'A missing ticket, "Split out": Storage.',
                'A missing ticket, "Loose": Also missing.',
            ],
        )

    def test_what_the_person_says_lets_a_part_be_split_out(self):
        plan = plans.read(self.control, self.plan(box("a"), box("b"), box("m")))
        found = plan_run.parse(json.dumps(self.more_than_asked()), plan, ["portal"], ["a"], True)
        first, split = found["tickets"]
        self.assertEqual((first["id"], split["title"], split["new"]), ("a", "Split out", True))
        self.assertEqual(found["links"], [[split["id"], "a"], ["m", "a"]])
        self.assertIn('A missing ticket, "Loose": Also missing.', found["questions"])

    def answer(self, name, only=None, say=""):
        """One run of an agent that answers `more_than_asked`, and what it was told."""
        told = self.dir / "prompt.txt"
        (self.dir / "agent.py").write_text(
            f"import json, pathlib, sys\npathlib.Path({str(told)!r}).write_text(sys.argv[1])\n"
            f"print(json.dumps({{'result': json.dumps({self.more_than_asked()!r})}}))\n"
        )
        self.ask("explore", id=name, only=only, say=say)
        self.assertTrue(self.run_it(name))
        return plans.explored(self.state, name), told.read_text()

    def test_one_ticket_is_asked_about_with_the_others_as_context(self):
        boxes = [box("a"), box("b", text="Keep the rates in a table.", done="It is stored"), box("m")]
        name = self.plan(*boxes, links=[["b", "m"]])
        self.ask("make", id=name)
        self.save(name, [box("a"), *boxes[1:], box("c", text="Show them.")], [["b", "m"]])
        key = plans.read(self.control, name)["boxes"][1]["ticket"]
        _, prompt = self.answer(name, ["c"], "Split the storage part out")
        for said in ("Keep the rates in a table.", "It is stored", key, '"Taxes"', '"Split the storage part out"'):
            self.assertIn(said, prompt)
        self.assertIn(plan_run.QUALITY, prompt)
        self.assertIn("about these tickets only, by id: c.", prompt)

    def test_all_tickets_are_planned_by_the_same_rules(self):
        _, prompt = self.answer(self.plan(box("a"), box("b")))
        self.assertIn(plan_run.QUALITY, prompt)
        self.assertIn("Plan every ticket that isn't made yet.", prompt)

    def test_a_run_about_one_ticket_keeps_what_was_suggested_for_others(self):
        name = self.plan(box("a"), box("b"), box("m"))
        first, _ = self.answer(name)
        self.assertEqual([one["id"] for one in first["tickets"]][:2], ["a", "b"])
        then, _ = self.answer(name, ["a"])
        titles = [one["title"] for one in then["tickets"]]
        self.assertEqual(sorted(titles), ["A", "B changed", "Loose", "Split out"])
        self.assertIn(["b", "m"], then["links"])

    def test_a_split_out_part_is_replaced_only_by_a_new_one(self):
        old, b = {"id": "n1", "new": True}, {"id": "b", "new": False}
        before = {"tickets": [old, b], "links": [["n1", "a"], ["b", "m"]]}
        found = plan_run.merged(before, {"tickets": [], "links": []}, ["a"])
        self.assertEqual((found["tickets"], found["links"]), ([old, b], before["links"]))
        new = {"id": "n2", "new": True}
        found = plan_run.merged(before, {"tickets": [new], "links": [["n2", "a"]]}, ["a"])
        self.assertEqual((found["tickets"], found["links"]), ([b, new], [["b", "m"], ["n2", "a"]]))

    def test_a_missing_ticket_stays_while_a_box_it_serves_got_no_new_one(self):
        def missing(name):
            return {"id": name, "new": True}

        before = {
            "tickets": [missing("both"), missing("mine"), missing("other")],
            "links": [["both", "a"], ["both", "b"], ["mine", "a"], ["other", "c"]],
        }
        found = {"tickets": [missing("n")], "links": [["n", "a"]]}
        for only in (["a"], ["a", "c"]):
            with self.subTest(only):
                got = plan_run.merged(before, found, only)
                self.assertEqual([one["id"] for one in got["tickets"]], ["both", "other", "n"])
                self.assertEqual(got["links"], [["both", "b"], ["other", "c"], ["n", "a"]])

    def test_a_run_drafts_a_whole_project_and_the_next_one_is_told_about_it(self):
        told = self.dir / "prompt.txt"
        (self.dir / "agent.py").write_text(
            f"import json, pathlib, sys\npathlib.Path({str(told)!r}).write_text(sys.argv[1])\n"
            f"print(json.dumps({{'result': json.dumps({answer()!r})}}))\n"
        )
        name = self.ask("draft", want="Download invoices.", repos=["portal"])
        self.assertTrue(self.run_it(name))
        self.assertIn('"Download invoices."', told.read_text())
        self.assertIn(plan_run.QUALITY, told.read_text())
        self.assertEqual(plans.read(self.control, name)["boxes"], [])
        self.tend()
        self.assertEqual(len(plans.read(self.control, name)["boxes"]), 4)
        self.ask("explore", id=name)
        self.run_it(name)
        for said in ("An API and a button.", "Customers download invoices.", '"part": "API"'):
            self.assertIn(said, told.read_text())

    def test_a_draft_says_which_repos_it_could_not_read(self):
        (self.dir / "agent.py").write_text(f"import json\nprint(json.dumps({{'result': json.dumps({answer()!r})}}))\n")
        name = self.ask("draft", want="Download invoices.")
        self.assertTrue(self.run_it(name))
        self.tend()
        self.assertIn("didn't read billing", plans.explored(self.state, name)["questions"][0])

    def test_one_run_at_a_time_and_a_person_can_stop_it(self):
        name = self.plan(box("a"), box("b"))
        before, _ = self.answer(name)
        self.ask("explore", id=name, only=["a"])
        with self.assertRaisesRegex(SystemExit, "Stop it first"):
            self.ask("explore", id=name)
        with plans.running_lock(self.state, name):
            self.assertEqual(self.ask("stop", id=name), "Stopped.")
        self.assertEqual(self.launcher.calls, [("stop", plans.PREFIX + name)])
        found = plans.explored(self.state, name)
        self.assertEqual(("asked" in found, found["tickets"]), (False, before["tickets"]))
        self.assertEqual(self.tend(), [])

    def test_a_made_ticket_can_not_be_asked_about(self):
        name = self.plan(box("a"))
        self.ask("make", id=name)
        self.save(name, [box("a"), box("b")])
        with self.assertRaisesRegex(SystemExit, "isn't made yet"):
            self.ask("explore", id=name, only=["a"])

    def test_the_simulator_plays_both_without_a_model(self):
        sim = board_sim.Simulation.__new__(board_sim.Simulation)
        sim.root, sim.state, sim.pace = self.dir, self.state, 0.0
        drafted = self.ask("draft", want="Exports.")
        sim._look_for_plans()
        plans.take_drafts(self.control, self.state)
        plan = plans.read(self.control, drafted)
        self.assertTrue(plan["description"] and plan["architecture"] and len(plan["boxes"]) >= 4)
        self.assertEqual(len([one for one in plan["boxes"] if one["x"] == 350]), 3)
        plans.remove(self.control, self.state, drafted, self.launcher)
        name = self.plan(box("a", repo=board_sim.REPOS[0]), box("b", repo=board_sim.REPOS[0]), box("m", repo=""))
        for only, say, ids in ((None, "", ["a", "b", "m"]), (["b"], "Smaller", ["a", "m", "b"])):
            plans.write_explored(self.state, name, {**plans.explored(self.state, name), "asked": 1.0,
                "only": only or [], "say": say})  # fmt: skip
            sim._look_for_plans()
            found = plans.explored(self.state, name)
            self.assertEqual([one["id"] for one in found["tickets"] if not one["new"]], ids)
        [asked] = [one for one in found["tickets"] if one["id"] == "b"]
        self.assertIn("Asked for: Smaller", asked["text"])
        for part in (board_sim.DRAFTED, *board_sim.DRAFTED["tickets"], found, *found["tickets"]):
            self.assertEqual({one["kind"] for one in part["diagrams"]}, set(diagrams.KINDS))
            self.assertTrue(all(one["text"].startswith("flowchart ") for one in part["diagrams"]))


class ExecuteTest(PlanCase):
    """a, then b, then c. Another ticket, portal-4, waits for a too, and is in no plan."""

    def setUp(self):
        super().setUp()
        self.name = self.plan(box("a"), box("b"), box("c"), links=[["a", "b"], ["b", "c"]])
        self.ask("make", id=self.name)
        key = self.tracker.create("portal", "Other", "Waits for: portal-1")
        self.tracker.add_label(key, READY)
        self.tracker.assign(key, ME)
        self.claims = Claims(Shared(self.tracker, self.state, self.control, SCOPE), 5, 900, auto_claim=False)

    def started(self, *held, slots=5):
        found = [one.key for one in self.claims.starts(set(held), slots, time.time()) if one.kind == "start"]
        Reports(self.claims.shared, self.claims).save_up_next(time.time())
        return found

    def merge(self, key, **more):
        write_record(self.state, key, {"key": key, "mrs": "merged", "ci": "passed", "last_wake": 1, **more})

    def tracker_close(self, key, merged=False):
        data = json.loads(self.tracker.path.read_text())
        data["tickets"][key].update(closed=True, merged=merged)
        self.tracker.path.write_text(json.dumps(data))

    def states(self):
        found = plans.progress(self.state, plans.read(self.control, self.name))
        return [found[name]["says"] for name in "abc"]

    def test_each_ticket_starts_by_itself_once_the_one_before_is_merged(self):
        self.assertEqual(self.started(), [])
        self.ask("start", id=self.name)
        self.assertEqual((self.started(slots=0), self.started()), ([], ["portal-1"]))
        write_record(self.state, "portal-1", {"key": "portal-1", "mrs": "open"})
        self.assertEqual(self.started("portal-1"), [])
        for more in ({"ci": "unknown"}, {"unread": True}, {"waiting": "how to round in billing?"}):
            with self.subTest(more):
                self.merge("portal-1", **more)
                self.assertEqual(self.started("portal-1"), [])
        self.merge("portal-1")
        self.assertEqual(self.started("portal-1"), ["portal-2"])
        self.claims.refuse("portal-2", SCOPE, time.time())
        with self.assertRaisesRegex(SystemExit, "waits for portal-1"):
            self.claims.refuse("portal-4", SCOPE, time.time())

    def test_a_branch_still_without_an_mr_is_not_merged(self):
        self.ask("start", id=self.name)
        self.merge("portal-1")
        write_watch(self.state, "portal-1", {"branches": {"billing ai/portal-1": ""}})
        self.assertEqual(self.started("portal-1"), [])

    def test_it_counts_once_the_factory_has_let_the_merged_ticket_go(self):
        self.ask("start", id=self.name)
        for reason, wanted in (("closed without a merge", []), (MERGED_OPEN, ["portal-2"])):
            with self.subTest(reason):
                write_finished(self.state, Finished(key="portal-1", at=1, reason=reason, url="", title="", priority="",
                    rank=0, repos=[], branch="", mrs={}))  # fmt: skip
                self.tracker_close("portal-1")
                self.assertEqual(self.started("portal-1"), wanted)
                if not wanted:
                    self.assertEqual(self.states()[1], "Waits for portal-1 (closed, and the factory saw no merge)")
                    self.claims.refuse("portal-2", SCOPE, time.time())

    def test_one_a_person_closed_before_it_was_claimed_holds_the_next_until_it_is_lined_up(self):
        self.ask("start", id=self.name)
        self.tracker_close("portal-1")
        self.assertEqual(self.started(), [])
        self.assertEqual(
            self.states()[:2], ["Not in Up Next", "Waits for portal-1 (closed, and the factory saw no merge)"]
        )
        line_up.add(self.control, "portal-2")
        self.assertEqual(self.started(), ["portal-2"])

    def test_one_that_was_merged_by_hand_lets_the_next_start(self):
        self.ask("start", id=self.name)
        self.tracker_close("portal-1", merged=True)
        self.assertEqual(self.started(slots=0), [])
        self.assertEqual(self.states()[1:], ["Next in line", "Waits for portal-2"])
        self.assertEqual(self.started(), ["portal-2"])

    def test_an_arrow_holds_a_ticket_whose_text_does_not_name_the_one_before(self):
        self.ask("start", id=self.name)
        data = json.loads(self.tracker.path.read_text())
        data["tickets"]["portal-2"]["text"] = "Rewritten"
        self.tracker.path.write_text(json.dumps(data))
        self.assertEqual(self.started(), ["portal-1"])
        line_up.add(self.control, "portal-2")
        self.assertEqual(self.started(), ["portal-1"])

    def test_paused_or_halted_starts_nothing(self):
        self.ask("start", id=self.name)
        write_halt(self.control, Halt(all=True))
        self.assertEqual(self.started(), [])
        write_halt(self.control, Halt())
        self.ask("pause", id=self.name)
        self.assertEqual(self.started(), [])
        self.claims.auto_claim = True
        self.tracker_close("portal-1")
        self.assertEqual(self.started(), ["portal-4"])

    def test_a_ticket_a_person_released_is_not_taken_again(self):
        self.ask("start", id=self.name)
        self.tracker.comment("portal-1", f"{CLAIM} me's factory agent is taking this ticket.")
        self.tracker.comment("portal-1", f"{RELEASED} {BY_PERSON}.")
        self.assertEqual(self.started(), [])

    def test_a_plan_without_tickets_can_not_start(self):
        with self.assertRaisesRegex(SystemExit, "make its tickets first"):
            self.ask("start", id=self.plan(box("a")))

    def test_the_page_says_how_far_each_ticket_is(self):
        self.started()
        self.assertEqual(self.states(), ["Ready", "Waits for portal-1", "Waits for portal-2"])
        self.ask("start", id=self.name)
        write_record(self.state, "portal-1", {"key": "portal-1", "mrs": "open"})
        self.assertEqual(self.states(), ["In Progress", "Waits for portal-1", "Waits for portal-2"])
        self.merge("portal-1")
        self.assertEqual(self.states(), ["Merged", "Next in line", "Waits for portal-2"])
        page = tab_execute.view(Source("", self.state, self.control, self.dir), 0)
        [given] = json.loads(unescape(page.partition('data-plans="')[2].partition('"')[0]))
        self.assertEqual((given["going"], given["boxes"][0]["state"]), (True, "merged"))
        self.assertEqual(
            plans.progress(self.state, plans.read(self.control, self.plan(box("z"))))["z"]["says"], "Not Made"
        )


if __name__ == "__main__":
    unittest.main()
