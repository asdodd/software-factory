import socket
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from factory import computer
from factory.new_ticket import COMPUTER


class ComputerTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.board = Path(folder.name)
        for patch in (
            mock.patch.object(computer, "BOARD", self.board),
            mock.patch.object(socket, "gethostname", lambda: "Build-Box.lan"),
        ):
            patch.start()
            self.addCleanup(patch.stop)

    def named(self, platform, said="", address="10.0.1.25"):
        done = subprocess.CompletedProcess([], 0, said)
        with (
            mock.patch.object(computer.sys, "platform", platform),
            mock.patch.object(computer.subprocess, "run", return_value=done),
            mock.patch.object(computer, "_address", lambda: address),
        ):
            return computer.name()

    def test_a_mac_goes_by_its_own_name(self):
        for said, name in (
            ("Alex’s Mac Studio\n", "alexs-mac-studio"),
            ("Büro_Mac (2)", "buro-mac-2"),
            ("書斎", "build-box"),
            ("", "build-box"),
            ("a" * 39 + " long", "a" * 39),
        ):
            with self.subTest(said):
                self.assertEqual(self.named("darwin", said), name)
                self.assertRegex(name, COMPUTER)

    def test_an_aws_computer_goes_by_its_address(self):
        for file, said in (("sys_vendor", "Amazon EC2\n"), ("bios_version", "4.11.amazon\n")):
            with self.subTest(file):
                (self.board / file).write_text(said)
                self.assertEqual(self.named("linux"), "10.0.1.25")
                self.assertEqual(self.named("linux", address=""), "build-box")
                (self.board / file).unlink()

    def test_any_other_computer_goes_by_its_host_name(self):
        (self.board / "sys_vendor").write_text("Dell Inc.\n")
        self.assertEqual(self.named("linux"), "build-box")
