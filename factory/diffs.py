"""What a ticket's agent committed, read from the ticket's own clones."""

import re
import subprocess
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path

from factory.board_tab import Source
from factory.mirror import git


@dataclass
class File:
    name: str
    note: str = ""
    lines: list[str] = field(default_factory=list)

    def count(self, sign: str) -> int:
        return sum(line.startswith(sign) for line in self.lines)


def files(text: str) -> Iterator[File]:
    for part in re.split(r"^diff --git ", text, flags=re.M)[1:]:
        head, at, body = part.partition("\n@@")
        named = re.search(r"^(?:\+\+\+ b/|rename to )(.+)$", head, re.M) or re.search(r"^--- a/(.+)$", head, re.M)
        name = named[1].rstrip("\t") if named else head.partition("\n")[0].rpartition(" b/")[2]
        note = next(
            (
                word
                for mark, word in (("new file", "new"), ("deleted", "deleted"), ("rename from", "moved"))
                if mark in head
            ),
            "",
        )
        yield File(name, "binary" if "\nBinary files" in head else note, ("@@" + body).splitlines() if at else [])


def diff(clone: Path) -> str | None:
    """The branch's own commits. The clone is its agent's, so none of its settings may run a program here."""
    try:
        for base in ("origin/HEAD", "origin/main", "origin/master"):
            done = git(
                "-C", clone, "-c", "core.fsmonitor=false", "diff", "--no-ext-diff", "--no-textconv", "--no-color", "-M",
                f"{base}...HEAD", "--",
            )  # fmt: skip
            if done.returncode == 0:
                return done.stdout
    except (OSError, subprocess.SubprocessError):
        pass
    return None


def clones(source: Source, key: str) -> list[Path]:
    folder = source.tickets.absolute().parent / "worktrees" / key
    return [one for one in sorted(folder.iterdir()) if (one / ".git").is_dir()] if key and folder.is_dir() else []
