"""The simulator end to end: the real board, supervisor and runners in a process of their own."""

import json
import os
import re
import signal
import subprocess
import sys
import tempfile
import threading
import time
import tomllib
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import redirect_stderr
from html import unescape
from io import StringIO
from pathlib import Path
from unittest.mock import Mock, patch
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import urlopen

from factory import board_sim
from factory.board import LABELS
from factory.board_sim import Simulation
from factory.tracker import FileTracker

KIT = Path(__file__).parent.parent
SECONDS = 300
WRITING_SECONDS = 14
SIM = ("-m", "factory.board_sim")
LATE_CI = """
import sys
from factory import board_sim
world = board_sim.Simulation.world
board_sim.Simulation.world = lambda self, now: world(self, now - 2)
sys.exit(board_sim.main())
"""


WRITING_CHECK = f"""
import os, sys, time
from factory import board_sim, check
def find(path):
    until, much = time.monotonic() + {WRITING_SECONDS}, "still checking " * 100_000
    while time.monotonic() < until:
        os.lseek(sys.stderr.fileno(), 0, os.SEEK_SET)
        print(much, file=sys.stderr, flush=True)
    return []
check.find = find
sys.exit(board_sim.main())
"""
EVERY_KIND_SEEN = """
import os, sys, threading, time
from pathlib import Path
from factory import board, board_sim, store
write, looking, seen = store.write_atomic, threading.local(), set()
def look():
    config = next(Path(os.environ["TMPDIR"]).glob("board-sim-*/factory.toml"), None)
    if config is None or getattr(looking, "now", False):
        return
    looking.now = True
    try:
        for card in board.cards(board.Sources.from_config(str(config)), time.time()):
            if card.kind not in seen:
                seen.add(card.kind)
                with open(os.environ["SEEN_KINDS"], "a") as f:
                    f.write(card.kind + chr(10))
    except Exception as e:
        print(f"could not look at the cards: {e!r}", file=sys.stderr, flush=True)
    finally:
        looking.now = False
def watched(*args, **kwargs):
    look()
    write(*args, **kwargs)
    look()
store.write_atomic = board_sim.write_atomic = watched
sys.exit(board_sim.main())
"""


STOP_AS_THE_LOOP_STARTS = """
import sys, threading
from factory import board_sim
start, close = threading.Thread.start, board_sim.Simulation.close
def started(thread):
    start(thread)
    if thread.name.endswith("(_loop)"):
        raise KeyboardInterrupt
def closed(sim):
    close(sim)
    print("closed the simulation", file=sys.stderr, flush=True)
threading.Thread.start, board_sim.Simulation.close = started, closed
sys.exit(board_sim.main())
"""


def ignore_interrupts():
    """As a shell does to what it starts in the background."""
    signal.signal(signal.SIGINT, signal.SIG_IGN)


class BoardSimTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.temp, self.home = Path(self.tmp.name) / "temp", Path(self.tmp.name) / "home"
        self.temp.mkdir()
        self.home.mkdir()

    def start(self, *args, run=SIM, **extra):
        env = {**os.environ, "TMPDIR": str(self.temp), "HOME": str(self.home), **extra}
        env.pop("CLAUDE_CONFIG_DIR", None)
        env.pop("FACTORY_RUN", None)
        env["BROWSER"] = extra.get("BROWSER", "true %s")
        self.errors = tempfile.TemporaryFile("w+")
        self.addCleanup(self.errors.close)
        sim = subprocess.Popen(
            [sys.executable, "-B", *run, "--port", "0", "--limits", "requests", *args],
            cwd=KIT,
            env=env,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=self.errors,
            text=True,
            preexec_fn=ignore_interrupts,
        )
        self.addCleanup(sim.communicate)
        self.addCleanup(sim.kill)
        self.link = re.search(r"http://\S+", sim.stdout.readline()).group()
        return sim

    def columns(self):
        with urlopen(self.link + "cards", timeout=10) as answer:
            page = answer.read().decode()
        found, self.links = {}, {}
        for section in page.split("<section")[1:]:
            name = re.search(r"<h2>(.*?) \(", section).group(1)
            for article in section.split("<article ")[1:]:
                key = re.search(r'data-key="([\w-]+)"', article).group(1)
                self.links[key] = re.findall(r'href="(.*?)"', article)
                found[key] = (name, unescape(re.sub(r"<[^>]+>", " ", article)))
        return found

    def until(self, what, met):
        deadline = time.time() + SECONDS
        while time.time() < deadline:
            found = self.columns()
            if met(found):
                return found
            time.sleep(0.1)
        self.fail(f"never saw {what}: {found}\nThe simulator said: {self.said()}")

    def said(self):
        self.errors.seek(0)
        return self.errors.read()[-3000:]

    def type(self, line, key=""):
        try:
            with urlopen(self.link, data=urlencode({"key": key, "line": line}).encode(), timeout=30) as answer:
                return answer.read().decode()
        except HTTPError as e:
            with e:
                return e.read().decode()

    def stop(self, sim, sig):
        sim.send_signal(sig)
        out, _ = sim.communicate(timeout=SECONDS)
        self.assertEqual(sim.returncode, 0, self.said())
        self.assertIn("deleted the simulated tickets", out)
        self.assertEqual(list(self.temp.iterdir()), [])
        self.assertEqual(list(self.home.iterdir()), [])

    def test_tickets_made_while_the_world_goes_on_all_stay(self):
        path = self.temp / "tracker.json"
        path.write_text('{"tickets": {}}')
        sim = Simulation.__new__(Simulation)
        sim.tracker, sim.is_down = path, ""

        def make(_):
            key = FileTracker(path).create("SIM", "Made", "Do it.")
            sim.act(f"rank {key} High")
            return key

        with ThreadPoolExecutor(8) as people:
            made = list(people.map(make, range(80)))
        kept = json.loads(path.read_text())["tickets"]
        self.assertEqual(len(set(made)), 80)
        self.assertEqual({key: one["priority"] for key, one in kept.items()}, dict.fromkeys(made, "High"))

    def test_the_simulator_goes_on_after_any_error(self):
        sim = Simulation.__new__(Simulation)
        sim.closing = threading.Event()
        errors = [KeyError("a ticket"), subprocess.TimeoutExpired("git", 10)]

        def tick():
            if errors:
                raise errors.pop()
            sim.closing.set()

        sim.tick = tick
        with redirect_stderr(StringIO()) as said:
            sim._loop()
        self.assertIn("trying again after TimeoutExpired", said.getvalue())
        self.assertIn("trying again after KeyError", said.getvalue())

    def test_close_waits_for_a_runner_that_is_slow_to_end(self):
        sim = Simulation.__new__(Simulation)
        root = Path(self.tmp.name)
        sim.root, sim.state, sim.looking, sim.closing = root, root / "state", None, threading.Event()
        sim.loop = threading.Thread(target=sim.closing.wait)
        sim.loop.start()
        release = threading.Event()
        self.addCleanup(release.set)
        runner = threading.Thread(target=release.wait, daemon=True)
        runner.start()
        stops = []
        sim.runners = {"SIM-1": (Mock(stop=lambda: stops.append(1) if len(stops) < 2 else release.set()), runner)}
        with patch.object(board_sim, "JOIN_SECONDS", 0.01), patch.object(board_sim, "STOP_AGAIN_SECONDS", 0.01):
            sim.close()
        self.assertFalse(runner.is_alive())

    def test_it_stops_cleanly_while_its_setup_watch_is_still_writing(self):
        sim = self.start("--tickets", "0", run=("-c", WRITING_CHECK))
        deadline = time.time() + SECONDS
        while "still checking" not in self.said() and time.time() < deadline:
            time.sleep(0.05)
        self.stop(sim, signal.SIGINT)

    def test_a_stop_as_its_loop_starts_still_closes_the_simulation(self):
        sim = self.start("--tickets", "0", run=("-c", STOP_AS_THE_LOOP_STARTS))
        out, _ = sim.communicate(timeout=SECONDS)
        self.assertEqual(sim.returncode, 0, self.said())
        self.assertIn("closed the simulation", self.said())
        self.assertEqual(list(self.temp.iterdir()), [])

    def test_clean_up_takes_one_ticket_whole_and_keeps_part_of_another(self):
        def cleaned(found):
            return {"SIM-29", "SIM-33"} <= set(found) and all(
                "Clean up what it left" in found[key][1] for key in ("SIM-29", "SIM-33")
            )

        sim = self.start("--pace", "0.2", "--claim", "auto", "--max-tickets", "99")
        self.until("both closed tickets to wait for clean-up", cleaned)
        self.assertIn("Cleaned up SIM-29: deleted", self.type("cleanup", "SIM-29"))
        self.assertIn("kept 1", self.type("cleanup", "SIM-33"))
        found = self.until("only the kept one", lambda c: "SIM-29" not in c)
        self.assertIn("uncommitted or untracked files", found["SIM-33"][1])
        self.stop(sim, signal.SIGTERM)

    def test_it_starts_with_every_column_filled_and_stops_clean_while_agents_work(self):
        sim = self.start("--pace", "30")
        self.until(
            "all four columns",
            lambda c: {name for name, _ in c.values()} == {"Needs You", "Working", "Waiting on CI", "Not Running"},
        )
        self.stop(sim, signal.SIGINT)

    def test_its_tickets_reach_every_state_the_board_can_show(self):
        """A state can be over before a busy computer serves the page, so the cards are also read at every write."""
        kinds, seen = Path(self.tmp.name) / "kinds", set()
        args = ("--pace", "1", "--claim", "auto", "--max-tickets", "99")
        sim = self.start(*args, run=("-c", EVERY_KIND_SEEN), SEEN_KINDS=str(kinds))

        def all_seen(found):
            seen.update(re.search(r'data-kind="([\w-]*)"', text).group(1) for _, text in found.values())
            seen.update(kinds.read_text().split() if kinds.exists() else ())
            return seen >= set(LABELS)

        try:
            found = self.until("every kind of card", all_seen)
        except AssertionError:
            self.fail(f"never saw {set(LABELS) - seen}")
        self.assertRegex(found["SIM-17"][1], r"^.*SIM-17: Use the new customer IDs in every service")
        self.assertRegex(
            found["SIM-17"][1], r"portal\s+MR 17 \(open.*search\s+MR 17 \(open.*billing\s+MR 17 \(merged\)"
        )
        self.until(
            "CI progress under each repo's MR",
            lambda c: re.search(
                r"portal\s+MR 17 \(open, CI running\)\s+test: [\w ]+, step \d of 7\s+"
                r"search\s+MR 17 \(open, CI running\)\s+unit-tests: job 2 of 4",
                c["SIM-17"][1],
            ),
        )
        self.stop(sim, signal.SIGTERM)

    def test_other_people_can_do_things_to_a_ticket(self):
        sim = self.start("--pace", "0.2", "--claim", "auto", "--max-tickets", "99")
        self.until(
            "three MRs from nothing",
            lambda c: "SIM-18" in c
            and all(re.search(rf"{repo}\s+MR 18 \(open", c["SIM-18"][1]) for repo in ("portal", "billing", "search")),
        )
        for line in (
            "merge SIM-18 portal",
            "edit SIM-4 Search ignores case",
            "move SIM-4 Ready for QA",
            "close SIM-19",
            "release SIM-2",
            "delete SIM-3",
        ):
            sim.stdin.write(f"{line}\n")
        sim.stdin.flush()
        self.until(
            "what they did",
            lambda c: "Plan paused" in c["SIM-2"][1]
            and "SIM-3" not in c
            and re.search(r"portal\s+MR 18 \(merged\)", c["SIM-18"][1])
            and "SIM-4: Search ignores case" in c["SIM-4"][1]
            and "Ready for QA" in c["SIM-4"][1]
            and "Closed without a merge. Clean up" in c["SIM-19"][1],
        )
        self.stop(sim, signal.SIGTERM)

    def test_a_reply_and_a_merge_take_a_ticket_to_the_end(self):
        sim = self.start("--pace", "0.2", "--tickets", "2", "--claim", "auto")
        found = self.until("the plan to approve", lambda c: "SIM-2" in c and c["SIM-2"][0] == "Needs You")
        self.assertIn("Waiting on: plan approval", found["SIM-2"][1])
        self.assertIn("Sent to SIM-2", self.type("go ahead", "SIM-2"))
        self.until(
            "both ready to merge", lambda c: len(c) == 2 and all("Ready for a person" in text for _, text in c.values())
        )
        pages = ("SIM-2: Move invoices", "billing MR 2: Move invoices")
        for link, wanted in zip(self.links["SIM-2"], pages, strict=True):
            with urlopen(link, timeout=10) as answer:
                self.assertIn(wanted, answer.read().decode())
        sim.stdin.write("merge SIM-2\n")
        sim.stdin.flush()
        found = self.until("SIM-2 to clean up after its merge", lambda c: "Clean up what it left" in c["SIM-2"][1])
        self.assertEqual(found["SIM-2"][0], "Needs You")
        self.assertIn("branch ai/SIM-2 in billing", found["SIM-2"][1])
        self.assertEqual(self.type("cleaned", "SIM-2"), "SIM-2 is cleaned up")
        self.assertNotIn("SIM-2", self.columns())
        self.stop(sim, signal.SIGTERM)

    def test_ci_that_ends_late_is_looked_at_again_at_the_simulators_pace(self):
        """On a busy computer the made up CI ends after its usual time, when the first look is over."""
        sim = self.start("--pace", "0.2", "--tickets", "1", "--claim", "auto", run=("-c", LATE_CI))
        self.until("the MR ready to merge", lambda c: "Ready for a person" in c.get("SIM-1", ("", ""))[1])
        self.stop(sim, signal.SIGTERM)

    def view(self, name):
        with urlopen(self.link + name, timeout=10) as answer:
            return unescape(answer.read().decode())

    def test_the_whole_context_what_got_done_and_a_release(self):
        sim = self.start("--pace", "0.2", "--tickets", "4")
        self.until(
            "the plan to approve",
            lambda c: "Waiting on: plan approval" in c.get("SIM-2", ("", ""))[1] and self.links["SIM-2"],
        )
        for part in (
            'data-approve="yes"',
            "Move invoices to the new tax service",
            "keep the old one as a fallback",
            f"{self.links['SIM-2'][0]}",
            'data-who="Agent"',
        ):
            self.assertIn(part, self.view("context/SIM-2"))
        self.type("Approved. Go ahead.", "SIM-2")
        self.until(
            "its answer in the conversation",
            lambda _: 'I got your message, "Approved. Go ahead."' in self.view("context/SIM-2"),
        )
        self.assertEqual(re.findall(r">(SIM-9\d+)</a>", self.view("done")), [f"SIM-90{n}" for n in range(1, 8)])
        self.assertIn("Released SIM-4.", self.type("release claim", "SIM-4"))
        self.assertNotIn("SIM-4", self.columns())
        self.stop(sim, signal.SIGTERM)

    def test_a_tracker_that_does_not_answer_shows_until_it_does(self):
        sim = self.start("--pace", "0.2", "--tickets", "4")
        self.until("a ticket", lambda c: "SIM-4" in c)
        alone, everywhere = "Jira did not answer about this ticket", 'data-text="Jira did not answer"'
        for line, met in (
            ("hide SIM-4", lambda c: alone in c["SIM-4"][1]),
            ("show SIM-4", lambda c: alone not in c["SIM-4"][1]),
            ("down", lambda _: everywhere in self.view("cards")),
            ("up", lambda _: everywhere not in self.view("cards")),
        ):
            sim.stdin.write(f"{line}\n")
            sim.stdin.flush()
            self.until(line, met)
        self.stop(sim, signal.SIGTERM)

    def test_taking_over_and_halting_act_on_the_simulation_only(self):
        sim = self.start("--pace", "30", "--tickets", "3", "--claim", "auto")
        self.until("a working agent", lambda c: "SIM-1" in c and c["SIM-1"][0] == "Working")
        self.type("takeback", "SIM-3")
        self.until(
            "SIM-3 driven by the person",
            lambda c: re.search(r"Driver\s+you|In your conversation|in your conversation", c["SIM-3"][1]),
        )
        self.type("halt")
        self.until(
            "every ticket halted",
            lambda c: len(c) == 3 and all(column == "Not Running" and "Halted" in text for column, text in c.values()),
        )
        self.type("resume")
        self.until(
            "each ticket back where it was", lambda c: [c[f"SIM-{n}"][0] for n in (1, 2)] == ["Working", "Needs You"]
        )
        self.type("halt", "SIM-1")
        self.until("one ticket halted", lambda c: [c[f"SIM-{n}"][0] for n in (1, 2)] == ["Not Running", "Needs You"])
        self.stop(sim, signal.SIGTERM)

    def test_a_subcontractors_branch_moves_to_the_mrs_when_one_is_opened(self):
        sim = self.start("--pace", "0.2")
        self.until(
            "two MRs and a branch",
            lambda c: re.search(
                r"MRs\s+search\s+MR 15.*portal\s+MR 15.*payroll-by-acme\s+ai/SIM-15 \(no MR yet",
                c["SIM-15"][1],
                re.DOTALL,
            ),
        )
        self.until(
            "two repos, one MR with CI running and one branch",
            lambda c: re.search(
                r"MRs\s+search\s+MR 32 \(open, CI running\).*payroll-by-acme\s+ai/SIM-32 \(no MR yet",
                c["SIM-32"][1],
                re.DOTALL,
            ),
        )
        sim.stdin.write("open SIM-15\n")
        sim.stdin.flush()
        self.until(
            "three MRs and no branch",
            lambda c: re.search(r"payroll-by-acme\s+MR 15", c["SIM-15"][1]) and "no MR yet" not in c["SIM-15"][1],
        )
        self.stop(sim, signal.SIGTERM)

    def up_next(self):
        return re.findall(r'data-claim="([\w-]+)"', self.view("ready"))

    def test_a_ready_ticket_waits_until_it_is_picked(self):
        sim = self.start("--pace", "30", "--tickets", "18")
        self.until(
            "the ready tickets, most urgent first", lambda _: self.up_next() == ["SIM-1", "SIM-18", "SIM-5", "SIM-12"]
        )
        self.assertNotIn("SIM-18", self.columns())
        self.assertIn("Claimed SIM-18", self.type("claim SIM-18"))
        self.assertIn("SIM-18", self.columns())
        self.assertEqual(self.up_next(), ["SIM-1", "SIM-5", "SIM-12"])
        sim.stdin.write("rank SIM-12 Highest\nrank SIM-1 Lowest\n")
        sim.stdin.flush()
        self.until("the new order", lambda _: self.up_next() == ["SIM-12", "SIM-5", "SIM-1"])
        self.stop(sim, signal.SIGTERM)

    def count(self):
        with urlopen(self.link + "cards", timeout=10) as answer:
            return re.search(r'<p class="held".*?>(.*?)</p>', answer.read().decode()).group(1)

    def made(self, said):
        self.assertRegex(said, r"^Made [\w-]+ and claimed it")
        return said.split()[1]

    def test_a_ticket_made_on_the_board_gets_its_mr(self):
        sim = self.start("--pace", "0.1", "--tickets", "1")
        asked = {"title": "Made here", "repo": "billing", "text": "Do it.", "claim": True}
        said = self.type(f"new {json.dumps(asked)}")
        key = self.made(said)
        self.until("its MR", lambda c: key in c and re.search(r"billing\s+MR ", c[key][1]))
        self.assertIn(
            "Branch only: ", self.type('repos-add {"repos": [{"name": "maps", "path": "x/maps", "use": "branch"}]}')
        )
        said = self.type(f"new {json.dumps({**asked, 'repo': 'maps'})}")
        key = self.made(said)
        found = self.until("its branch", lambda c: key in c and "no MR yet" in c[key][1])
        self.assertNotRegex(found[key][1], r"maps\s+MR ")
        said = self.type(f"new {json.dumps({**asked, 'repo': ''})}")
        key = self.made(said)
        self.until("an MR in the repo its agent chose", lambda c: key in c and re.search(r"portal\s+MR ", c[key][1]))
        self.stop(sim, signal.SIGTERM)

    def test_a_tool_that_goes_down_leaves_changed_settings_alone(self):
        sim = self.start("--pace", "0.1", "--tickets", "1")
        self.assertIn("is now 7", self.type('settings {"supervisor.max_tickets": 7}'))
        sim.stdin.write("down agents\nup\n")
        sim.stdin.flush()
        deadline = time.time() + SECONDS
        while "done: up" not in self.said() and time.time() < deadline:
            time.sleep(0.1)
        config = tomllib.loads(next(self.temp.glob("board-sim-*/factory.toml")).read_text())
        self.assertEqual((config["supervisor"]["max_tickets"], config["launcher"]["start"]), (7, ["true"]))
        self.stop(sim, signal.SIGTERM)

    def test_a_full_factory_takes_no_more_until_a_ticket_is_done(self):
        for claim in ("pick", "auto"):
            with self.subTest(claim):
                sim = self.start("--pace", "30", "--tickets", "5", "--max-tickets", "3", "--claim", claim)
                self.until("a full factory", lambda _: self.count() == "3 of 3 claimed, so finish one first")
                self.assertIn("already holds 3 ticket(s)", self.type("claim SIM-1"))
                self.assertNotIn("SIM-1", self.columns())
                sim.stdin.write("merge SIM-4\n")
                sim.stdin.flush()
                if claim == "pick":
                    self.until("room for one", lambda _: self.count() == "2 of 3 claimed")
                    self.assertIn("Claimed SIM-1", self.type("claim SIM-1"))
                self.until("the most urgent one claimed", lambda c: "SIM-1" in c and "SIM-5" not in c)
                self.assertEqual(self.count(), "3 of 3 claimed, so finish one first")
                self.stop(sim, signal.SIGTERM)

    def test_it_opens_its_page_in_the_browser(self):
        opened, browser = Path(self.tmp.name) / "opened", Path(self.tmp.name) / "browser"
        browser.write_text(f'#!/bin/sh\necho "$1" > "{opened}"\n')
        browser.chmod(0o755)
        sim = self.start("--tickets", "0", "--open", BROWSER=f"{browser} %s")
        self.columns()
        self.assertEqual(opened.read_text().strip(), self.link)
        self.stop(sim, signal.SIGINT)

    def test_it_can_start_empty(self):
        sim = self.start("--tickets", "0")
        self.assertEqual(self.columns(), {})
        self.stop(sim, signal.SIGINT)


if __name__ == "__main__":
    unittest.main()
