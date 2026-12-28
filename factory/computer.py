"""The name this computer goes by in a ticket's ai-on: label. It comes from the computer, so nobody has to set it."""

import re
import socket
import subprocess
import sys
import unicodedata
from pathlib import Path

LONGEST = 40
BOARD = Path("/sys/class/dmi/id")
MADE_BY = ("sys_vendor", "bios_version")
"""What Linux says about the machine. One of them names Amazon on AWS."""
FAR = ("10.255.255.255", 9)
"""Asking for the way there sends nothing, and gives the address this computer would use."""


def as_label(text: str) -> str:
    """Such as alexs-mac-studio for Alex's Mac Studio."""
    plain = unicodedata.normalize("NFKD", re.sub(r"['’]", "", text)).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9.]+", "-", plain)[:LONGEST].strip("-.")


def _mac() -> str:
    """The name in System Settings. The network name is no use: macOS adds a number to it when another has it."""
    try:
        done = subprocess.run(["/usr/sbin/scutil", "--get", "ComputerName"], capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.TimeoutExpired):
        return ""
    return done.stdout


def _on_aws() -> bool:
    for name in MADE_BY:
        try:
            if "amazon" in (BOARD / name).read_text(errors="replace").lower():
                return True
        except OSError:
            continue
    return False


def _address() -> str:
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as line:
        try:
            line.connect(FAR)
        except OSError:
            return ""
        return str(line.getsockname()[0])


def name() -> str:
    """A Mac's own name, the private IP address on AWS, and the host name anywhere else."""
    found = _mac() if sys.platform == "darwin" else _address() if _on_aws() else ""
    return as_label(found) or as_label(socket.gethostname().split(".")[0])
