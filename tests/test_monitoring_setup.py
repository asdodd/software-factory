import json
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from factory import board_tabs, monitoring_setup, plugins, setup_chat
from factory.board_tab import Source
from factory.probing import probes

PROBE = """from factory.probing import OK, Field, Result, declare


@declare(Field("queue", "Queue", needed=True))
def queue(check):
    "A queue of the project."
    return [Result(check.name, OK)]


PROBES = {"project-queue": queue}
"""
PAGE = """from dataclasses import replace

from factory import tab_environments

TAB = replace(tab_environments.TAB, view=lambda source, now: "<p>Ours</p>")
"""
CONFIG = """[supervisor]
state_dir = "{root}/state"
control_dir = "{root}/control"

[tickets]
kind = "file"
file = "{root}/tickets.json"
"""
ENVIRONMENT = {"checks": [{"name": "Jobs", "kind": "project-queue", "queue": "jobs"}]}


class MonitoringSetupTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.folder = self.root / f"plugins_{self._testMethodName}"
        self.folder.mkdir()
        (self.folder / "__init__.py").touch()
        for patch in (
            mock.patch.object(plugins, "FOLDER", self.folder),
            mock.patch.object(sys, "path", [tmp.name, *sys.path]),
            mock.patch.dict(plugins.BROKEN, clear=True),
        ):
            patch.start()
        self.addCleanup(board_tabs.refresh)
        self.addCleanup(mock.patch.stopall)
        self.config = self.root / "factory.toml"
        self.config.write_text(CONFIG.format(root=self.root.as_posix()))

    def proposed(self, *files, environments=()):
        asked = [{"name": name, "value": value, "source": "the repo"} for name, value in (*files, *environments)]
        return monitoring_setup.check(self.config, asked, {}, [])

    def name(self, stem):
        return f"plugins/{stem}.py"

    def test_nothing_is_written_until_it_is_installed_and_then_the_check_and_page_work(self):
        proposals, refused = self.proposed(
            (self.name("probe_queue"), PROBE),
            (self.name("tab_health"), PAGE),
            environments=[("Test", ENVIRONMENT)],
        )
        self.assertEqual(refused, [])
        self.assertEqual(list(self.folder.glob("probe_*")), [])
        self.assertFalse(monitoring_setup.done(self.root / "state"))
        monitoring_setup.install(str(self.config), proposals)
        self.assertIn("project-queue", probes())
        self.assertIn('kind = "project-queue"', self.config.read_text())
        self.assertTrue(monitoring_setup.done(self.root / "state"))
        board_tabs.refresh()
        [page] = [tab for tab in board_tabs.TABS if tab.name == "environments"]
        self.assertEqual(
            page.view(Source(str(self.config), self.root, self.root, self.root), time.time()), "<p>Ours</p>"
        )

    def test_a_refresh_rewrites_an_adapter_and_it_is_read_again(self):
        monitoring_setup.install(str(self.config), self.proposed((self.name("probe_queue"), PROBE))[0])
        self.assertIn("project-queue", probes())
        time.sleep(0.02)
        newer = PROBE.replace('{"project-queue": queue}', '{"project-jobs": queue}')
        monitoring_setup.install(str(self.config), self.proposed((self.name("probe_queue"), newer))[0])
        self.assertIn("project-jobs", probes())
        self.assertNotIn("project-queue", probes())

    def test_an_adapter_that_cant_be_used_leaves_everything_as_it_was(self):
        before = self.config.read_text()
        for stem, text in (
            ("probe_broken", "import nothing_like_this"),
            ("tab_no_button", PAGE.replace("view=", "body='', view=")),
        ):
            proposals, _ = self.proposed((self.name(stem), text), environments=[("Test", {"shared": {"repo": "a"}})])
            with self.assertRaisesRegex(SystemExit, "Nothing was saved"):
                monitoring_setup.install(str(self.config), proposals)
            self.assertFalse((self.folder / f"{stem}.py").exists())
        self.assertEqual(self.config.read_text(), before)

    def test_only_its_own_adapters_can_be_written(self):
        (self.folder / "probe_mine.py").write_text(PROBE)
        proposals, refused = self.proposed(
            (self.name("probe_mine"), PROBE),
            (self.name("tickets_mine"), PROBE),
            ("plugins/../factory/probe_x.py", PROBE),
            (self.name("probe_typo"), "def ("),
        )
        self.assertEqual(proposals, {})
        self.assertEqual(len(refused), 4)

    def test_the_agent_reads_but_never_what_holds_secrets(self):
        agent = {"suggest": ["claude", "-p", "--allowedTools", "Read,Grep", "--disallowedTools", "Bash,Edit"]}
        command = setup_chat.limited(agent, "monitoring", self.root / "state", self.root / "control")
        self.assertIn("Read,Grep", command)
        self.assertIn(f"Read(/{(self.root / 'control').resolve().as_posix()}/**)", command[-1])
        self.assertIn("Read", setup_chat.limited(agent, "environments", self.root, self.root)[-1].split(","))

    def test_the_drawer_shows_all_the_code_before_it_is_installed(self):
        proposals, _ = self.proposed((self.name("probe_queue"), PROBE))
        shown = monitoring_setup.rows(proposals)
        self.assertIn("A queue of the project.", shown)
        self.assertIn("Read it before you", shown)
        json.dumps(proposals)


if __name__ == "__main__":
    unittest.main()
