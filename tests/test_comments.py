import subprocess
import tempfile
import unittest
from pathlib import Path

from factory import comments, gates


def git(repo: Path, *args: str) -> None:
    subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True)


class RepoCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.repo = Path(self.tmp.name)
        git(self.repo, "init", "-q", "-b", "main")
        git(self.repo, "config", "user.email", "t@example.com")
        git(self.repo, "config", "user.name", "t")
        (self.repo / "app.py").write_text("x = 1\n")
        git(self.repo, "add", ".")
        git(self.repo, "commit", "-qm", "base")
        git(self.repo, "checkout", "-qb", "work")

    def tearDown(self):
        self.tmp.cleanup()

    def commit(self, name: str, text: str) -> None:
        (self.repo / name).write_text(text)
        git(self.repo, "add", ".")
        git(self.repo, "commit", "-qm", "change")

    def run_check(self) -> int:
        return comments.main(["--repo", str(self.repo), "--base", "main"])


class MainTest(RepoCase):
    def test_restating_comment_fails_with_its_line(self):
        self.commit("app.py", "x = 1\n# set y to two\ny = 2\n")
        findings = comments.check(
            subprocess.run(
                ["git", "-C", str(self.repo), "diff", "-U0", "main...HEAD"], capture_output=True, text=True, check=True
            ).stdout
        )
        self.assertEqual([(f.path, f.line) for f in findings], [("app.py", 2)])
        self.assertEqual(self.run_check(), 1)

    def test_clean_diff_passes(self):
        self.commit("app.py", "x = 1\ny = 2\n")
        self.assertEqual(self.run_check(), 0)

    def test_markdown_is_not_checked(self):
        self.commit("notes.md", "# Heading\n")
        self.assertEqual(self.run_check(), 0)

    def test_removed_comment_lines_are_ignored(self):
        self.commit("app.py", "# old note\nx = 1\n")
        git(self.repo, "checkout", "-q", "main")
        git(self.repo, "merge", "-q", "work")
        git(self.repo, "checkout", "-qb", "later")
        self.commit("app.py", "x = 1\n")
        self.assertEqual(self.run_check(), 0)

    def test_an_outdated_comment_can_be_corrected_but_not_added_to(self):
        old = "/** One step.\n * `input` is left or right.\n */\nfunction step(input) {}\nlet n = 0; // counter\n"
        self.commit("app.js", old)
        git(self.repo, "checkout", "-q", "main")
        git(self.repo, "merge", "-q", "work")
        for name, new, allowed in (
            ("corrected", old.replace("left or right", "left, right or restart"), True),
            ("its line changed", old.replace("n = 0; // counter", "n = 1; // counter"), True),
            ("one more", old.replace("left or right.", "left, right or restart.\n * Restart starts again."), False),
            ("history", old.replace("is left or right", "no longer has up"), False),
            ("somewhere else", old.replace(" // counter", "").replace("function", "// go\nfunction"), False),
        ):
            with self.subTest(name):
                git(self.repo, "checkout", "-q", "-B", "later", "main")
                self.commit("app.js", new)
                self.assertEqual(self.run_check(), 0 if allowed else 1)

    def test_a_removed_directive_makes_no_room_for_a_comment(self):
        self.commit("app.py", "import os  # isort: skip\n")
        git(self.repo, "checkout", "-q", "-B", "main")
        git(self.repo, "checkout", "-q", "-B", "later")
        self.commit("app.py", "import os  # for the paths\n")
        self.assertEqual(self.run_check(), 1)


