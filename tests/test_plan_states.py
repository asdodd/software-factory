"""What Execute Plan shares with the dashboard, a plan's finish, its waiting cards, its CI ticket and its names."""

import json
import re
import time
from html import unescape
from unittest import mock

from factory import board, ci, plan_run, plans, states, tab_execute, tab_planning
from factory.board_tab import Source
from factory.shared import Shared
from factory.store import MERGED, Finished, write_finished, write_record
from factory.tracker import MergeRequest
from factory.watcher import Watcher
from tests.test_plans import SCOPE, CloneCase, PlanCase, answer, box, git


class SharedStatesTest(PlanCase):
    def test_every_state_of_the_dashboard_has_its_words_color_and_column_on_execute_plan(self):
        page, legend = board.STYLE, states.legend()
        self.assertIn(legend, tab_execute.TAB.script)
        for kind, state in states.STATES.items():
            with self.subTest(kind):
                self.assertIn(state.column, (*states.COLUMNS, states.OFF))
                group = legend.split(f'<div data-column="{state.column}">')[1].split("</div></div>")[0]
                self.assertIn(f'<span data-kind="{kind}">{board.escape(state.label)}</span>', group)
                self.assertRegex(page, rf"\[data-kind={kind}\][^{{]*{{ --kind: var\(--{state.color}\); }}")
                self.assertIn(f"--{state.color}:", page)

    def test_merged_does_not_look_like_ready_to_merge(self):
        values = {
            name: re.findall(rf"--{name}: ([^;]+);", board.STYLE)
            for name in (states.STATES[states.MERGED].color, states.STATES[states.MERGE].color)
        }
        merged, ready = values.values()
        self.assertEqual((len(merged), len(ready)), (2, 2), "one value for light and one for dark")
        for one, other in zip(merged, ready, strict=True):
            self.assertNotEqual(one, other)


ENDED = time.mktime((2026, 12, 3, 12, 0, 0, 0, 0, -1))


class StartedPlanCase(PlanCase):
    def setUp(self):
        super().setUp()
        self.name = self.plan(box("a"), box("b"), links=[["a", "b"]])
        self.ask("make", id=self.name)

    def end(self, *keys):
        for key in keys:
            done = Finished(key=key, at=ENDED, reason=MERGED, title=key, url="", priority="", rank=0, repos=[], mrs={})
            write_finished(self.state, done)

    def shown(self):
        return tab_execute.view(Source("", self.state, self.control, self.dir / "tickets"), time.time())

    def cards(self):
        src = board.Sources(self.state, self.control, self.dir / "tickets", 900, 3, 3, 5)
        return {card.key: card for card in board.cards(src, time.time())}

    def tend(self):
        plans.tend(self.control, self.state, lambda repos: False, self.launcher, SCOPE.repos)
        return plans.read(self.control, self.name)


class FinishedTest(StartedPlanCase):
    def test_a_plan_whose_tickets_all_ended_is_finished_until_one_is_added(self):
        self.ask("start", id=self.name)
        self.end("portal-1")
        self.assertNotIn("finished", self.tend())
        self.end("portal-2")
        self.assertEqual(self.tend()["finished"], ENDED)
        self.assertIn("&quot;finished&quot;: &quot;December 3, 2026&quot;", self.shown())
        self.save(self.name, [*self.tend()["boxes"], box("c")], self.tend()["links"])
        self.assertNotIn("finished", self.tend())
        self.assertIn("&quot;finished&quot;: &quot;&quot;", self.shown())


