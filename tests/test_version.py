"""The kit's version, from real git repos."""

import subprocess
import tempfile
import unittest
from pathlib import Path

from factory import services
from factory.version import hosted_at, version


class VersionTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.kit = Path(self.tmp.name)

    def git(self, *args):
        subprocess.run(
            [
                "git",
                "-C",
                str(self.kit),
                "-c",
                "user.name=a",
                "-c",
                "user.email=a@example.com",
                "-c",
                "commit.gpgsign=false",
                *args,
            ],
            check=True,
            capture_output=True,
        )

    def test_it_is_the_commits_date_and_id_and_says_when_files_were_edited(self):
        self.git("init")
        (self.kit / "file").write_text("one")
        self.git("add", "file")
        self.git("commit", "-m", "one")
        self.assertRegex(version(self.kit), r"^\d{4}\.\d\d\.\d\d \([0-9a-f]{7,}\)$")
        (self.kit / "file").write_text("two")
        self.assertRegex(version(self.kit), r" \([0-9a-f]{7,}, edited\)$")

    def test_the_kits_own_repo_needs_no_entry_in_the_settings(self):
        self.git("init")
        github = {"code": {"kind": "github", "projects": {"portal": "org/portal"}}}
        self.assertEqual(services.projects(github, self.kit), {"portal": "org/portal"})
        self.git("remote", "add", "origin", "git@github.com:me/kit.git")
        for url in ("git@github.com:me/kit.git", "https://github.com/me/kit", "ssh://git@github.com:22/me/kit.git"):
            with self.subTest(url):
                self.git("remote", "set-url", "origin", url)
                self.assertEqual(hosted_at(self.kit), ("github.com", "me/kit"))
        self.assertEqual(services.projects(github, self.kit), {"portal": "org/portal", "kit": "me/kit"})
        for name, code, expected in (
            ("another tool", {"kind": "gitlab", "url": "https://git.x", "projects": {"a": "g/a"}}, {"a": "g/a"}),
            ("its own name for it", {"kind": "github", "projects": {"tools": "me/kit"}}, {"tools": "me/kit"}),
            ("no projects", {"kind": "github"}, {}),
        ):
            with self.subTest(name):
                self.assertEqual(services.projects({"code": code}, self.kit), expected)

    def test_a_copy_without_its_own_repo_has_none(self):
        self.assertEqual(version(self.kit), "unknown")
        self.git("init")
        (self.kit / "copy").mkdir()
        self.assertEqual(version(self.kit / "copy"), "unknown")
        self.assertIsNone(hosted_at(self.kit / "copy"))
