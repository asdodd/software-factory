"""The kit's own files: skills load, links resolve, and the docs name commands that exist."""

import importlib.util
import re
import subprocess
import tomllib
import unittest
from http.server import BaseHTTPRequestHandler
from pathlib import Path
from unittest import mock

from factory.local_server import LocalServer

ROOT = Path(__file__).parent.parent
SKILLS = ROOT / ".claude" / "skills"
LINK = re.compile(r"(?<!!)\[[^\]]*\]\(([^)\s]+)\)")
FENCE = re.compile(r"^(```+|~~~+).*?^\1", re.S | re.M)
MODULE = re.compile(r"-m (factory\.\w+)")
COMMAND = re.compile(r"\bglab\b|\bgh (?:pr|run|issue|api)\b|\bJQL\b")
TOOL = re.compile(r"jira|gitlab|github|bitbucket", re.I)


def tracked(pattern: str) -> list[Path]:
    out = subprocess.run(
        ["git", "-C", str(ROOT), "ls-files", "-co", "--exclude-standard", pattern],
        check=True,
        capture_output=True,
        text=True,
    ).stdout
    return [ROOT / line for line in out.splitlines() if (ROOT / line).exists()]


class KitTest(unittest.TestCase):
    def test_every_skill_has_a_name_that_matches_its_folder_and_a_description(self):
        for folder in sorted(p for p in SKILLS.iterdir() if p.is_dir()):
            with self.subTest(skill=folder.name):
                text = (folder / "SKILL.md").read_text()
                front = text.split("---\n", 2)[1]
                self.assertRegex(front, rf"(?m)^name: {re.escape(folder.name)}$")
                self.assertRegex(front, r"(?m)^description: \S")

    def test_learning_a_project_starts_only_by_name_and_reaches_every_guide(self):
        folder = SKILLS / "learn-project"
        text = (folder / "SKILL.md").read_text()
        self.assertIn("\ndisable-model-invocation: true\n", text.split("---\n", 2)[1])
        self.assertIn("allow_implicit_invocation: false", (folder / "agents/openai.yaml").read_text())
        guides = {f"guides/{path.name}" for path in (folder / "guides").iterdir()}
        self.assertEqual(guides, {link for link in LINK.findall(text) if link.startswith("guides/")})

    def test_every_server_starts_without_looking_up_its_name(self):
        """Some Macs take 35 seconds to answer that, for each server a test starts."""
        for path in tracked("*.py"):
            if path.name != "local_server.py":
                with self.subTest(file=path.name):
                    self.assertNotRegex(path.read_text(), r"(?m)^from http\.server import .*HTTPServer\b")
        with mock.patch("socket.getfqdn", side_effect=AssertionError("it looked up its name")):
            server = LocalServer(("127.0.0.1", 0), BaseHTTPRequestHandler)
        self.addCleanup(server.server_close)
        self.assertEqual(server.server_name, "127.0.0.1")
        self.assertEqual(server.server_port, server.socket.getsockname()[1])

    def test_relative_links_resolve(self):
        for path in tracked("*.md"):
            for target in LINK.findall(FENCE.sub("", path.read_text())):
                if "://" in target or target.startswith(("#", "mailto:", "<")):
                    continue
                with self.subTest(file=str(path.relative_to(ROOT)), link=target):
                    self.assertTrue((path.parent / target.split("#")[0]).exists())

    def test_every_factory_command_in_the_docs_exists(self):
        for path in [*tracked("*.md"), *tracked("*.service"), *tracked("*.timer")]:
            for module in set(MODULE.findall(path.read_text())):
                with self.subTest(file=str(path.relative_to(ROOT)), module=module):
                    self.assertIsNotNone(importlib.util.find_spec(module))

    def test_every_skill_is_listed_in_the_readme(self):
        readme = (ROOT / "README.md").read_text()
        missing = [p.name for p in SKILLS.iterdir() if p.is_dir() and f"`{p.name}`" not in readme]
        self.assertEqual(missing, [])

    def test_the_core_names_no_ticket_or_code_tool(self):
        named = {}
        for name in (
            "attention",
            "board",
            "board_input",
            "board_page",
            "board_views",
            "check",
            "claims",
            "conversations",
            "lifecycle",
            "remote",
            "reports",
            "shared",
            "store",
            "supervisor",
            "tool",
            "watcher",
        ):
            found = TOOL.findall((ROOT / "factory" / f"{name}.py").read_text())
            named.update({name: found} if found else {})
        self.assertEqual(named, {})

    def test_skills_leave_the_tools_own_commands_to_the_reference(self):
        named = {
            path.parent.name: found
            for path in tracked(".claude/skills/*.md")
            if (found := COMMAND.findall(path.read_text()))
        }
        self.assertEqual(named, {})

    def test_no_modules_import_each_other_in_a_circle(self):
        uses = {}
        for path in (ROOT / "factory").glob("*.py"):
            text = path.read_text()
            uses[path.stem] = {
                *re.findall(r"^\s*from factory\.(\w+) import", text, re.M),
                *(name for line in re.findall(r"^from factory import (.+)$", text, re.M) for name in line.split(", ")),
            }
        while free := {name for name, needs in uses.items() if not needs & uses.keys()}:
            uses = {name: needs for name, needs in uses.items() if name not in free}
        self.assertEqual(uses, {})

    def test_example_configs_parse(self):
        for path in tracked("factory/*.toml"):
            with self.subTest(file=path.name):
                tomllib.loads(path.read_text())


if __name__ == "__main__":
    unittest.main()