class WaitingCardTest(StartedPlanCase):
    def test_a_plan_never_started_puts_no_cards_on_the_dashboard(self):
        self.assertEqual(self.cards(), {})

    def test_each_ticket_of_a_started_plan_is_on_the_dashboard_without_counting_as_claimed(self):
        self.ask("start", id=self.name)
        cards = self.cards()
        second = cards["portal-2"]
        self.assertEqual(
            (second.column, second.kind, second.note, second.plan),
            (states.IDLE, states.WAITS, "Waits for portal-1", (self.name, "Taxes")),
        )
        self.assertEqual(second.calls, ())
        self.assertEqual(board._held(self.state), 0)

    def test_the_tickets_of_a_paused_plan_say_so(self):
        self.ask("start", id=self.name)
        self.ask("pause", id=self.name)
        cards = self.cards()
        self.assertEqual([cards[key].kind for key in ("portal-1", "portal-2")], [states.PAUSED] * 2)
        self.assertEqual(cards["portal-2"].note, "Its plan is paused. It waits for portal-1")

    def test_a_claimed_ticket_keeps_its_own_card_and_names_its_plan(self):
        self.ask("start", id=self.name)
        write_record(self.state, "portal-1", {"key": "portal-1", "repos": ["portal"], "started": 1, "heartbeat": 1})
        cards = self.cards()
        self.assertNotEqual(cards["portal-1"].kind, states.WAITS)
        self.assertEqual(cards["portal-1"].plan, (self.name, "Taxes"))


class ExampleTest(PlanCase):
    def shown(self, page):
        config = self.dir / "factory.toml"
        config.write_text('[scope]\nuser = "me"\nrepos = ["portal"]\n')
        view = page.view(Source(str(config), self.state, self.control, self.dir / "tickets"), time.time())
        found = json.loads(unescape(re.search(r'data-plans="([^"]*)"', view)[1]))
        return found if isinstance(found, list) else found["plans"]

    def test_both_pages_show_examples_until_there_is_a_plan(self):
        for page in (tab_planning, tab_execute):
            with self.subTest(page.__name__):
                examples = self.shown(page)
                self.assertEqual([one["sample"] for one in examples], [True, True])
                for one in examples:
                    ids = [box["id"] for box in one["boxes"]]
                    self.assertEqual(sorted(plans.in_order(ids, one["links"])), sorted(ids))
        self.assertEqual(plans.every(self.control), [], "an example is never kept as a plan")
        name = self.plan(box("a"))
        for page in (tab_planning, tab_execute):
            self.assertEqual([one["id"] for one in self.shown(page)], [name])


class NamesTest(PlanCase):
    def test_a_draft_names_tickets_by_reference_in_questions_and_by_title_in_texts(self):
        given = json.loads(json.dumps(answer()))
        given["tickets"][1]["text"] = "Builds on t1, not on t1.large."
        given["questions"] = ["Should t2 wait for [[t1]]?", {"question": "Is t4 needed?", "guess": "Keep t4."}]
        drafted = plan_run.parse_draft(json.dumps(given), ["portal"])
        ids = [one["id"] for one in drafted["boxes"]]
        self.assertEqual(
            drafted["questions"],
            [f"Should [[{ids[1]}]] wait for [[{ids[0]}]]?", f"Is [[{ids[3]}]] needed? Best guess: Keep [[{ids[3]}]]."],
        )
        self.assertEqual(drafted["boxes"][1]["text"], 'Builds on "Ticket 1", not on t1.large.')

    def test_one_look_names_tickets_by_reference_too(self):
        name = self.plan(box("k3j9x2ab"), box("p8q1w4er"))
        found = plan_run.parse(
            json.dumps({
                "tickets": [
                    {"id": "new1", "title": "Flag", "text": "Before k3j9x2ab.", "why": "new1 guards k3j9x2ab."}
                ],
                "questions": ["Does [[new1]] replace p8q1w4er?"],
            }),
            plans.read(self.control, name),
            ["portal"],
        )
        new = found["tickets"][0]
        self.assertEqual(found["questions"], [f"Does [[{new['id']}]] replace [[p8q1w4er]]?"])
        self.assertEqual(new["why"], f"[[{new['id']}]] guards [[k3j9x2ab]].")
        self.assertEqual(new["text"], 'Before "Do k3j9x2ab".')


