import contextlib
import json
import queue
import tempfile
import threading
import unittest
import urllib.error
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler
from pathlib import Path

from factory import tour
from factory.board_input import TOOL_SETTINGS, made_up_tools, reaches_outside
from factory.board_tab import OWN_PAGES
from factory.board_tabs import FEATURES, TABS
from factory.knobs import KNOBS, URL
from factory.local_server import LocalServer
from factory.practice import Practice
from factory.tab_start import ALL_PAGES, IN_A_TICKET, OWN, PARTS, TAB, items


class ItemsTest(unittest.TestCase):
    def test_every_feature_has_a_line_and_a_button(self):
        found = items()
        self.assertEqual(len(found), len(OWN) + len(PARTS) + len(FEATURES) - 1)
        self.assertEqual([one.name for one in found if one.go == "keys"], ["Hot Keys"])
        pages = {one.go for one in found if not one.under}
        for one in found:
            with self.subTest(one.name):
                self.assertTrue(one.about)
                self.assertTrue(one.go or one.show)
                if one.under:
                    self.assertIn(one.under, pages)
                elif one.group not in (ALL_PAGES, IN_A_TICKET):
                    self.assertTrue(one.go)

    def test_what_is_switched_off_is_not_listed(self):
        names = {one.name for one in items(frozenset({"tab_todos", "extra_new_ticket"}))}
        self.assertNotIn("To-Dos", names)
        self.assertNotIn("New Ticket", names)
        self.assertIn("Line Up", names)

    def test_a_part_goes_with_its_page(self):
        names = {one.name for one in items(frozenset({"tab_environments"}))}
        self.assertNotIn("Check Operations With an Agent", names)
        self.assertIn("Set Up With Agent", names)

    def test_the_tour_takes_a_pages_words_from_the_list(self):
        with tempfile.TemporaryDirectory() as folder:
            source = type("Source", (), {"control": Path(folder)})()
            said = json.loads(TAB.views["start-tour"](source, 0))["main"]
        first = {one["page"]: one["more"] for one in reversed(said)}
        self.assertTrue(first["board"].startswith("Every ticket the factory works on"))
        self.assertTrue(first["todos"].startswith(next(one.about for one in items() if one.go == "todos")))

    def test_the_tour_has_a_pages_steps_only_while_it_is_on(self):
        everything = tour.steps(frozenset(), {})
        without = tour.steps(frozenset({"tab_todos", "extra_new_ticket"}), {})
        names = [one["name"] for one in without["main"]]
        self.assertIn("To-Dos", [one["name"] for one in everything["main"]])
        self.assertNotIn("To-Dos", names)
        self.assertNotIn("New Ticket", names)
        self.assertNotIn("Sorting To-Dos", [one["name"] for one in without["deeper"]["Tickets"]])
        self.assertEqual(names[0], "What This Is For")
        self.assertEqual(names[-1], "Hot Keys")

    def test_the_main_tour_stays_short(self):
        self.assertLessEqual(len(tour.steps(frozenset(), {})["main"]), tour.MOST_STOPS)

    def test_each_page_of_the_sidebar_has_a_step_in_the_tour(self):
        said = tour.steps(frozenset(), {})["main"]
        pages = {name for _, _, name, *_ in OWN_PAGES} | {one.name for one in TABS}
        self.assertEqual(pages - {one["page"] for one in said}, set())


def _asked(calls: list[str]) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            calls.append(self.path)
            self.send_response(200)
            self.end_headers()

    return Handler


class PracticeTest(unittest.TestCase):
    def test_no_check_that_runs_a_program_or_calls_an_address(self):
        for kind in ("command", "web"):
            line = f'environments-check {json.dumps({"checks": [{"kind": kind}]})}'
            self.assertTrue(reaches_outside(line), line)
        self.assertFalse(reaches_outside('environments-set {"checks": [{"kind": "aws-alarms"}]}'))
        self.assertFalse(reaches_outside("claim SIM-1"))

    def test_no_address_or_tool_is_taken_from_the_settings(self):
        self.assertLessEqual({name for name, knob in KNOBS.items() if knob.kind == URL}, set(TOOL_SETTINGS))
        typed = {"code.url": "http://typed.example", "code.kind": "gitlab", "supervisor.max_tickets": 7}
        line = f"settings-check {json.dumps(typed)}"
        self.assertEqual(made_up_tools(line), 'settings-check {"supervisor.max_tickets": 7}')
        self.assertTrue(reaches_outside('settings {"tickets.url": "http://typed.example"}'))
        self.assertFalse(reaches_outside('settings {"supervisor.max_tickets": 7}'))

    def test_one_at_a_time_and_it_stops_by_itself(self):
        practice = Practice(minutes=0.1)
        self.addCleanup(practice.stop)
        ok, link = practice("start", 0)
        self.assertTrue(ok, link)
        self.assertEqual(practice("start", 0), (True, link))
        with urllib.request.urlopen(link.partition("#")[0]) as page:
            self.assertIn("<title>PRACTICE", page.read().decode())
        calls: list[str] = []
        site = LocalServer(("127.0.0.1", 0), _asked(calls))
        self.addCleanup(site.server_close)
        self.addCleanup(site.shutdown)
        threading.Thread(target=site.serve_forever, daemon=True).start()
        typed = json.dumps({"code.url": f"http://127.0.0.1:{site.server_port}/"})
        for command in ("settings-check", "settings"):
            sent = urllib.parse.urlencode({"line": f"{command} {typed}"}).encode()
            with contextlib.suppress(urllib.error.HTTPError):
                urllib.request.urlopen(link.partition("#")[0], sent, timeout=60).close()
        self.assertEqual(calls, [])
        running = practice.running
        assert running
        done: queue.Queue[int] = queue.Queue()
        threading.Thread(target=lambda: done.put(running.wait()), daemon=True).start()
        self.assertEqual(done.get(timeout=60), 0)
        self.assertEqual(practice("", 0), (True, ""))


if __name__ == "__main__":
    unittest.main()
