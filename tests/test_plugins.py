import contextlib
import io
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from factory import (
    agent,
    board_page,
    board_tabs,
    catalog,
    check,
    choosing,
    config,
    knobs,
    limits,
    model_access,
    plugins,
    services,
)
from factory.board_tab import Source
from factory.jira import JiraIssues
from factory.remote import CodeHost, Issues
from factory.store import write_record

TEAM_JIRA = """
from factory.jira import JiraIssues

class TeamJira(JiraIssues):
    def create(self, project, title, body):
        return f"{project}-1 for the team"

TICKETS = {"jira": TeamJira, "desk": TeamJira}
"""


FULL_PAGE = """
from factory.board_tab import MONITORING, Tab

TAB = Tab(
    group=MONITORING,
    place=5,
    name="environments",
    title="Our Health",
    icon="",
    view=lambda source, now: "<p>Ours</p>",
    bar='<button type="button" class="ours">Ours</button>',
    body='<div class="found"></div><canvas class="ours"></canvas>',
    style="#environments .ours { color: red; }",
    script="const ours = 'OUR SCRIPT'; '</script>';",
    dialogs='<dialog id="ours"></dialog>',
    views={"ours": lambda source, now: "more"},
)
"""


GATEWAY = """
from factory.model_access import Access


def models(start, env):
    return [{"model": "local-large", "name": "Local Large", "source": "Gateway", "efforts": ["low", "high"]}]


def limits(settings):
    return [{"model": "local-large", "name": "local-large", "chosen": False, "shares": [],
             "limits": [{"unit": "requests", "per": "hour", "limit": 300, "left": 200}]}]


def read(code, out, err):
    return {"result": out.strip(), "is_error": code != 0}


MODELS = {"gateway": Access(
    commands={"first": ["gateway", "run", "{prompt}"], "model_args": ["--use", "{model}"]},
    effort_args=("--think", "{effort}"),
    sign_in="run gateway login",
    source="Gateway",
    models=models,
    limits=limits,
    read=read,
)}
"""


class PluginsTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name) / f"plugins_{self._testMethodName}"
        self.folder.mkdir()
        (self.folder / "__init__.py").touch()
        for patch in (
            mock.patch.object(plugins, "FOLDER", self.folder),
            mock.patch.object(sys, "path", [tmp.name, *sys.path]),
            mock.patch.dict(plugins.BROKEN, clear=True),
        ):
            patch.start()
            self.addCleanup(patch.stop)

    def merged(self, kind, own):
        with contextlib.redirect_stderr(io.StringIO()):
            return plugins.merged(kind, own)

    def test_a_plugin_brings_a_tool_or_takes_the_place_of_the_kits(self):
        (self.folder / "tickets_team.py").write_text(TEAM_JIRA)
        found = self.merged("tickets", services.OWN_TICKETS)
        self.assertEqual(set(found), {*services.OWN_TICKETS, "desk"})
        self.assertIs(services.OWN_TICKETS["jira"], JiraIssues)
        cfg = {
            "tickets": {"kind": "desk", "url": "http://desk"},
            "code": {"kind": "github", "projects": {"portal": "org/portal"}},
        }
        with mock.patch.dict(services.TICKETS, found):
            self.assertEqual(services.make_tracker(cfg).issues.create("T", "A", "B"), "T-1 for the team")
            self.assertEqual(services.token_names(cfg), {"DESK_TOKEN", "GITHUB_TOKEN"})

    def test_settings_ask_for_the_address_of_an_added_tool_and_not_of_the_practice_tickets(self):
        (self.folder / "tickets_team.py").write_text(TEAM_JIRA)
        shows = knobs.KNOBS["tickets.url"].when
        with mock.patch.dict(services.TICKETS, self.merged("tickets", {})):
            self.assertTrue(shows({"tickets": {"kind": "desk"}}))
            self.assertFalse(shows({"tickets": {"kind": services.FILE}}))

    def test_one_that_cant_be_used_is_left_out_and_named(self):
        broken = {
            "tickets_typo.py": "import nothing_like_this",
            "tickets_stops.py": "raise SystemExit('no')",
            "tickets_empty.py": "",
            "tickets_list.py": "TICKETS = ['jira']",
        }
        for name, text in broken.items():
            (self.folder / name).write_text(text)
        (self.folder / "tickets_team.py").write_text(TEAM_JIRA)
        self.assertIn("desk", self.merged("tickets", {}))
        self.assertEqual(set(plugins.BROKEN), set(broken))
        said = [one["text"] for one in check._plugins()]
        self.assertEqual(len(said), len(broken))
        self.assertIn("The plug-in tickets_typo.py can't be used", " ".join(said))

    def test_a_plug_in_rewrites_a_whole_page_and_turning_it_off_brings_the_kits_back(self):
        self.addCleanup(board_tabs.refresh)
        (self.folder / "tab_environments.py").write_text(FULL_PAGE)
        board_tabs.refresh()
        page = board_page.live_page("", 2, "NONCE", "1")
        for part in ("Our Health", '<canvas class="ours">', '<dialog id="ours">', "<style>#environments .ours"):
            self.assertIn(part, page)
        # its script is on its own, and can't end its element early
        self.assertIn("<script nonce=\"NONCE\">(() => {const ours = 'OUR SCRIPT'; '<\\/script>';})();</script>", page)
        name = f"{self.folder.name}.tab_environments"
        [tab] = [one for one in board_tabs.shown(board_tabs.TABS, set()) if one.name == "environments"]
        self.assertEqual(tab.views["ours"](None, 0), "more")
        [kit] = [one for one in board_tabs.shown(board_tabs.TABS, {name}) if one.name == "environments"]
        self.assertEqual(kit.title, "Environment Health")
        self.assertNotIn("OUR SCRIPT", board_page.live_page("", 2, "NONCE", "1", {name}))

    def test_a_page_that_fails_says_why(self):
        self.addCleanup(board_tabs.refresh)
        broken = FULL_PAGE.replace('lambda source, now: "<p>Ours</p>"', "lambda source, now: 1 / 0")
        (self.folder / "tab_other.py").write_text(broken.replace('name="environments"', 'name="other"'))
        board_tabs.refresh()
        [tab] = [one for one in board_tabs.TABS if one.name == "other"]
        self.assertIn("ZeroDivisionError", tab.view(Source("", self.folder, self.folder, self.folder), 0))

    def test_files_in_the_folders_old_name_still_work_and_are_named(self):
        old = self.folder.parent / plugins.OLD
        old.mkdir()
        (old / "tickets_team.py").write_text(TEAM_JIRA)
        self.addCleanup(sys.modules.pop, f"{plugins.OLD}.tickets_team", None)
        self.addCleanup(sys.modules.pop, plugins.OLD, None)
        self.assertIn("desk", self.merged("tickets", {}))
        self.assertIn("tickets_team.py", next(check._plugins())["text"])

    def test_a_plug_in_reaches_models_another_way(self):
        (self.folder / "model_gateway.py").write_text(GATEWAY)
        cfg = config.with_standards({"supervisor": {"state_dir": "s"}, "agent": {"harness": "gateway"}})
        settings = {**config.DEFAULT_AGENT, **cfg["agent"]}
        command = agent.command_for(settings, "first", "K-1", "go", "id", choosing.Choice("local-large", "high"))
        self.assertEqual(command, ["gateway", "run", "go", "--use", "local-large", "--think", "high"])
        # a command the plug-in lacks runs nothing, and never the built-in harness
        self.assertEqual(settings["suggest"], ["no-gateway-command-in-plugins"])
        found = catalog.look(settings, catalog.Catalog(at=0, models=[], failed={}), 1)
        self.assertIn("local-large", [one["model"] for one in found["models"]])
        self.assertEqual(cfg["limits"]["kind"], "gateway")
        self.assertEqual(limits.ask(cfg["limits"])[0]["limits"][0]["left"], 200)
        ran = agent.launch([sys.executable, "-c", "print('hi')"], "K-1", self.folder, 30)
        self.assertEqual(ran.stdout, "hi\n")
        read = agent._read(command, agent.Outcome(1, "rate limit hit"))
        self.assertTrue(read.rate_limited)

    def test_a_ticket_run_is_read_by_the_harness_plug_in(self):
        (self.folder / "model_gateway.py").write_text(GATEWAY)
        program = self.folder / "gateway"
        program.write_text("#!/bin/sh\necho 'Not logged in'\nexit 1\n")
        program.chmod(0o755)
        state = self.folder / "state"
        write_record(state, "K-1", {"key": "K-1", "started": 0, "heartbeat": 0})
        command = [str(program), "{prompt}"]
        runner = agent.Runner("K-1", state, max_agents=1, agent={"first": command, "resume": command})
        outcome = runner._run("first", "go", "id", choosing.Choice("", ""), 30)
        self.assertTrue(outcome.signed_out)

    def test_a_harness_that_no_file_has_runs_nothing(self):
        cfg = config.with_standards({"supervisor": {"state_dir": "s"}, "agent": {"harness": "gone"}})
        for name in model_access.COMMANDS:
            self.assertEqual(cfg["agent"][name], ["no-gone-command-in-plugins"])


class ShippedTest(unittest.TestCase):
    """The plug-ins this kit really holds, which a project adds to."""

    def test_each_can_be_used_and_does_all_that_a_tool_must(self):
        for kind, base in (("tickets", Issues), ("code", CodeHost)):
            wanted = {name for name in vars(base) if not name.startswith("_")}
            for name, tool in plugins.merged(
                kind, services.OWN_TICKETS if base is Issues else services.OWN_CODE
            ).items():
                with self.subTest(name):
                    self.assertEqual({one for one in wanted if not hasattr(tool, one)} - {"projects"}, set())
        for kind in ("tab", "extra", "probe", "model"):
            plugins.modules(kind)
        self.assertEqual(plugins.BROKEN, {})


if __name__ == "__main__":
    unittest.main()