class CITicketTest(CloneCase):
    """The clone of portal has no CI file until one is added."""

    def add_ci(self):
        clone = self.dir / "repos" / "portal"
        (clone / ".gitlab-ci.yml").write_text("test:\n  script: true\n")
        git("-C", clone, "add", ".")
        git("-C", clone, "commit", "-q", "-m", "ci")
        git("-C", clone, "push", "-q", "origin", "HEAD:main")

    def draft(self, **code):
        self.cfg["code"] = code
        (self.dir / "agent.py").write_text(
            f"import json\nprint(json.dumps({{'result': {json.dumps(json.dumps(answer()))}}}))"
        )
        name = self.ask("draft", want="Exports", repos=["portal"])
        self.assertTrue(self.run_it(name))
        return plans.explored(self.state, name)["result"]

    def test_a_draft_for_a_repo_without_ci_adds_it_before_the_other_tickets(self):
        drafted = self.draft(kind="github")
        first, rest = drafted["boxes"][0], drafted["boxes"][1:]
        self.assertEqual((first["title"], first["repo"]), ("Add CI to portal", "portal"))
        self.assertIn(".github/workflows/ci.yml", first["text"])
        self.assertIn([first["id"], rest[0]["id"]], drafted["links"])
        self.assertEqual([then for before, then in drafted["links"] if before == first["id"]], [rest[0]["id"]])

    def test_a_repo_with_ci_or_without_mrs_gets_no_such_ticket(self):
        self.assertEqual(len(self.draft(kind="github", branch_only=["portal"])["boxes"]), 4)
        self.add_ci()
        self.assertEqual(len(self.draft(kind="gitlab")["boxes"]), 4)

    def test_planning_all_of_a_plan_drawn_by_hand_suggests_it_once(self):
        name = self.plan(box("a", title="Rates"))
        self.ask("explore", id=name)
        self.run_it(name)
        found = plans.explored(self.state, name)
        ticket = next(one for one in found["tickets"] if one["new"])
        self.assertEqual((ticket["id"], ticket["title"]), (plan_run.ci_id("portal"), "Add CI to portal"))
        self.assertIn([ticket["id"], "a"], found["links"])

    def test_a_made_ticket_waits_for_the_ci_ticket_of_a_plan_drawn_by_hand(self):
        name = self.plan(box("a", title="Rates"), box("b", title="Totals"), links=[["a", "b"]])
        self.ask("make", id=name)
        made = plans.read(self.control, name)
        self.save(name, [*made["boxes"], box("c", title="Refunds")], made["links"])
        self.ask("explore", id=name)
        self.run_it(name)
        found, plan = plans.explored(self.state, name), plans.read(self.control, name)
        added = next(one for one in found["tickets"] if one["new"])
        self.assertIn([added["id"], "a"], found["links"])
        ticket = {key: added[key] for key in ("id", "title", "text", "done", "repo")}
        self.save(name, [*plan["boxes"], ticket], [*plan["links"], [added["id"], "a"]])
        self.ask("make", id=name)
        self.ask("start", id=name)
        keys = {one["id"]: one["ticket"] for one in plans.read(self.control, name)["boxes"]}
        self.assertIn(keys[added["id"]], plans.before(self.control, self.state)[keys["a"]])


class NoCITest(PlanCase):
    def look(self, listed):
        self.tracker.path.write_text(json.dumps({"tickets": {}, "no_ci": listed}))
        watcher = Watcher(Shared(self.tracker, self.state, self.control, SCOPE), 1, 1)
        with mock.patch.object(self.tracker, "conflict", return_value=False):
            return watcher._look(MergeRequest("portal", 1, "open", "abc"), {}, 1000.0, True)[0]

    def test_a_repo_without_a_ci_file_has_none_at_once(self):
        self.assertEqual(self.look(["portal"])["ci"], "none")

    def test_one_that_may_have_a_ci_file_waits_for_its_run(self):
        self.assertEqual(self.look([])["ci"], "running")

    def test_a_commit_holds_ci_when_a_folder_of_it_does(self):
        folders = {"": [".github", "main.py"], ".github": [".github/workflows"], ".github/workflows": []}
        self.assertFalse(ci.listed_ci(lambda folder: list(folders[folder])))
        folders[".github/workflows"] = [".github/workflows/test.yaml"]
        self.assertTrue(ci.listed_ci(lambda folder: list(folders[folder])))