class JudgeTest(unittest.TestCase):
    def findings(self, path: str, *lines: str):
        body = "".join(f"+{line}\n" for line in lines)
        diff = f"+++ b/{path}\n@@ -0,0 +1,{len(lines)} @@\n{body}"
        return comments.check(diff)

    def test_allowed_kinds_pass(self):
        self.assertEqual(
            self.findings(
                "a.py",
                "#!/usr/bin/env python3",
                "# SPDX-License-Identifier: MIT",
                "import os  # noqa: F401",
                "# Retries twice because the broker drops the first call, ADR-shared-0004",
                "# PROJ-123: the vendor API rejects empty lists",
            ),
            [],
        )

    def test_long_linked_comment_fails(self):
        text = "# PROJ-123 " + "explains at length " * 8
        self.assertEqual(len(self.findings("a.py", text)), 1)

    def test_deletion_note_fails_even_with_link(self):
        found = self.findings("a.cpp", "// Removed the cache, see PROJ-9")
        self.assertEqual(len(found), 1)
        self.assertIn("deletion", found[0].reason)

    def test_trailing_comment_fails(self):
        self.assertEqual(len(self.findings("a.ts", "let n = 0;  // counter")), 1)

    def test_marker_inside_string_is_not_a_comment(self):
        self.assertEqual(self.findings("a.py", 'url = "http://x/#anchor"', "s = 'a # b'"), [])

    def test_block_comment_fails(self):
        self.assertEqual(len(self.findings("a.c", "/* add one */")), 1)

    def test_cuda_cpp_and_python_variants_are_checked(self):
        for path in ("k.cu", "k.cuh", "a.hxx", "a.ipp", "a.inl", "m.cppm", "s.pyi", "c.pyx"):
            marker = "#" if path.endswith((".pyi", ".pyx")) else "//"
            with self.subTest(path=path):
                self.assertEqual(len(self.findings(path, f"x = 1;  {marker} add one")), 1)
                self.assertEqual(self.findings(path, f"{marker} PROJ-7: the kernel needs 32-wide warps"), [])

    def test_bazel_build_file_is_checked(self):
        self.assertEqual(len(self.findings("lib/BUILD", "# build the library")), 1)

    def test_dereferences_are_code_but_block_comment_lines_are_not(self):
        self.assertEqual(self.findings("a.cpp", "*out = 5;", "  *it++ = v;"), [])
        self.assertEqual([f.line for f in self.findings("a.cpp", "/*", "now loops", "*/", "x = 1;")], [2])
        self.assertEqual(len(self.findings("a.cpp", " * carries on from a line outside the diff")), 1)

    def test_encodings_and_hashes_are_not_ticket_links(self):
        for text in ("decode the bytes as UTF-8", "SHA-256 of the row", "dates are ISO-8601"):
            with self.subTest(text=text):
                self.assertEqual(len(self.findings("a.py", f"# {text}")), 1)

    def test_prose_that_starts_like_a_directive_fails(self):
        for text in ("region of rows to process", "type: the kind of row", "pragma for the reader", "!important"):
            with self.subTest(text=text):
                self.assertEqual(len(self.findings("a.py", f"# {text}")), 1)

    def test_docstrings_are_documentation(self):
        self.assertEqual(self.findings("a.py", '"""Load rows.', "", "# Usage", '"""', "x = 1"), [])
        self.assertEqual([f.line for f in self.findings("a.py", '"""Load."""', "# add one")], [2])

    def test_toml_strings_are_not_comments_but_toml_comments_are(self):
        lines = ['a = """', "#pragma once", '"""', "# add one"]
        self.assertEqual([f.line for f in self.findings("a.toml", *lines)], [4])

    def test_digit_separators_do_not_hide_a_comment(self):
        self.assertEqual(len(self.findings("a.cpp", "int n = 1'000;  // set n")), 1)

    def test_sql_lua_html_and_css_are_checked(self):
        for path, line in (
            ("q.sql", "-- add one"),
            ("a.lua", "-- add one"),
            ("a.html", "<!-- add one -->"),
            ("a.css", "/* add one */"),
        ):
            with self.subTest(path=path):
                self.assertEqual(len(self.findings(path, line)), 1)

    def test_an_added_line_that_looks_like_a_header_is_not_one(self):
        self.assertEqual([(f.path, f.line) for f in self.findings("a.c", "++ y;", "// add one")], [("a.c", 2)])

    def test_c_directive_passes(self):
        self.assertEqual(self.findings("a.cc", "int x;  // NOLINT(runtime/int)"), [])


class GitHubNumberTest(RepoCase):
    def failing(self, *notes: str) -> list[str]:
        """The notes that fail, of these, each as the only comment of a new file."""
        failed = []
        for n, note in enumerate(notes):
            git(self.repo, "checkout", "-qB", "work", "main")
            self.commit(f"note{n}.py", f"x = 1  # {note}\n")
            if self.run_check():
                failed.append(note)
        return failed

    def test_a_hash_number_names_a_ticket(self):
        self.assertEqual(self.failing("see #142", "why (#7).", "#142: the host caps it"), [])

    def test_the_repos_own_key_names_a_ticket(self):
        git(self.repo, "remote", "add", "origin", "git@github.com:someone/some-kit.git")
        self.assertEqual(self.failing("see some-kit-142"), [])

    def test_a_comment_that_names_nothing_fails(self):
        git(self.repo, "remote", "add", "origin", "https://github.com/someone/some-kit.git")
        notes = (
            "the host caps it",
            "a #",
            "colour #142aaa",
            "colour #000000",
            "colour #333333",
            "see page.html#12",
            "entity &#160; here",
            "read utf-8",
            "see other-kit-142",
            "see not-some-kit-142",
            "see some-kit-142b",
        )
        self.assertEqual(self.failing(*notes), list(notes))

    def test_the_gates_know_the_repos_own_key(self):
        git(self.repo, "remote", "add", "origin", "git@github.com:someone/some-kit.git")
        self.commit("app.py", "x = 1\ny = 2  # see some-kit-142\nz = 3\nw = 4\n")
        self.assertEqual([f for f in gates.check(str(self.repo), "main") if f.gate == "comments"], [])


if __name__ == "__main__":
    unittest.main()
