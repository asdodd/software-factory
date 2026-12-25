import os
import subprocess
import tempfile
import unittest
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from unittest import mock

from factory import gates, profiles


class GatesTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.repo = Path(self.tmp.name) / "repo"
        self.repo.mkdir()
        self.git("init", "-q", "-b", "main")
        self.git("config", "user.email", "t@example.invalid")
        self.git("config", "user.name", "t")
        self.write("app.py", "x = 1\ny = 2\n")
        self.write("tests/test_app.py", "def test_x():\n    assert True\n")
        self.write(".gitlab-ci.yml", "test: {}\n")
        self.commit()
        self.git("checkout", "-q", "-b", "ai/T-1")

    def git(self, *args):
        subprocess.run(["git", "-C", str(self.repo), *args], check=True, capture_output=True)

    def write(self, name, text):
        path = self.repo / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)

    def commit(self):
        self.git("add", "-A")
        self.git("commit", "-qm", "change")

    def failed(self, protected=()):
        self.commit()
        return sorted({f.gate for f in gates.check(str(self.repo), "main", protected)})

    def run_main(self, *args):
        out = StringIO()
        with redirect_stdout(out):
            code = gates.main(["--repo", str(self.repo), "--base", "main", *args])
        return code, out.getvalue()

    def test_a_plain_change_of_any_size_passes(self):
        for n in range(40):
            self.write(f"pkg/m{n}.py", "".join(f"v{i} = {i}\n" for i in range(50)))
        self.assertEqual(self.failed(), [])

    def test_file_level_gates(self):
        self.write(".gitlab-ci.yml", "test: {allow_failure: true}\n")
        self.write("docs/notes.md", "# notes\n")
        self.write("requirements.txt", "ruff\n")
        (self.repo / "tests" / "test_app.py").unlink()
        os.symlink("app.py", self.repo / "link.py")
        self.assertEqual(self.failed(), ["deleted tests", "new docs", "protected paths", "symlinks"])

    def test_a_to_do_file_is_checked_and_is_not_a_new_doc(self):
        good = (
            "# To-dos: Sleep\n\n- Ticket: none\n- Repos: [app](https://example.test/app)\n"
            "- MR: branch `ai/T-1`\n- Written: 2026-12-24\n\n## One\n\n**What to do:** a\n\n"
            "**Why it matters:** b\n\n**Why not in the ticket:** c\n\n**Where:** d\n\n"
            "**Done when:** e\n\n**Kind:** bug\n"
        )
        self.write(".software-factory/TODO/sleep_TODO.md", good)
        self.write(".software-factory/NOT_PLANNED.md", "# Not planned\n")
        self.assertEqual(self.failed(), [])
        config = Path(self.tmp.name) / "factory.toml"
        config.write_text('[code]\nbranch_only = ["repo"]\n')
        code, said = self.run_main("--config", str(config))
        self.assertEqual(code, 1)
        self.assertIn("branch-only repo", said)
        self.write(".software-factory/TODO/sleep_TODO.md", good.replace("**Where:** d\n\n", ""))
        self.assertEqual(self.failed(), ["to-do files"])
        self.write(".software-factory/TODO/sleep_TODO.md", good)
        self.write(".software-factory/TODO/old/sleep_TODO.md", good)
        self.assertEqual(self.failed(), ["new docs", "to-do files"])

    def test_a_submodule_pointer_is_caught(self):
        head = subprocess.run(
            ["git", "-C", str(self.repo), "rev-parse", "HEAD"], check=True, capture_output=True, text=True
        ).stdout.strip()
        self.git("update-index", "--add", "--cacheinfo", f"160000,{head},vendor/lib")
        self.git("commit", "-qm", "bump")
        self.assertEqual([f.gate for f in gates.check(str(self.repo), "main")], ["submodules"])

    def test_line_level_gates(self):
        cases = {
            "skip markers": ["@pytest.mark.skip", "def test_a(): pass"],
            "suppressions": ["import os  # noqa: F401"],
            "debug leftovers": ["breakpoint()"],
            "swallowed errors": ["try:", "    f()", "except Exception:", "    pass"],
            "comments": ["# add one"],
        }
        for gate, lines in cases.items():
            with self.subTest(gate=gate):
                diff = f"+++ b/a.py\n@@ -0,0 +1,{len(lines)} @@\n" + "".join(f"+{x}\n" for x in lines)
                found = [*gates.line_gates(diff), *gates.comment_gates(diff)]
                self.assertEqual([f.gate for f in found], [gate])

    def test_a_handler_that_does_something_passes(self):
        lines = ["try:", "    f()", "except ValueError:", "    pass", "except Exception as e:", "    log(e)"]
        diff = f"+++ b/a.py\n@@ -0,0 +1,{len(lines)} @@\n" + "".join(f"+{x}\n" for x in lines)
        self.assertEqual(list(gates.line_gates(diff)), [])

    def test_whitespace_only_changes_are_churn(self):
        self.write("app.py", "x  =  1\ny = 2\n")
        self.assertEqual(self.failed(), ["unrelated churn"])

    def profile(self, *paths):
        return "## Protected paths\n\n" + "".join(f"- `{p}`\n" for p in paths) + "\n## Notes\n\n- `app.py`\n"

    def on_main(self, text):
        self.git("checkout", "-q", "main")
        self.write(profiles.IN_REPO, text)
        self.commit()
        self.git("checkout", "-q", "-B", "ai/T-1")

    def kit_profile(self, *paths):
        kit = Path(self.tmp.name) / "kit"
        shipped = kit / "repo_profiles" / "repo" / "PROFILE.md"
        shipped.parent.mkdir(parents=True, exist_ok=True)
        shipped.write_text(self.profile(*paths))
        patcher = mock.patch.object(profiles, "KIT", kit)
        patcher.start()
        self.addCleanup(patcher.stop)
        return kit

    def test_the_repo_s_own_profile_comes_before_the_kit_s(self):
        def read(**kw):
            return gates.profile_protected(profiles.read(self.repo, "HEAD", **kw))

        kit = self.kit_profile("kit/")
        self.assertEqual(read(kit=kit), ["kit/"])
        self.write(profiles.IN_REPO, self.profile("own/"))
        self.commit()
        self.assertEqual(read(kit=kit), ["own/"])
        self.assertEqual(read(kit=kit, branch_only=["repo"]), ["kit/"])
        self.assertEqual(read(kit=kit / "none", branch_only=["repo"]), [])

    def test_the_kit_s_profile_protects_a_repo_with_none(self):
        self.kit_profile("app.py")
        self.write("app.py", "x = 3\ny = 2\n")
        self.commit()
        self.assertIn("app.py matches app.py", self.run_main()[1])

    def test_an_mr_can_t_remove_a_protected_path_from_its_own_checks(self):
        self.on_main(self.profile("schema/"))
        self.write(profiles.IN_REPO, self.profile())
        self.write("schema/a.sql", "select 1;\n")
        self.commit()
        mr = Path(self.tmp.name) / "MR.md"
        mr.write_text("".join(f"## {s}\n\nx\n" for s in gates.kit_sections()))
        code, said = self.run_main("--mr", str(mr))
        self.assertEqual(code, 1)
        self.assertIn("protected paths: schema/a.sql matches schema/", said)
        self.assertIn("profile rules: the MR doesn't say that protected path `schema/` is removed", said)
        mr.write_text(mr.read_text() + "Removes `schema/`.\n")
        self.assertNotIn("profile rules:", self.run_main("--mr", str(mr))[1])

    def test_the_kit_s_own_mr_can_t_delete_or_move_the_profile_that_protects_it(self):
        held = "repo_profiles/repo/PROFILE.md"
        self.git("checkout", "-q", "main")
        self.write("repo_profiles/TEMPLATE.md", "# Profile\n")
        self.write(held, self.profile("app.py"))
        self.commit()
        self.kit_profile()
        mr = Path(self.tmp.name) / "MR.md"
        mr.write_text("".join(f"## {s}\n\nx\n" for s in gates.kit_sections()) + "Removes `app.py`.\n")
        for moved in (None, "repo_profiles/other/PROFILE.md"):
            with self.subTest(moved=moved):
                self.git("checkout", "-q", "-B", "ai/T-1", "main")
                if moved:
                    (self.repo / moved).parent.mkdir()
                    self.git("mv", held, moved)
                else:
                    self.git("rm", "-q", held)
                self.write("app.py", "x = 3\ny = 2\n")
                self.commit()
                code, said = self.run_main("--mr", str(mr))
                self.assertEqual(code, 1)
                self.assertIn("protected paths: app.py matches app.py", said)

    def test_a_repo_with_its_own_template_keeps_the_kit_s_protected_paths(self):
        self.git("checkout", "-q", "main")
        self.write("repo_profiles/TEMPLATE.md", "# Profile\n")
        self.commit()
        self.git("checkout", "-q", "-B", "ai/T-1")
        self.kit_profile("app.py")
        self.write("app.py", "x = 3\ny = 2\n")
        self.commit()
        self.assertIn("protected paths: app.py matches app.py", self.run_main()[1])

    def test_a_protected_path_the_mr_adds_applies_at_once(self):
        self.on_main(self.profile())
        self.write(profiles.IN_REPO, self.profile("app.py"))
        self.write("app.py", "x = 3\ny = 2\n")
        self.commit()
        code, said = self.run_main()
        self.assertEqual(code, 1)
        self.assertIn("app.py matches app.py", said)
        self.assertIn("protected path `app.py` is added", said)

    def test_a_kit_mr_that_edits_a_profile_it_holds_is_pointed_out(self):
        self.write("repo_profiles/other/PROFILE.md", self.profile("schema/"))
        self.commit()
        self.assertIn("protected path `schema/` is added", self.run_main()[1])

    def test_profile_paths_are_protected_and_placeholders_are_not(self):
        profile = self.profile("schema/", "<path>")
        self.write("schema/a.sql", "select 1;\n")
        self.write("app.py", "x = 3\ny = 2\n")
        self.assertEqual(self.failed(gates.profile_protected(profile)), ["protected paths"])

    def test_a_gate_is_allowed_only_with_a_reason_and_the_reason_is_printed(self):
        self.write(".gitlab-ci.yml", "test: {image: new}\n")
        self.commit()
        self.assertEqual(self.run_main()[0], 1)
        code, out = self.run_main("--allow", "protected paths=T-1 asks for a CI change")
        self.assertEqual(code, 0)
        self.assertIn("allowed protected paths (1 hit(s)): T-1 asks for a CI change", out)
        for bad in ("protected paths", "repo commands=it is slow"):
            with self.subTest(bad=bad), self.assertRaises(SystemExit):
                self.run_main("--allow", bad)

    def test_mr_sections_and_repo_commands(self):
        mr = Path(self.tmp.name) / "MR.md"
        mr.write_text("## What changed\n\nx\n")
        code, out = self.run_main("--mr", str(mr), "--run", "echo broken; exit 3")
        self.assertEqual(code, 1)
        self.assertIn("mr sections: missing: Why", out)
        self.assertIn("exited 3\n    broken", out)
        mr.write_text("".join(f"## {s}\n\nx\n" for s in gates.kit_sections()))
        self.assertEqual(self.run_main("--mr", str(mr), "--run", "true"), (0, "gates: pass\n"))


if __name__ == "__main__":
    unittest.main()
