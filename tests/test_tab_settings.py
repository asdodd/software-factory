import re
import tempfile
import unittest
from pathlib import Path

from factory import tab_settings
from factory.board_tab import Source
from factory.config import DEFAULTS


class SettingsTest(unittest.TestCase):
    def page(self, text):
        with tempfile.TemporaryDirectory() as folder:
            config = Path(folder) / "factory.toml"
            config.write_text(text)
            return tab_settings.view(Source(str(config), config, config, config), 0)

    def row(self, page, key):
        [found] = [row for row in re.findall(r"<tr data-row>.*?</tr>", page) if f"] {key}</code>" in row]
        return re.sub(r"<[^>]+>", " ", found.replace("<br>", ", "))

    def test_a_set_value_and_a_default_are_told_apart(self):
        page = self.page('[supervisor]\nmax_tickets = 7\n[agent.models]\nwork = "claude-sonnet-5-6"\n')
        self.assertIn(" 7 ", self.row(page, "max_tickets"))
        self.assertNotIn("not set", self.row(page, "max_tickets"))
        self.assertIn(f" {DEFAULTS['max_agents']} ", self.row(page, "max_agents"))
        self.assertIn("(not set)", self.row(page, "max_agents"))
        self.assertIn("claude-sonnet-5-6", self.row(page, "work"))
        self.assertIn("None", self.row(page, "review"))

    def test_values_are_said_in_words(self):
        page = self.page(
            '[supervisor]\nclaim = "auto"\n[agent]\nquiet_minutes = 3\n[code]\nbranch_only = ["acme", "<b>"]\n'
        )
        self.assertIn("By itself", self.row(page, "claim"))
        self.assertIn("3 min", self.row(page, "quiet_minutes"))
        self.assertIn("&lt;b&gt;, acme", self.row(page, "branch_only"))

    def test_commands_and_the_names_of_secrets_stay_out(self):
        page = self.page(
            '[code]\ntoken_env = "MY_KEY"\n[agent]\nfirst = ["run-this"]\n[launcher]\nstart = ["start-this"]\n'
        )
        for hidden in ("MY_KEY", "token", "run-this", "start-this"):
            self.assertNotIn(hidden, page)


if __name__ == "__main__":
    unittest.main()
