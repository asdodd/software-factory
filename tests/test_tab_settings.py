import json
import re
import tempfile
import unittest
from html import unescape
from pathlib import Path

from factory import knobs, tab_settings
from factory.board_tab import Source
from factory.config import DEFAULTS


class SettingsTest(unittest.TestCase):
    def page(self, text):
        with tempfile.TemporaryDirectory() as folder:
            config = Path(folder) / "factory.toml"
            config.write_text(text)
            return tab_settings.view(Source(str(config), config, config, config), 0)

    def row(self, page, key, section=""):
        rows = re.findall(r"<tr data-row .*?</tr>", page)
        [found] = [row for row in rows if f"{f'[{section}' if section else ''}] {key}</code>" in row]
        return found

    def test_each_setting_shows_its_value_and_the_recommended_one(self):
        page = self.page('[supervisor]\nmax_tickets = 7\n[agent.models]\nwork = "claude-sonnet-5-6"\n')
        self.assertIn('value="7"', self.row(page, "max_tickets"))
        self.assertIn(f"Recommended: {DEFAULTS['max_tickets']}.", self.row(page, "max_tickets"))
        self.assertIn(f'value="{DEFAULTS["max_agents"]}"', self.row(page, "max_agents"))
        self.assertNotIn("Recommended", self.row(page, "work", "agent.models"))
        for gone in ("Back to", "Usually"):
            self.assertNotIn(gone, page)
        self.assertIn('value="claude-sonnet-5-6"', self.row(page, "work", "agent.models"))
        self.assertIn('value=""', self.row(page, "review", "agent.models"))

    def test_what_only_the_file_changes_names_that_file(self):
        with tempfile.TemporaryDirectory() as folder:
            config = Path(folder) / "factory.toml"
            config.write_text("")
            page = unescape(tab_settings.view(Source(str(config), config, config, config), 0))
        self.assertIn("<h3>Set in factory.toml</h3>", page)
        self.assertIn(f"You can only change them in <code>{config}</code>.", page)

    def test_each_group_is_a_drop_down_that_counts_what_differs(self):
        page = self.page("[supervisor]\nmax_tickets = 7\nmax_agents = 9\nlook_seconds = 10.0\n")
        heads = re.findall(r'<section data-group="(.*?)">.*?aria-expanded="(\w+)".*?class="differs">(.*?)</span>', page)
        self.assertEqual(
            [title for title, _, _ in heads], [title for title, _ in knobs.GROUPS if title != "Environments"]
        )
        self.assertEqual([opened for _, opened, _ in heads], ["true"] + ["false"] * (len(heads) - 1))
        said = {title: differs for title, _, differs in heads}
        self.assertEqual(said.pop("Limits"), "2 not as recommended")
        self.assertEqual(set(said.values()), {""})

    def test_what_another_setting_leaves_nothing_to_do_is_hidden(self):
        page = self.page("[supervisor]\nmax_agents = 1\n[agent]\nquiet_minutes = 0\n")
        hidden = set(re.findall(r'<tr hidden data-name="(.*?)"', page))
        self.assertLessEqual(
            {
                "supervisor.max_per_model",
                "agent.max_hold_minutes",
                "agent.choose.below_percent",
                "agent.choose.lowest_model",
            },
            hidden,
        )
        self.assertNotIn("agent.choose.ranking", hidden)
        cfg = {"supervisor": {"max_agents": 1}, "agent": {"quiet_minutes": 0}}
        environments = {"environments.every_minutes", "environments.keep_days"}
        self.assertEqual(set(knobs.idle(cfg, {})) - environments, hidden)
        turned = {"agent.choose.by_difficulty": True, "supervisor.max_agents": "2", "agent.quiet_minutes": "5"}
        left = set(knobs.idle(cfg, turned))
        self.assertEqual(
            hidden - left,
            {"supervisor.max_per_model", "agent.max_hold_minutes"}
            | {"agent.choose.lowest_model", "agent.choose.lowest_effort"},
        )
        self.assertIn("agent.choose.below_percent", left)

    def test_choices_and_lists(self):
        page = self.page('[supervisor]\nclaim = "auto"\n[code]\nbranch_only = ["acme", "<b>"]\n')
        self.assertIn('<option value="auto" selected>By itself', self.row(page, "claim"))
        self.assertIn('<option value="true" selected>On', self.row(page, "finish_merged"))
        self.assertIn(">acme, &lt;b&gt;</textarea>", self.row(page, "branch_only"))

    def test_commands_are_shown_without_a_field_and_the_names_of_secrets_stay_out(self):
        page = self.page(
            '[code]\ntoken_env = "MY_KEY"\n[agent]\nfirst = ["run-this"]\n[launcher]\nstart = ["start-this"]\n'
        )
        self.assertNotIn("MY_KEY", page)
        fields = "".join(re.findall(r"<form .*?</form>", page))
        for command in ("run-this", "start-this"):
            self.assertIn(command, page)
            self.assertNotIn(command, fields)

    def help_of(self, page, key, section):
        row = self.row(page, key, section)
        by, saved, said = re.search(r'<td data-by="(\w+)" data-saved="([\w-]*)" data-help="(.*?)">', row).groups()
        return row, by, saved, json.loads(unescape(said))

    def test_help_follows_the_tool_that_holds_the_setting(self):
        page = self.page('[code]\nkind = "github"\n[tickets]\nkind = "jira"\n')
        row, by, saved, said = self.help_of(page, "user", "scope")
        self.assertEqual((by, saved), ("tickets", "jira"))
        self.assertIn('<span class="means">Your Jira username', row)
        self.assertNotIn("top right of GitHub", unescape(row.split("</form>")[1].split('">', 1)[1]))
        self.assertIn("top right of GitHub", said["github"][1])
        self.assertIn("GitHub username", said["github"][0])
        self.assertEqual(self.help_of(page, "repos", "scope")[1:3], ("code", "github"))
        self.assertEqual(self.help_of(page, "people", "scope")[1:3], ("code", "github"))

    def test_the_ticket_projects_name_jira_only_for_jira(self):
        page = self.page('[code]\nkind = "gitlab"\n[scope]\nprojects = ["portal"]\n')
        said = self.help_of(page, "projects", "scope")[3]
        for tool, (meaning, find) in said.items():
            self.assertEqual("Jira" in meaning + find, tool == "jira", tool)
        self.assertEqual(knobs.KNOBS["scope.projects"].title, "Ticket Projects")

    def test_what_is_missing_is_listed_with_a_link_to_its_setting(self):
        page = self.page('[code]\nkind = "gitlab"\n[code.projects]\nportal = "web/portal"\n')
        self.assertEqual(re.findall(r'data-setting="(.*?)"', page), ["code.url", "scope.user"])
        self.assertNotIn('data-setting="', self.page('[tickets]\nkind = "file"\n'))


if __name__ == "__main__":
    unittest.main()
