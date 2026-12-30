import json
import os
import re
import sys
import tempfile
import tomllib
import unittest
from pathlib import Path
from unittest import mock

from factory import board_input, catalog, environment_edit, knobs, onboard, repo_import, setup, setup_chat, tab_settings
from factory.board_tab import Source
from factory.hook import FACTORY_RUN
from factory.setup import Refused

COMMANDS = (
    "agent.first",
    "agent.resume",
    "agent.suggest",
    "agent.review_only",
    "launcher.start",
    "launcher.stop",
    "supervisor.state_dir",
    "supervisor.control_dir",
    "code.token_env",
    "locked.settings",
    "hooks",
)


class SetupChatTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.state, self.config = self.folder / "state", self.folder / "factory.toml"
        self.write()
        patched = mock.patch.dict(os.environ)
        patched.start()
        self.addCleanup(patched.stop)
        os.environ.pop(FACTORY_RUN, None)

    def write(self, more=""):
        self.config.write_text(
            f'[supervisor]\nstate_dir = "{self.state}"\ncontrol_dir = "{self.folder}"\n'
            '[tickets]\nkind = "file"\npath = "tracker.json"\n[launcher]\nstart = ["true"]\nstop = ["true"]\n'
            f'[agent]\nsuggest = ["true"]\n{more}'
        )

    def save(self):
        seen = re.search(r'data-seen="(\w+)"', setup_chat.view(str(self.config), self.state, 0))
        return self.command(act="save", seen=seen[1])

    def command(self, **request):
        return setup_chat.command(str(self.config), json.dumps(request))

    def reply(self, say, *proposals):
        chat = setup_chat.read(self.state)
        listed = [{"name": name, "value": value, "source": "you"} for name, value in proposals]
        setup_chat.answer(self.config, json.dumps({"say": say, "proposals": listed}), chat["asked"])
        return setup_chat.read(self.state)

    def test_it_proposes_without_changing_and_the_button_saves(self):
        self.command(act="open")
        before = self.config.read_text()
        chat = self.reply("Four agents?", ("supervisor.max_agents", 4))
        self.assertEqual(self.config.read_text(), before)
        self.assertEqual(chat["asked"], 0)
        page = setup_chat.view(str(self.config), self.state, 0)
        self.assertRegex(page, r"<dt>Now</dt><dd>1</dd>.*<dt>New</dt><dd>4</dd>")
        self.assertIn("From: you", page)
        self.save()
        self.assertEqual(tomllib.loads(self.config.read_text())["supervisor"]["max_agents"], 4)
        self.assertEqual(setup_chat.read(self.state)["proposals"], {})

    def test_commands_permissions_and_the_launcher_are_refused_whatever_the_agent_says(self):
        self.command(act="open")
        before = self.config.read_text()
        chat = self.reply("Done.", *((name, ["sh", "-c", "true"]) for name in COMMANDS))
        self.assertEqual(chat["proposals"], {})
        refused = [one["text"] for one in chat["messages"] if one["who"] == "factory"]
        self.assertEqual(len(refused), len(COMMANDS))
        with self.assertRaises(SystemExit):
            self.save()
        self.assertEqual(self.config.read_text(), before)

    def test_a_value_that_reads_as_an_option_or_fails_the_page_s_check_is_refused(self):
        self.command(act="open")
        chat = self.reply(
            "Done.",
            ("agent.models.work", "--dangerously-skip-permissions"),
            ("agent.choose.ranking", ["ok", "-x"]),
            ("supervisor.max_agents", 0),
        )
        self.assertEqual(chat["proposals"], {})

    def test_a_locked_setting_is_refused_everywhere(self):
        self.write('[scope]\nrepos = ["web"]\n[locked]\nsettings = ["supervisor.max_agents", "scope.repos"]\n')
        self.command(act="open")
        before = self.config.read_text()
        chat = self.reply("Done.", ("supervisor.max_agents", 4), ("scope.repos", "team/api"))
        self.assertEqual(chat["proposals"], {})
        with self.assertRaisesRegex(SystemExit, "locked"):
            knobs.command(str(self.config), '{"supervisor.max_agents": 4}')
        with self.assertRaisesRegex(Refused, "locked"):
            repo_import.add(str(self.config), [{"name": "api", "path": "team/api", "use": "use"}])
        self.assertEqual(self.config.read_text(), before)
        page = tab_settings.view(Source(str(self.config), self.state, self.folder, self.folder), 0)
        self.assertIn('name="supervisor.max_agents" disabled', page)
        self.assertNotIn('name="supervisor.max_tickets" disabled', page)

    def test_a_model_that_left_stays_in_a_locked_ranking(self):
        self.write('[agent.choose]\nranking = ["gone"]\n[locked]\nsettings = ["agent.choose.ranking"]\n')
        before = self.config.read_text()
        catalog._unrank(str(self.config), {"gone"})
        self.assertEqual(self.config.read_text(), before)

    def test_a_setup_ticket_cannot_add_to_locked_branches(self):
        self.write('[locked]\nsettings = ["code.targets"]\n')
        before = self.config.read_text()
        with mock.patch.object(onboard.services, "make_tracker") as tracker:
            tracker.return_value.branches_of.return_value = ["main", "release"]
            with self.assertRaisesRegex(SystemExit, "locked"):
                onboard.keep_branches(str(self.config), "web", ["release"])
        self.assertEqual(self.config.read_text(), before)

    def test_branches_of_the_wrong_shape_are_refused_and_do_not_end_the_run(self):
        self.command(act="open")
        chat = self.reply("Done.", ("code.targets", ["main"]), ("code.targets", {"web": "main"}))
        self.assertEqual((chat["proposals"], chat["asked"]), ({}, 0))

    def test_a_token_is_neither_kept_nor_repeated(self):
        token = "ghp_" + "a1B2" * 8
        self.command(act="open")
        self.command(act="say", text=f"here: {token}")
        with mock.patch.object(setup, "env_file", return_value={"GITHUB_TOKEN": "plain-secret"}):
            self.command(act="say", text="it is plain-secret")
            self.command(act="say", text="team/portal")
            chat = self.reply(f"You said plain-secret and {token}.")
        kept = json.dumps(chat)
        self.assertNotIn(token, kept)
        self.assertNotIn("plain-secret", kept)
        self.assertIn("team/portal", kept)

    def test_it_works_with_no_repo_and_the_prompt_says_what_is_missing(self):
        self.command(act="open")
        chat = setup_chat.read(self.state)
        said = setup_chat.prompt(tomllib.loads(self.config.read_text()), chat)
        self.assertIn("agent.models.work", said)
        self.assertIn("Never ask for, read or repeat a token", said)

    def test_the_run_has_no_tools(self):
        command = setup_chat.without_tools(setup_chat.DEFAULT_AGENT["suggest"])
        self.assertNotIn("--allowedTools", command)
        self.assertIn("Read", command[command.index("--disallowedTools") + 1].split(","))

    def test_a_missing_program_is_said_and_starts_nothing(self):
        self.write()
        self.config.write_text(self.config.read_text().replace('suggest = ["true"]', 'suggest = ["no-such-agent"]'))
        with self.assertRaisesRegex(SystemExit, "isn't installed"):
            self.command(act="open")
        page = tab_settings.view(Source(str(self.config), self.state, self.folder, self.folder), 0)
        self.assertIn("isn&#x27;t installed", page)

    def test_a_ticket_s_agent_can_t_use_it(self):
        os.environ[FACTORY_RUN] = "SIM-1"
        with self.assertRaisesRegex(SystemExit, "only a person"):
            self.save()

    def test_the_run_answers_each_message_that_waits(self):
        said = json.dumps({"say": "Which repo?", "proposals": []})
        program = json.dumps([sys.executable, "-c", f"print({said!r})"])
        self.config.write_text(self.config.read_text().replace('suggest = ["true"]', f"suggest = {program}"))
        self.command(act="open")
        setup_chat.run(str(self.config), setup_chat.KEY)
        chat = setup_chat.read(self.state)
        self.assertEqual(chat["messages"], [{"who": "agent", "text": "Which repo?"}])
        self.assertEqual(chat["asked"], 0)

    def test_save_writes_only_what_the_page_showed(self):
        self.command(act="open")
        self.reply("Four?", ("supervisor.max_agents", 4))
        before = self.config.read_text()
        with self.assertRaisesRegex(SystemExit, "changed"):
            self.command(act="save", seen="an older one")
        self.assertEqual(self.config.read_text(), before)

    def test_an_answer_to_a_conversation_started_over_is_dropped(self):
        self.command(act="open")
        old = setup_chat.read(self.state)
        self.command(act="again")
        fresh = setup_chat.read(self.state)
        said = json.dumps({"say": "Late", "proposals": [{"name": "supervisor.max_agents", "value": 4}]})
        with mock.patch.object(setup_chat, "read", side_effect=[old, fresh]):
            setup_chat.answer(self.config, said, old["asked"])
        self.assertEqual(setup_chat.read(self.state), fresh)

    def test_a_broken_list_of_locks_is_said_and_not_a_crash(self):
        for broken in ("locked = 1\n", '[locked]\nsettings = "all"\n'):
            self.write()
            self.config.write_text(broken + self.config.read_text())
            self.command(act="again")
            setup_chat.run(str(self.config), setup_chat.KEY)
            self.assertIn("should be a list", setup_chat.read(self.state)["messages"][-1]["text"])
            page = tab_settings.view(Source(str(self.config), self.state, self.folder, self.folder), 0)
            self.assertIn("should be a list", page)

    def test_the_board_can_open_it(self):
        line = board_input.parse('setup-chat {"act": "open"}')
        for _ in range(2):
            self.assertEqual(board_input.execute(str(self.config), line), (True, "Opened."))

    def test_the_board_sends_it_to_the_supervisor_as_typed(self):
        line = 'setup-chat {"act": "say", "text": "a  b"}'
        self.assertEqual(board_input.parse(line), ["setup-chat", '{"act": "say", "text": "a  b"}'])

    def ask(self, topic, text="Set it up"):
        with mock.patch.object(setup_chat, "_start"):
            self.command(act="open", topic=topic)
            self.command(act="say", topic=topic, text=text)

    def agent_says(self, topic, **given):
        chat = setup_chat.read(self.state, topic)
        setup_chat.answer(self.config, json.dumps({"say": "Done.", **given}), chat["asked"], topic)
        return setup_chat.read(self.state, topic)

    def save_topic(self, topic):
        page = setup_chat.view(str(self.config), self.state, 0, topic)
        return self.command(act="save", topic=topic, seen=re.search(r'data-seen="(\w+)"', page)[1])

    def repos(self, locked=""):
        groups = {"acme": [["acme/portal", False], ["acme/web", False]], "other": [["other/tool", False]]}
        tracker = self.folder / "tracker.json"
        tracker.write_text(json.dumps({"tickets": {}, "groups": groups}))
        text = self.config.read_text().replace('"tracker.json"', f'"{tracker}"')
        self.config.write_text(f'{text}[scope]\nrepos = ["portal"]\n[code.projects]\nportal = "acme/portal"\n{locked}')

    def test_an_agent_proposes_repos_after_having_a_group_looked_up(self):
        self.repos()
        self.ask("repos")
        chat = self.agent_says("repos", look="other")
        self.assertTrue(chat["asked"])
        self.assertIn("other/tool", [row["path"] for row in chat["rows"]])
        proposals = [{"name": "acme/web", "value": "branch"}, {"name": "made/up", "value": "use"}]
        chat = self.agent_says("repos", proposals=proposals)
        self.assertEqual(list(chat["proposals"]), ["acme/web"])
        self.assertIn("made/up isn't a repo that was found", chat["messages"][-1]["text"])
        page = setup_chat.view(str(self.config), self.state, 0, "repos")
        self.assertIn("<dd>Not used</dd>", page)
        self.assertIn("<dd>Branch Only</dd>", page)
        self.save_topic("repos")
        saved = tomllib.loads(self.config.read_text())
        self.assertEqual((saved["scope"]["repos"], saved["code"]["branch_only"]), (["portal", "web"], ["web"]))

    def test_an_agent_cannot_change_locked_repos(self):
        self.repos('[locked]\nsettings = ["scope.repos"]\n')
        self.ask("repos")
        chat = self.agent_says("repos", proposals=[{"name": "acme/web", "value": "use"}])
        self.assertEqual(chat["proposals"], {})
        self.assertIn("Repos is locked", chat["messages"][-1]["text"])

    def test_an_agent_proposes_an_environment_and_the_person_saves_it(self):
        self.ask("environments")
        site = {"name": "Site", "kind": "web", "url": "https://x.example"}
        chat = self.agent_says(
            "environments",
            proposals=[
                {"name": "Staging", "value": {"checks": [site]}},
                {"name": "Broken", "value": {"checks": [{"name": "Log", "kind": "command"}]}},
            ],
        )
        self.assertEqual(list(chat["proposals"]), ["Staging"])
        self.assertIn("This kind of check is set in factory.toml only", chat["messages"][-1]["text"])
        self.assertIn("Not set up", setup_chat.view(str(self.config), self.state, 0, "environments"))
        self.assertNotIn("environments", tomllib.loads(self.config.read_text()))
        with mock.patch.object(environment_edit, "_run", return_value=("good", "")):
            self.save_topic("environments")
        [saved] = tomllib.loads(self.config.read_text())["environments"]["list"]
        self.assertEqual((saved["name"], saved["checks"][0]["url"]), ("Staging", "https://x.example"))

    def test_nothing_of_a_proposal_is_saved_when_one_check_is_wrong(self):
        self.ask("environments")
        site = {"name": "Site", "kind": "web", "url": "https://x.example"}
        self.agent_says("environments", proposals=[{"name": "Staging", "value": {"checks": [site]}}])
        before = self.config.read_text()
        refused = self.assertRaisesRegex(SystemExit, "Nothing was saved: no such page")
        with mock.patch.object(environment_edit, "_run", return_value=("bad", "no such page")), refused:
            self.save_topic("environments")
        self.assertEqual(self.config.read_text(), before)

    def test_recurring_tasks_have_no_setup_agent(self):
        with self.assertRaisesRegex(SystemExit, "isn't something the setup can do"):
            self.command(act="open", topic="recurring")
