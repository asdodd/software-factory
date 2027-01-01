import json
import os
import subprocess
import tempfile
import unittest
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from unittest import mock

from factory import comments, gates, profiles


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

    def test_an_image_of_any_commit_is_checked_before_the_pr(self):
        tools = Path(self.tmp.name) / "tools"
        tools.mkdir()
        stub = tools / "tesseract"
        (self.repo / "shot.png").write_bytes(b"png")
        self.commit()
        self.git("rm", "-q", "shot.png")
        self.git("commit", "-qm", "take it out")
        path = f"{tools}{os.pathsep}{os.environ['PATH']}"
        with mock.patch.dict(os.environ, {"PATH": path}):
            for text, code in (("made up", 0), ("propri" + "etary", 1)):
                stub.write_text(f'#!/bin/sh\necho {text} > "$2.txt"\n')
                stub.chmod(0o755)
                got, out = self.run_main()
                self.assertEqual(got, code, out)
            self.assertIn("images: shot.png", out)
        with mock.patch.object(gates.shutil, "which", return_value=None):
            got, out = self.run_main()
        self.assertEqual(got, 0, out)
        self.assertIn("install tesseract", out)

    def test_a_plain_change_of_any_size_passes(self):
        for n in range(40):
            self.write(f"pkg/m{n}.py", "".join(f"v{i} = {i}\n" for i in range(50)))
        self.assertEqual(self.failed(), [])

    def test_a_listed_third_party_file_is_skipped_only_while_it_is_unchanged(self):
        def put(name, data):
            (self.repo / name).parent.mkdir(parents=True, exist_ok=True)
            (self.repo / name).write_bytes(data)

        def comments_alone():
            with redirect_stdout(StringIO()):
                return comments.main(["--repo", str(self.repo), "--base", "main"])

        listed = {name: (gates.KIT / name).read_bytes() for name in comments.VENDORED}
        both = ["comments", "swallowed errors"]
        trips = {name: both for name in listed}
        trips["factory/web/xterm.css"] = trips["factory/web/xterm-addon-fit.js"] = ["comments"]
        trips["factory/web/xterm.js"] = ["swallowed errors"]
        for name, data in listed.items():
            put(name, data)
        self.assertEqual((self.failed(), comments_alone()), ([], 0))

        for name, data in listed.items():
            with self.subTest(changed=name):
                put(name, data[:-1] + (b";" if data[-1:] != b";" else b" "))
                self.assertEqual((self.failed(), comments_alone()), (trips[name], int("comments" in trips[name])))
                put(name, data)

        for name, data in listed.items():
            with self.subTest(unlisted=name):
                other = self.repo / f"other{Path(name).suffix}"
                put(other.name, data)
                self.assertEqual((self.failed(), comments_alone()), (trips[name], int("comments" in trips[name])))
                other.unlink()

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
        for bad in ("protected paths", "repo commands=it is slow", "replay scores=no time"):
            with self.subTest(bad=bad), self.assertRaises(SystemExit):
                self.run_main("--allow", bad)

    def requiring(self, *sections):
        return "## Required MR sections\n\n" + "".join(f"- `{s}`\n" for s in sections) + "\n## Notes\n\n- `Notes`\n"

    def missing(self, sections, *args):
        mr = Path(self.tmp.name) / "MR.md"
        mr.write_text("".join(f"## {s}\n\nx\n" for s in sections))
        said = self.run_main("--mr", str(mr), *args)[1]
        return [line.split("missing: ")[1] for line in said.splitlines() if "missing: " in line]

    def test_the_target_s_profile_says_which_sections_an_mr_must_have(self):
        self.on_main(self.requiring("Why", "Rollout", "<name>"))
        self.assertEqual(self.missing(["Why"]), ["Rollout"])
        self.assertEqual(self.missing(["Why", "Rollout"]), [])
        self.assertEqual(self.missing(["Why", "Rollout"], "--section", "Risk"), ["Risk"])

    def test_the_branch_can_t_drop_a_required_section_and_ca_plugine(self):
        self.on_main(self.requiring("Why", "Rollout"))
        for branch in (self.requiring("Why", "Risk"), "# Profile\n"):
            with self.subTest(branch=branch):
                self.write(profiles.IN_REPO, branch)
                self.commit()
                self.assertIn("Rollout", self.missing(["Why"]))
        self.write(profiles.IN_REPO, self.requiring("Risk"))
        self.commit()
        self.assertEqual(self.missing(["Why", "Rollout"]), ["Risk"])

    def test_a_first_list_of_sections_on_the_branch_keeps_the_kit_s(self):
        self.write(profiles.IN_REPO, self.requiring("Rollout"))
        self.commit()
        self.assertEqual(self.missing(["Rollout"]), gates.kit_sections())
        self.assertEqual(self.missing(gates.kit_sections()), ["Rollout"])

    def test_a_profile_without_the_list_works_as_before(self):
        self.on_main("## MR format\n\n- Required sections: Rollout\n")
        self.assertEqual(self.missing([]), gates.kit_sections())
        self.assertEqual(self.missing([], "--section", "Risk"), ["Risk"])

    def test_the_kit_s_mr_can_t_drop_a_section_by_removing_the_profile_it_holds(self):
        held = "repo_profiles/repo/PROFILE.md"
        self.git("checkout", "-q", "main")
        self.write(held, self.requiring("Rollout"))
        self.commit()
        self.git("checkout", "-q", "-B", "ai/T-1")
        self.git("rm", "-q", held)
        self.commit()
        self.assertEqual(self.missing([]), ["Rollout"])

    def test_the_kit_s_own_profile_lists_the_template_s_sections(self):
        own = (gates.KIT / profiles.IN_REPO).read_text()
        self.assertEqual(gates.profile_sections(own), gates.kit_sections())
        template = (gates.KIT / "repo_profiles" / "TEMPLATE.md").read_text()
        self.assertIn("\n## Required MR sections\n", template)
        self.assertEqual(gates.profile_sections(template), [])

    def test_a_list_of_sections_that_would_be_ignored_fails(self):
        mr = Path(self.tmp.name) / "MR.md"
        mr.write_text("".join(f"## {s}\n\nx\n" for s in [*gates.kit_sections(), "Why"]))
        for listed, said in (
            ("- Rollout\n", "not one name in backticks: - Rollout"),
            ("- `Why` and `Rollout`\n", "not one name in backticks: - `Why` and `Rollout`"),
            ("* `Rollout`\n", "not one name in backticks: * `Rollout`"),
            ("Why, Rollout\n", "has no bullets"),
        ):
            with self.subTest(listed=listed):
                self.write(profiles.IN_REPO, "## Required MR sections\n\n" + listed)
                self.commit()
                code, out = self.run_main("--mr", str(mr))
                self.assertEqual(code, 1)
                self.assertIn(said, out)

    def test_spaces_around_the_list_s_lines_don_t_hide_it(self):
        self.on_main("## Required MR sections  \r\n\r\nProse.\r\n\r\n  - `Rollout`  \r\n")
        self.assertEqual(self.missing([]), ["Rollout"])

    def test_an_mr_can_repair_the_target_s_broken_list(self):
        self.git("checkout", "-q", "main")
        self.write(profiles.IN_REPO, "## Required MR sections\n\n- `Why`\n- Rollout\n")
        self.commit()
        self.git("checkout", "-q", "-B", "ai/T-1")
        self.write(profiles.IN_REPO, self.requiring("Why", "Rollout"))
        self.commit()
        self.assertEqual(self.missing(["Why", "Rollout"]), [])
        self.assertIn("gates: pass", self.run_main("--mr", str(Path(self.tmp.name) / "MR.md"))[1])

    def test_mr_sections_and_repo_commands(self):
        mr = Path(self.tmp.name) / "MR.md"
        mr.write_text("## What changed\n\nx\n")
        code, out = self.run_main("--mr", str(mr), "--run", "echo broken; exit 3")
        self.assertEqual(code, 1)
        self.assertIn("mr sections: missing: Why", out)
        self.assertIn("exited 3\n    broken", out)
        mr.write_text("".join(f"## {s}\n\nx\n" for s in gates.kit_sections()))
        self.assertEqual(self.run_main("--mr", str(mr), "--run", "true"), (0, "gates: pass\n"))


