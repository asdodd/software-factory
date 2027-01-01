import tempfile
import unittest
from pathlib import Path

from factory import tab_first_tasks, tab_start_here, teaching, tour
from factory.board_tab import Source
from factory.store import UpNext, Waiting, write_up_next


def ticket(key, priority="Low", repos=("portal",), waits=(), text="short"):
    return Waiting(
        key=key,
        title=f'Title of "{key}" <b>',
        priority=priority,
        rank=1,
        status="",
        url=f"https://tracker.example.com/{key}",
        repos=list(repos),
        created=0,
        waits_for=list(waits),
        text=text,
    )


class OnboardingTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.state = self.root / "state"
        self.state.mkdir()
        config = self.root / "factory.toml"
        config.write_text('[scope]\nprojects = ["AB"]\nrepos = ["portal"]\n')
        self.source = Source(str(config), self.state, self.root / "control", self.root / "tickets")

    def waiting(self, *tickets, auto=False):
        write_up_next(self.state, UpNext(at=1, auto=auto, tickets=list(tickets)))

    def test_first_tasks_are_small_free_and_not_urgent_shortest_first(self):
        found = tab_first_tasks.suited(
            UpNext(
                at=1,
                auto=False,
                tickets=[
                    ticket("AB-1", text="long " * 20),
                    ticket("AB-2", priority="High"),
                    ticket("AB-3", repos=("portal", "billing")),
                    ticket("AB-4", waits=("AB-1",)),
                    ticket("AB-5"),
                ],
            )
        )
        self.assertEqual([t["key"] for t in found], ["AB-5", "AB-1"])

    def test_with_no_ticket_or_repo_an_example_is_shown_and_says_so(self):
        for view in (tab_first_tasks.view, tab_start_here.view):
            shown = view(self.source, 0)
            self.assertIn("This is an example", shown)
            self.assertNotIn("<button", shown)

    def test_a_repo_gets_a_guide_once_and_then_opens_it(self):
        (self.root / "repos" / "portal" / ".git").mkdir(parents=True)
        self.assertIn('data-about="guide:portal"', tab_start_here.view(self.source, 0))
        teaching.command(self.state, {"do": "ask", "question": "Map it", "about": "guide:portal"}, 100)
        (note,) = teaching.every(self.state)
        shown = tab_start_here.view(self.source, 0)
        self.assertIn(f'data-open="{note["id"]}">Writing...', shown)
        teaching.fail(self.state, teaching.next_up(self.state), "It broke.")
        self.assertIn(">Write Guide<", tab_start_here.view(self.source, 0))

    def test_a_ticket_title_is_escaped_and_a_claiming_factory_is_said(self):
        self.waiting(ticket("AB-5"), auto=True)
        shown = tab_first_tasks.view(self.source, 0)
        self.assertNotIn("<b>", shown)
        self.assertIn('data-about="ticket:AB-5"', shown)
        self.assertIn(">AB-5</a>", shown)
        self.assertIn("may take one of these", shown)

    def test_both_pages_have_a_stop_in_the_main_tour(self):
        pages = [one["page"] for one in tour.steps(frozenset(), {})["main"]]
        self.assertEqual((pages.count("start-here"), pages.count("first-tasks")), (1, 1))
