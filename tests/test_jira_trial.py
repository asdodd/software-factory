import subprocess
import tempfile
import tomllib
import unittest
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from unittest import mock

from factory import jira_trial


class Docker:
    """Containers and volumes by name, each with the run that labelled it."""

    def __init__(self, memory=8_000_000_000, running=True):
        self.memory, self.running = memory, running
        self.made: dict[str, dict[str, str]] = {"container": {}, "volume": {}, "network": {}}
        self.fails = ""

    def __call__(self, *args, check=True):
        code, out, err = 0, "", ""
        if args[0] == self.fails:
            code, err = 1, "it broke"
        elif args[0] == "info":
            code, out = (0, f"{self.memory}\n") if self.running else (1, "")
        elif args[1:2] == ("create",):
            self.made[args[0]][args[-1]] = args[3].split("=")[1]
        elif args[0] == "run":
            self.made["container"][args[3]] = args[5].split("=")[1]
        elif args[1:2] == ("inspect",):
            found = self.made[args[0]].get(args[-1])
            code, out, err = (1, "", "Error: No such object") if found is None else (0, found + "\n", "")
        elif args[0] == "rm":
            del self.made["container"][args[-1]]
        elif args[1:2] == ("rm",):
            del self.made[args[0]][args[-1]]
        if code and check:
            raise jira_trial.Problem(f"Docker couldn't {args[0]}: {err}")
        return subprocess.CompletedProcess(args, code, out, err)


class JiraTrialTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.dir = Path(temp.name)
        self.folder = self.dir / "trial"
        self.licence = self.dir / "licence"
        self.licence.write_text("AAAB\nCCCD\n")
        self.docker = Docker()
        for patch in (
            mock.patch.object(jira_trial, "docker", self.docker),
            mock.patch.object(jira_trial.shutil, "which", return_value="/usr/bin/docker"),
            mock.patch.dict(jira_trial.os.environ, {"JIRA_TRIAL_LICENCE": ""}),
            redirect_stdout(StringIO()),
        ):
            patch.__enter__()
            self.addCleanup(patch.__exit__, None, None, None)

    def up(self, licence=None):
        jira_trial.up(self.folder, "10.3.28", 2990, str(licence or self.licence))

    def refused(self, *args):
        with self.assertRaises(jira_trial.Problem) as raised:
            self.up(*args)
        return str(raised.exception)

    def half_started(self):
        with mock.patch.object(jira_trial, "wait_for", side_effect=jira_trial.Problem("Jira didn't answer.")):
            self.refused()

    def test_what_is_missing_is_said_and_nothing_is_made(self):
        self.docker.running = False
        self.assertIn("Docker isn't running", self.refused())
        self.docker.running, self.docker.memory = True, 2_000_000_000
        self.assertIn("2.0 GB of memory", self.refused())
        self.docker.memory = 8_000_000_000
        self.assertIn("licence is missing", self.refused(self.dir / "none"))
        self.assertFalse(self.folder.exists())
        self.assertEqual(self.docker.made, {"container": {}, "volume": {}, "network": {}})

    def test_down_works_with_too_little_memory_to_start_jira(self):
        self.half_started()
        self.docker.memory = 2_000_000_000
        self.assertEqual(jira_trial.main(["--folder", str(self.folder), "down"]), 0)
        self.assertFalse(self.folder.exists())

    def test_down_removes_a_start_that_failed_halfway(self):
        for step in ("run", ""):
            with self.subTest(step):
                self.docker.fails = step
                self.half_started()
                self.docker.fails = ""
                jira_trial.down(self.folder)
                self.assertEqual(self.docker.made, {"container": {}, "volume": {}, "network": {}})
                self.assertFalse(self.folder.exists())

    def test_down_leaves_what_it_did_not_make(self):
        self.half_started()
        (name,) = self.docker.made["volume"]
        self.docker.made["volume"][name] = "another run"
        (network,) = self.docker.made["network"]
        self.docker.made["network"][network] = "another run"
        self.docker.made["container"]["mine"] = ""
        (self.folder / "notes").write_text("the person's")
        jira_trial.down(self.folder)
        kept = {"container": {"mine": ""}, "volume": {name: "another run"}, "network": {network: "another run"}}
        self.assertEqual(self.docker.made, kept)
        self.assertEqual([path.name for path in self.folder.iterdir()], ["notes"])

    def test_a_second_start_is_refused_and_secrets_are_the_owner_s_alone(self):
        self.half_started()
        self.assertIn("already there", self.refused())
        self.assertEqual((self.folder / "env").stat().st_mode & 0o777, 0o600)

    def test_it_listens_on_this_computer_only(self):
        seen = []

        def note(*args, **kwargs):
            seen.append(args)
            return self.docker(*args, **kwargs)

        with mock.patch.object(jira_trial, "docker", note):
            self.half_started()
        published = [args[args.index("--publish") + 1] for args in seen if "--publish" in args]
        self.assertEqual(published, ["127.0.0.1:2990:8080"])

    def test_the_test_factory_s_settings_point_to_the_trial_and_open_no_mr(self):
        found = tomllib.loads(jira_trial.settings(self.folder, "http://127.0.0.1:2990", "someone/kit"))
        self.assertEqual(found["tickets"]["url"], "http://127.0.0.1:2990")
        self.assertEqual((found["code"]["branch_only"], found["code"]["projects"]), (["kit"], {"kit": "someone/kit"}))
        self.assertNotIn("code", tomllib.loads(jira_trial.settings(self.folder, "http://127.0.0.1:2990", "")))

    def test_the_page_s_form_says_which_step_it_is(self):
        page = '<form action="SetupMailNotifications.jspa"><input name="noemail" value="true"></form>'
        step = jira_trial.setup_form("http://x/secure/SetupAdminAccount.jspa", page)[0]
        self.assertEqual(step, "SetupMailNotifications")

    def test_a_setup_page_it_does_not_know_is_said_once_with_what_to_click(self):
        page = '<title>Pick a colour</title><form action="SetupColour.jspa"><input type="submit" value="Onward"></form>'
        address = "http://x/secure/SetupColour!default.jspa"
        with (
            mock.patch.object(jira_trial, "state", side_effect=["FIRST_RUN", "FIRST_RUN", "RUNNING"]),
            mock.patch.object(jira_trial.Browser, "fetch", return_value=(address, page)),
            mock.patch.object(jira_trial.time, "sleep"),
            redirect_stdout(StringIO()) as said,
        ):
            jira_trial.set_up("http://x", "licence", "password", self.dir / "env")
        self.assertEqual(said.getvalue().count("By hand: open http://x"), 1)
        self.assertIn(f'fill in the page "Pick a colour" ({address}) and click "Onward"', said.getvalue())

    def test_setup_reads_what_a_page_sends(self):
        forms = jira_trial._Forms()
        forms.feed(
            '<form action="SetupDatabase.jspa"><input type="hidden" name="atl_token" value="t">'
            '<input type="radio" name="kind" value="a"><input type="radio" name="kind" value="b" checked>'
            '<input type="submit" name="go" value="Next"></form>'
        )
        self.assertEqual(forms.forms, [("SetupDatabase.jspa", {"atl_token": "t", "kind": "b"})])


if __name__ == "__main__":
    unittest.main()