class GuardedFilesTest(unittest.TestCase):
    make_repo = GatesTest.setUp
    git = GatesTest.git
    write = GatesTest.write
    commit = GatesTest.commit
    run_main = GatesTest.run_main

    def setUp(self):
        self.make_repo()
        self.kit = Path(self.tmp.name).resolve() / "installed" / "worktrees" / "T-9" / "kit"
        self.kit.mkdir(parents=True)
        origin = "git@example.invalid:me/kit.git"
        for command in (["init", "-q"], ["remote", "add", "origin", origin]):
            subprocess.run(["git", "-C", str(self.kit), *command], check=True)
        self.git("remote", "add", "origin", origin)
        self.patch(gates, "KIT", self.kit)
        environment = mock.patch.dict(os.environ)
        environment.start()
        self.addCleanup(environment.stop)
        os.environ.pop("FACTORY_RUN", None)

    def patch(self, *args):
        patcher = mock.patch.object(*args)
        patcher.start()
        self.addCleanup(patcher.stop)

    def ticket(self, text, where=None):
        where = where or self.kit.parents[2]
        (where / "factory.toml").write_text('[tickets]\nkind = "file"\npath = "tickets.json"\n')
        ticket = {"repos": ["kit"], "labels": [], "title": "A ticket", "text": text, "comments": []}
        (where / "tickets.json").write_text(json.dumps({"tickets": {"T-1": ticket}}))

    def change(self, *names):
        for name in names:
            self.write(name, "x = 3\n")
        self.commit()
        return self.run_main()

    def test_each_kind_needs_its_own_line_and_is_named(self):
        self.ticket("Do it.\n")
        for kind, path in (
            ("guard", "hooks/guard.py"),
            ("guard", ".claude/settings.json"),
            ("gates", "factory/gates.py"),
            ("gates", "factory/comments.py"),
            ("merge rules", "factory/merge_rules.py"),
            ("cases", "evals/cases/one.toml"),
        ):
            with self.subTest(path=path):
                self.git("checkout", "-q", "-B", "ai/T-1", "main")
                code, said = self.change(path)
                self.assertEqual(code, 1)
                self.assertIn(f"guarded files: {path}", said)
                self.assertIn(f"`May change: {kind}`", said)

    def described(self, scores):
        mr = Path(self.tmp.name) / "MR.md"
        mr.write_text(f"## What changed\n\n{scores}\n\n## Why\n")
        return self.run_main("--mr", str(mr), "--section", "What changed")

    def test_a_change_to_what_agents_are_told_needs_scores_or_a_reason(self):
        table = "| Case | Before (1a2b3c4d5e6f) | After (6f5e4d3c2b1a, m) |\n|---|---|---|\n| Total | 1 of 1 | 1 of 1 |"
        for path in ("AGENTS.md", ".claude/skills/pr/SKILL.md", "docs/models.md"):
            with self.subTest(path=path):
                self.git("checkout", "-q", "-B", "ai/T-1", "main")
                self.write(path, "text\n")
                self.commit()
                for without in (
                    "",
                    "## Replay scores\n\nSoon.",
                    "## Replay scores\n\nNot run: <reason>",
                    f"## Replay scores\n\n```\n{table}\n```",
                ):
                    code, said = self.described(without)
                    self.assertEqual(code, 1, without)
                    self.assertIn(f"replay scores: {path}", said)
                for shown in (f"## Replay scores\n\n{table}", "## Replay scores\n\nNot run: a person has to."):
                    code, said = self.described(shown)
                    self.assertNotIn("replay scores", said, shown)

    def test_other_changes_and_other_repos_need_no_scores(self):
        self.write("README.txt", "text\n")
        self.commit()
        self.assertNotIn("replay scores", self.described("")[1])
        self.write("AGENTS.md", "text\n")
        self.commit()
        self.patch(gates, "KIT", Path(self.tmp.name) / "elsewhere")
        self.assertNotIn("replay scores", self.described("")[1])

    def test_the_line_passes_only_what_it_names(self):
        self.ticket("Do it.\n\nMay change: gates, merge rules\n")
        self.assertEqual(self.change("factory/gates.py", "factory/merge_rules.py")[0], 0)
        code, said = self.change("evals/cases/one.toml")
        self.assertEqual(code, 1)
        self.assertIn("May change: cases", said)
        self.assertNotIn("May change: gates", said)

    def test_a_line_that_is_only_quoted_grants_nothing(self):
        self.ticket("A person asks with `May change: gates`.\n\n```\nMay change: gates\n```\n")
        self.assertEqual(self.change("factory/gates.py")[0], 1)

    def test_no_flag_grants_it(self):
        self.ticket("Do it.\n")
        self.write("factory/gates.py", "x = 3\n")
        self.commit()
        with self.assertRaises(SystemExit), mock.patch("sys.stderr", StringIO()):
            self.run_main("--allow", "guarded files=because")
        own = Path(self.tmp.name) / "own"
        own.mkdir()
        self.ticket("May change: gates\n", own)
        self.assertEqual(self.run_main("--config", str(own / "factory.toml"))[0], 1)

    def test_a_ticket_clone_reads_the_installation_s_settings(self):
        self.ticket("May change: gates\n")
        self.assertEqual(self.change("factory/gates.py")[0], 0)

    def test_settings_written_inside_the_clone_grant_nothing(self):
        self.ticket("May change: gates\n", self.kit)
        code, said = self.change("factory/gates.py")
        self.assertEqual(code, 1)
        self.assertIn("FileNotFoundError", said)

    def test_a_branch_named_after_another_ticket_grants_nothing(self):
        self.ticket("May change: gates\n")
        with mock.patch.dict(os.environ, {"FACTORY_RUN": "T-2"}):
            code, said = self.change("factory/gates.py")
        self.assertEqual(code, 1)
        self.assertIn("the work of T-2", said)
        clone = Path(self.tmp.name) / "worktrees" / "T-3" / "repo"
        clone.parent.mkdir(parents=True)
        self.repo = self.repo.rename(clone)
        self.assertIn("the work of T-3", self.run_main()[1])

    def test_what_applies_the_deny_list_is_guarded_and_the_rest_of_agent_py_is_not(self):
        self.ticket("Do it.\n")
        code = "from factory.merge_rules import deny\n\n\ndef fill(a):\n    return deny(a)\n\n\nx = 1\n"
        self.git("checkout", "-q", "main")
        self.write("factory/agent.py", code)
        self.commit()
        self.git("checkout", "-q", "-B", "ai/T-1")
        self.write("factory/agent.py", code.replace("x = 1", "x = 2"))
        self.commit()
        self.assertEqual(self.run_main()[0], 0)
        self.write("factory/agent.py", code.replace("return deny(a)", "return a"))
        self.commit()
        status, said = self.run_main()
        self.assertEqual(status, 1)
        self.assertIn("factory/agent.py", said)
        self.assertIn("May change: merge rules", said)

    def test_a_stack_s_branch_names_the_same_ticket(self):
        self.ticket("May change: gates\n")
        self.git("checkout", "-q", "-b", "ai/T-1-2")
        self.assertEqual(self.change("factory/gates.py")[0], 0)

    def test_an_unreadable_ticket_fails_and_says_why(self):
        for branch, why in (("ai/T-1", "FileNotFoundError"), ("tidy", "names no ticket"), ("ai/T-2", "T-2 does not")):
            with self.subTest(branch=branch):
                if branch == "ai/T-2":
                    self.ticket("May change: gates\n")
                self.git("checkout", "-q", "-B", branch, "main")
                code, said = self.change("factory/gates.py")
                self.assertEqual(code, 1)
                self.assertIn("can't be read", said)
                self.assertIn(why, said)

    def test_github_without_a_token_is_read_with_gh(self):
        (self.kit.parents[2] / "factory.toml").write_text('[code]\nkind = "github"\n[code.projects]\nT = "me/kit"\n')
        real = subprocess.run
        asked = []

        def run(command, *args, **kwargs):
            if command[0] != "gh":
                return real(command, *args, **kwargs)
            asked.append(command)
            return subprocess.CompletedProcess(command, 0, json.dumps({"body": "May change: gates"}), "")

        self.patch(gates.shutil, "which", mock.Mock(return_value="/bin/gh"))
        self.patch(gates.subprocess, "run", run)
        with mock.patch.dict(os.environ):
            os.environ.pop("GITHUB_TOKEN", None)
            self.assertEqual(self.change("factory/gates.py")[0], 0)
        self.assertEqual(asked, [["gh", "api", "repos/me/kit/issues/1"]])

    def test_the_merge_rule_in_agents_md_is_guarded_and_the_rest_of_it_is_not(self):
        self.ticket("Do it.\n")
        rule = "- **Never merge or approve an MR**. A person does.\n- Other.\n"
        self.git("checkout", "-q", "main")
        self.write("AGENTS.md", rule)
        self.commit()
        self.git("checkout", "-q", "-B", "ai/T-1")
        self.write("AGENTS.md", rule.replace("Other", "Another"))
        self.commit()
        self.assertEqual(self.run_main()[0], 0)
        self.write("AGENTS.md", rule.replace("A person does", "You may"))
        self.commit()
        code, said = self.run_main()
        self.assertEqual(code, 1)
        self.assertIn("May change: merge rules", said)

    def test_another_repo_is_not_affected(self):
        self.git("remote", "set-url", "origin", "git@example.invalid:me/app.git")
        self.assertEqual(self.change("factory/gates.py", "hooks/pre-commit")[0], 0)


if __name__ == "__main__":
    unittest.main()
