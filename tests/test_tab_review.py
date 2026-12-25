import json
import subprocess
import tempfile
import unittest
from pathlib import Path

from factory import tab_review
from factory.board_tab import Source
from factory.store import events_path, write_record, write_watch

NOW = 2_000_000


class ReviewTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.events = []

    def ticket(self, key, files=None, **record):
        write_record(
            self.root,
            key,
            {"key": key, "repos": ["portal"], "waiting": "MR review", "ci": "passed", "mrs": "open"} | record,
        )
        mrs = {"portal MR 1": {"state": "open", "url": "https://host/1"}}
        write_watch(self.root, key, {"title": f"Fix <{key}>", "url": f"https://host/{key}", "mrs": mrs})
        self.events.append({"at": NOW - 7200, "kind": "flag", "key": key, "reason": "x", "topic": "ready"})
        if files is None:
            return
        clone = self.root / "worktrees" / key / "portal"
        clone.mkdir(parents=True)
        self.git(clone, "init", "-q", "-b", "main")
        (clone / "old.py").write_text("old\n")
        self.commit(clone)
        self.git(clone, "update-ref", "refs/remotes/origin/main", "HEAD")
        for name, text in files.items():
            path = clone / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.unlink() if text is None else path.write_text(text)
        self.commit(clone)

    def git(self, clone, *args):
        who = ["-c", "user.name=a", "-c", "user.email=a@example.com", "-c", "commit.gpgsign=false"]
        subprocess.run(["git", "-C", str(clone), *who, *args], check=True)

    def commit(self, clone):
        self.git(clone, "add", "-A")
        self.git(clone, "commit", "-q", "-m", "x")

    def page(self):
        path = events_path(self.root)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("".join(json.dumps(e) + "\n" for e in self.events))
        return tab_review.view(Source("", self.root, self.root, self.root / "tickets"), NOW)

    def test_only_what_is_ready_is_listed_the_smallest_first(self):
        self.ticket("A-1", {"big.py": "x\n" * 700, "tests/test_big.py": "x\n"})
        self.ticket("A-2", {"small.py": "x\n", "tests/test_small.py": "x\n"})
        self.ticket("A-3")
        self.ticket("A-4", ci="running")
        page = self.page()
        self.assertLess(page.index("A-2"), page.index("A-1"))
        self.assertLess(page.index("A-1"), page.index("A-3"))
        self.assertNotIn("A-4", page)
        self.assertIn("2 files, +701 \u22120", page)
        self.assertIn("Fix &lt;A-2&gt;", page)
        self.assertIn("Ready 2h", page)
        self.assertNotIn("No test changed", page)

    def test_it_says_what_to_look_at(self):
        self.ticket("A-1", {"new.py": "x\n", "old.py": None, ".github/workflows/ci.yml": "on: push\n"})
        page = self.page()
        self.assertIn("No test changed", page)
        self.assertIn("Changes how the repo is checked: .github/workflows/ci.yml", page)
        self.assertIn("Deletes old.py", page)

    def test_a_change_to_docs_alone_needs_no_test(self):
        self.ticket("A-1", {"README.md": "x\n"})
        self.assertNotIn("No test changed", self.page())


if __name__ == "__main__":
    unittest.main()
