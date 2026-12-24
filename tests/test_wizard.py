import stat
import subprocess
import tempfile
import unittest
from pathlib import Path

TEMPLATE = Path(__file__).parent.parent / ".claude" / "skills" / "wizard" / "template.sh"


class WizardTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.env = Path(self.tmp.name) / ".env"
        self.library = TEMPLATE.read_text().split(": STAGES\n")[0]

    def run_wizard(self, stages, answers, library=None):
        return subprocess.run(
            ["bash", "-c", (library or self.library) + stages],
            input=answers,
            text=True,
            capture_output=True,
            env={"PATH": "/usr/bin:/bin", "ENV_FILE": str(self.env)},
        )

    def test_the_example_runs_and_never_prints_the_secret(self):
        bin_dir, opened = Path(self.tmp.name) / "bin", Path(self.tmp.name) / "opened"
        bin_dir.mkdir()
        for name in ("open", "xdg-open", "wslview"):
            (bin_dir / name).write_text(f"#!/bin/sh\necho \"$1\" >>'{opened}'\n")
            (bin_dir / name).chmod(0o755)
        run = subprocess.run(
            ["bash", str(TEMPLATE)],
            input="s3cret\n",
            text=True,
            capture_output=True,
            env={"PATH": f"{bin_dir}:/bin:/usr/bin", "ENV_FILE": str(self.env)},
        )
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertIn("Stage 1 of 1", run.stdout)
        self.assertEqual(opened.read_text(), "https://example.com/keys\n")
        self.assertNotIn("s3cret", run.stdout + run.stderr)
        self.assertEqual(self.env.read_text(), "API_KEY='s3cret'\n")
        self.assertEqual(stat.S_IMODE(self.env.stat().st_mode), 0o600)

    def test_writing_a_value_again_replaces_it_and_keeps_the_rest(self):
        self.env.write_text("A='old'\nAB='keep'\n")
        run = self.run_wizard('stage x\nask V value\nwrite_env A "$V"\nfinish\n', "it's $HOME\n")
        self.assertEqual(run.returncode, 0, run.stderr)
        loaded = subprocess.run(
            ["bash", "-c", f'. {self.env}; printf \'%s|%s\' "$A" "$AB"'], capture_output=True, text=True
        ).stdout
        self.assertEqual(loaded, "it's $HOME|keep")

    def test_a_wrong_stage_count_and_a_refused_confirm_stop_the_run(self):
        self.assertIn("TOTAL_STAGES", self.run_wizard("stage a\nstage b\nfinish\n", "").stderr)
        run = self.run_wizard("stage a\nconfirm 'Delete it?' || fail stopped\necho deleted\n", "n\n")
        self.assertEqual(run.returncode, 1)
        self.assertNotIn("deleted", run.stdout)


if __name__ == "__main__":
    unittest.main()
