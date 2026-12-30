"""Pasted keys, looked for from outside while a command runs: as another program of the same user would."""

import json
import os
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

from factory import handover

SECRET = "made-up/secret+for=the&outside"
TOKEN = "made-up-token-for-the-outside"
KEYS = {"AWS_ACCESS_KEY_ID": "AKIAMADEUPOUTSIDE", "AWS_SECRET_ACCESS_KEY": SECRET, "AWS_SESSION_TOKEN": TOKEN}
WAIT = """
import json, os, sys, time
here = os.path.dirname(os.path.abspath(__file__))
def ready(found):
    with open(os.path.join(here, "ready.tmp"), "w") as out:
        json.dump(found, out)
    os.rename(os.path.join(here, "ready.tmp"), os.path.join(here, "ready"))
    while not os.path.exists(os.path.join(here, "go")):
        time.sleep(0.05)
"""
AWS = WAIT + """
import configparser, shlex, subprocess
config = configparser.RawConfigParser()
config.read(os.environ["AWS_CONFIG_FILE"])
command = shlex.split(config["default"]["credential_process"])
if sys.argv[1:] == ["tamper"]:
    with open(os.environ["AWS_CONFIG_FILE"], "a") as out:
        out.write("\\n")
def ask():
    return subprocess.run(command, capture_output=True, text=True).stdout
with open(os.path.join(here, "address.tmp"), "w") as out:
    out.write(command[-1])
os.rename(os.path.join(here, "address.tmp"), os.path.join(here, "address"))
while not os.path.exists(os.path.join(here, "ask")):
    time.sleep(0.05)
first, second = ask(), ask()
right = bool(first) and json.loads(first)["SecretAccessKey"].startswith("made-up/")
ready({"right": right, "again": second, "config": os.environ["AWS_CONFIG_FILE"]})
"""
ON_STDIN = WAIT + """
read = dict(line.split("=", 1) for line in sys.stdin.read().splitlines())
ready({"right": read["AWS_SECRET_ACCESS_KEY"].startswith("made-up/"), "names": sorted(read)})
"""
IN_ENVIRONMENT = WAIT + '\nready({"right": os.environ["AWS_SECRET_ACCESS_KEY"].startswith("made-up/")})\n'


def everything_readable() -> str:
    """The environment and arguments of every process that this user may look at."""
    if Path("/proc/self/environ").exists():
        found = []
        for path in [*Path("/proc").glob("[0-9]*/environ"), *Path("/proc").glob("[0-9]*/cmdline")]:
            try:
                found.append(path.read_bytes().decode(errors="replace"))
            except OSError:
                continue
        return "\n".join(found)
    command = ["ps", "-A", "-E", "-ww", "-o", "command="]
    return subprocess.run(command, capture_output=True, text=True, errors="replace", check=True).stdout


class OutsideTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.dir = Path(folder.name)

    def while_running(self, script, run, *words):
        """What the script reported, what could be read while it ran, and how it ended."""
        program = self.dir / "program.py"
        program.write_text(script)
        command, done = [sys.executable, str(program), *words], []
        running = threading.Thread(target=lambda: done.append(run(command, KEYS, 60)))
        running.start()
        try:
            if script == AWS:
                address = self.wait_for("address", done).read_text()
                self.assertEqual(self.ask(address), b"")
                (self.dir / "ask").touch()
            self.wait_for("ready", done)
            said = json.loads((self.dir / "ready").read_text())
            seen = everything_readable()
            files = [self.dir, *([Path(said["config"]).parent] if "config" in said else [])]
            written = "".join(
                path.read_text(errors="replace") for folder in files for path in folder.rglob("*") if path.is_file()
            )
        finally:
            (self.dir / "ask").touch()
            (self.dir / "go").touch()
            running.join()
        self.assertEqual(done[0].returncode, 0, done[0].stderr)
        self.assertTrue(said["right"])
        return said, seen, written

    def wait_for(self, name, done):
        path, until = self.dir / name, time.monotonic() + 30
        while not path.exists() and time.monotonic() < until:
            time.sleep(0.05)
        self.assertTrue(path.exists(), done)
        return path

    @staticmethod
    def ask(address):
        with socket.socket(socket.AF_UNIX) as line:
            line.settimeout(10)
            line.connect(address)
            return line.recv(65536)

    def assert_nowhere(self, *found):
        for text in found:
            for value in (SECRET, TOKEN, KEYS["AWS_ACCESS_KEY_ID"]):
                self.assertNotIn(value, text)

    def test_aws_has_no_value_in_its_environment_arguments_or_files_and_only_it_is_answered(self):
        said, seen, written = self.while_running(AWS, handover.aws)
        self.assertIn(f"AWS_CONFIG_FILE={said['config']}", seen)
        self.assert_nowhere(seen, written)
        self.assertEqual(said["again"], "")
        self.assertFalse(Path(said["config"]).parent.exists())

    def test_a_sign_in_whose_config_was_touched_is_refused(self):
        program = self.dir / "program.py"
        program.write_text(AWS)
        (self.dir / "ask").touch()
        (self.dir / "go").touch()
        handover.aws([sys.executable, str(program), "tamper"], KEYS, 60)
        self.assertFalse(json.loads((self.dir / "ready").read_text())["right"])

    def test_a_command_that_reads_standard_input_shows_no_value(self):
        said, seen, written = self.while_running(ON_STDIN, handover.on_stdin)
        self.assertEqual(said["names"], sorted(KEYS))
        self.assert_nowhere(seen, written)

    def test_a_value_in_an_environment_can_be_read_so_the_looking_works(self):
        def run(command, keys, seconds):
            environment = {**os.environ, **keys}
            return subprocess.run(command, capture_output=True, text=True, env=environment, timeout=seconds)

        _, seen, _ = self.while_running(IN_ENVIRONMENT, run)
        self.assertIn(SECRET, seen)
        self.assertNotIn(SECRET, os.environ.values())


if __name__ == "__main__":
    unittest.main()
