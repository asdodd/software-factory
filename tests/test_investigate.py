import json
import os
import sys
import time
from unittest import mock

from factory import investigate, lessons, recurring, recurring_run, tab_trouble
from factory.board_tab import Source
from factory.looked import looked
from factory.store import Halt, log_event
from tests.test_recurring import RecurringCase, git

LOOKS = """
import json, pathlib, re, sys
prompt = sys.argv[1]
events = re.search(r"- (\\S+what-happened.txt)", prompt)[1]
pathlib.Path(sys.argv[2]).write_text(prompt + pathlib.Path(events).read_text())
repo = re.search(r'"repo": "([^"]+)"', prompt)[1]
print(json.dumps([{"repo": repo, "title": "Say how to run one test", "plan": "The profile lacks it."}]))
"""


CAUSE = """
import json, pathlib, re, sys
pathlib.Path(sys.argv[2]).write_text(sys.argv[1])
repo = re.search(r"- (\\S+): worktrees/", sys.argv[1])[1]
print(json.dumps([{"repo": repo, "title": "Close it", "plan": "It leaks."}]))
"""


class InvestigateTest(RecurringCase):
    def setUp(self):
        super().setUp()
        self.kit, remote = lessons.kit_name(), self.dir / "remote.git"
        clone = self.dir / "repos" / self.kit
        git("init", "-q", "--bare", "-b", "main", remote)
        git("clone", "-q", remote, clone)
        git("-C", clone, "commit", "-q", "--allow-empty", "-m", "first")
        git("-C", clone, "push", "-q", "origin", "HEAD:main")
        script, self.seen = self.dir / "looks.py", self.dir / "seen.txt"
        script.write_text(LOOKS)
        folders = {"state_dir": str(self.state), "control_dir": str(self.state)}
        self.cfg = {
            "supervisor": {**folders, "max_agents": 1, "max_per_model": 0},
            "agent": {"suggest": [sys.executable, str(script), "{prompt}", str(self.seen)], "model_args": []},
        }
        log_event(self.state, "start", "A-1")
        for _ in range(2):
            log_event(self.state, "wake", "A-1", ok=False, error="exit 3")

    def look(self):
        one = recurring_run.Recurring(investigate.TASK, self.cfg, self.dir)
        with mock.patch.dict(os.environ, {"GIT_CONFIG_GLOBAL": os.devnull}):
            while one.step():
                pass

    def page(self):
        return tab_trouble.view(Source("factory.toml", self.state, self.state, self.dir / "tickets"), time.time())

    def test_a_look_becomes_a_suggestion_and_the_page_says_how_it_stands(self):
        self.assertIn("Investigate With an Agent", self.page())
        investigate.ask(self.state, "A-1")
        self.assertIn("as soon as one is free", self.page())
        self.look()
        self.assertIn("2 runs failed, the last with: exit 3", self.seen.read_text())
        self.assertIn('"error": "exit 3"', self.seen.read_text())
        [item] = recurring.items(self.state)
        self.assertEqual((item["repo"], item["title"]), (self.kit, "Say how to run one test"))
        self.assertIn("Found by looking into A-1.", item["plan"])
        self.assertIn("suggested 1 change on", self.page())
        self.assertEqual(list((self.dir / "worktrees").iterdir()), [])

    def test_a_failed_look_is_tried_again_after_an_hour(self):
        self.cfg["agent"]["suggest"] = [sys.executable, "-c", "import sys; sys.exit(4)"]
        investigate.ask(self.state, "A-1")
        self.look()
        self.assertFalse(investigate.due(self.state, time.time()))
        self.assertIn("The last try failed", self.page())
        self.assertTrue(investigate.due(self.state, time.time() + recurring_run.RETRY_SECONDS + 1))

    def test_the_supervisor_starts_the_run_unless_everything_is_halted(self):
        investigate.ask(self.state, "A-1")
        self.sv.set_halt(Halt(all=True))
        self.sv.tend_recurring()
        self.assertNotIn(investigate.KEY, json.dumps(self.launcher.calls))
        self.sv.set_halt(Halt())
        self.sv.tend_recurring()
        self.assertIn(investigate.KEY, json.dumps(self.launcher.calls))

    def test_the_cause_of_an_environments_problem_is_looked_for_in_its_repo(self):
        script = self.dir / "cause.py"
        script.write_text(CAUSE)
        self.cfg["agent"]["suggest"][1] = str(script)
        self.cfg["scope"] = {"repos": ["nowhere"]}
        investigate.ask_cause(self.state, "ab12", "Ops: web is down", "- web: no answer", self.kit, time.time())
        self.assertIn("as soon as one is free", looked(self.state, "fix:ab12", "", ""))
        self.look()
        self.assertIn("Ops: web is down\n- web: no answer", self.seen.read_text())
        [item] = recurring.items(self.state)
        self.assertEqual((item["repo"], item["title"], item["source"]), (self.kit, "Close it", "Suggested Fixes"))
        self.assertIn("Found by looking into Ops: web is down.", item["plan"])
        self.assertIn("suggested 1 change on", looked(self.state, "fix:ab12", "", ""))

    def test_only_a_ticket_the_page_lists_can_be_looked_into(self):
        with self.assertRaisesRegex(SystemExit, "isn't a ticket"):
            investigate.ask(self.state, "A-9")
