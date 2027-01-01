import subprocess
import tempfile
import unittest
from pathlib import Path

from factory import lesson_code, tab_teach, teaching
from factory.board_tab import Source


def git(folder, *args):
    subprocess.run(
        ["git", "-C", folder, "-c", "user.name=a", "-c", "user.email=a@example.com", *args],
        check=True,
        capture_output=True,
    )


class LessonCodeTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.state = self.root / "state"
        self.upstream = self.root / "upstream"
        self.upstream.mkdir()
        git(self.upstream, "init", "-q", "-b", "main")
        self.push("src/auth.py", "one\n")
        self.push("notes.txt", "one\n")
        (self.root / "repos").mkdir()
        self.clone = self.root / "repos" / "portal"
        git(self.root, "clone", "-q", str(self.upstream), str(self.clone))

    def push(self, path, text):
        (self.upstream / path).parent.mkdir(exist_ok=True)
        (self.upstream / path).write_text(text)
        git(self.upstream, "add", "-A")
        git(self.upstream, "commit", "-qm", path)

    def answer(self, body="Read `portal/src/auth.py:3-9` and `sign_in()`."):
        job = teaching.next_up(self.state)
        seen = lesson_code.look({"portal": self.clone})
        said = f"---\ntitle: Sign-in\nrepos: portal\ntopic: Security\n---\n\n{body}"
        read_at = {name: one.read for name, one in seen.items()}
        teaching.finish(self.state, job, said, ["portal"], 200, read_at, lesson_code.named(said, seen))
        return teaching.read(self.state, job.note["id"])

    def lesson(self):
        teaching.command(self.state, {"do": "ask", "question": "Sign-in?"}, 100)
        return self.answer()

    def now(self):
        lesson_code.check(self.state, self.root)
        return teaching.every(self.state)[0]

    def test_a_lesson_is_out_of_date_once_a_file_it_names_changes(self):
        self.lesson()
        self.push("notes.txt", "two\n")
        self.assertNotIn("stale", self.now())
        self.push("src/auth.py", "two\n")
        self.assertEqual(self.now()["stale"], {"portal": ["src/auth.py"]})

    def test_refresh_writes_even_a_saved_page_again_and_clears_the_flag(self):
        id = self.lesson()["id"]
        teaching.command(self.state, {"do": "save", "id": id}, 300)
        self.push("src/auth.py", "two\n")
        self.now()
        shown = tab_teach.note(Source("", self.state, self.root / "control", self.root / "tickets", id), 0)
        self.assertIn("data-refresh", shown)
        teaching.command(self.state, {"do": "refresh", "id": id}, 400)
        git(self.clone, "pull", "-q")
        note = self.answer("Now it reads `src/auth.py`.")
        self.assertEqual(teaching.page_of(self.state, id).body, "Now it reads `src/auth.py`.")
        self.assertNotIn("stale", note)
        self.assertNotIn("stale", self.now())

    def test_a_run_that_writes_no_page_leaves_it_and_says_so(self):
        id = self.lesson()["id"]
        teaching.command(self.state, {"do": "refresh", "id": id}, 400)
        teaching.finish(self.state, teaching.next_up(self.state), "I could not.", ["portal"])
        self.assertTrue(teaching.read(self.state, id)["refresh_failed"])
        self.assertIn("sign_in()", teaching.page_of(self.state, id).body)

    def test_named_files_link_to_the_commit_that_was_read_outside_code_blocks(self):
        note = self.lesson()
        note["read"]["portal"]["web"] = "https://github.com/org/portal/blob/"
        sha = note["read"]["portal"]["sha"]
        note["files"] = lesson_code.named(
            "`auth.py` `src/auth.py:3`", {"portal": lesson_code.look({"portal": self.clone})["portal"]}
        )
        self.assertEqual(
            lesson_code.linked("`src/auth.py:3`, `sign_in()`\n```\n`auth.py`\n```\n", note),
            f"[`src/auth.py:3`](https://github.com/org/portal/blob/{sha}/src/auth.py#L3), `sign_in()`\n"
            "```\n`auth.py`\n```\n",
        )

    def test_web_addresses_of_both_hosts(self):
        self.assertEqual(
            lesson_code._web("git@gitlab.example.com:a/b/c.git"), "https://gitlab.example.com/a/b/c/-/blob/"
        )
        self.assertEqual(lesson_code._web("https://github.com/a/b"), "https://github.com/a/b/blob/")
        self.assertEqual(lesson_code._web("/tmp/somewhere"), "")

    def test_lessons_are_checked_at_most_daily(self):
        self.lesson()
        lesson_code.watch(self.state, self.root, False, 100_000)
        self.push("src/auth.py", "two\n")
        lesson_code.watch(self.state, self.root, False, 180_000)
        self.assertNotIn("stale", teaching.every(self.state)[0])
        lesson_code.watch(self.state, self.root, False, 190_000)
        self.assertIn("stale", teaching.every(self.state)[0])
