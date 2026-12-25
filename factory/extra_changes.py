"""View Changes, in a ticket's full context: what its agent committed, read from the ticket's own clones."""

import re
import subprocess
from collections.abc import Iterator
from dataclasses import dataclass, field
from html import escape
from pathlib import Path

from factory.board_tab import Extra, Source
from factory.mirror import git

FILE_LINES = 600
SHOWN_LINES = 6000
OPEN_FILES = 5
KINDS = {"+": "add", "-": "del", "@": "at", "\\": "at"}


@dataclass
class File:
    name: str
    note: str = ""
    lines: list[str] = field(default_factory=list)

    def count(self, sign: str) -> int:
        return sum(line.startswith(sign) for line in self.lines)


def _files(diff: str) -> Iterator[File]:
    for part in re.split(r"^diff --git ", diff, flags=re.M)[1:]:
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


def _diff(clone: Path) -> str | None:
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


def _file(file: File, is_open: bool) -> str:
    lines = "".join(
        f'<span class="{KINDS.get(line[:1], "")}">{escape(line)}\n</span>' for line in file.lines[:FILE_LINES]
    )
    more = len(file.lines) - FILE_LINES
    left = f'<p class="note">{more} more lines, in the MR</p>' if more > 0 else ""
    note = f" <i>{file.note}</i>" if file.note else ""
    return (
        f"<details{' open' if is_open else ''}><summary><code>{escape(file.name)}</code>{note}<b>+{file.count('+')}"
        f" &minus;{file.count('-')}</b></summary>{f'<pre>{lines}</pre>' if lines else ''}{left}</details>"
    )


def _repo(clone: Path) -> str:
    diff = _diff(clone)
    if diff is None:
        return f"<h3>{escape(clone.name)}</h3><p>Its changes can't be read.</p>"
    files = list(_files(diff))
    if not files:
        return f"<h3>{escape(clone.name)}</h3><p>Nothing is committed yet.</p>"
    added, gone = (sum(file.count(sign) for file in files) for sign in "+-")
    shown, room = "", SHOWN_LINES
    for n, file in enumerate(files):
        room -= min(len(file.lines), FILE_LINES)
        if room < 0:
            shown += f'<p class="note">{len(files) - n} more files, in the MR</p>'
            break
        shown += _file(file, n < OPEN_FILES)
    counted = f"{len(files)} file{'s' if len(files) > 1 else ''}, +{added} &minus;{gone}"
    return f"<h3>{escape(clone.name)} <span>{counted}</span></h3>{shown}"


def _changes(source: Source, now: float) -> str:
    folder = source.tickets.absolute().parent / "worktrees" / source.key
    clones = (
        [one for one in sorted(folder.iterdir()) if (one / ".git").is_dir()] if source.key and folder.is_dir() else []
    )
    return "".join(map(_repo, clones)) or "<p>It has no clone on this computer, so look at the MR.</p>"


EXTRA = Extra(
    views={"changes": _changes},
    keys={"D": "View Changes, in a ticket's full context"},
    style="""
#changes { width: max(75vw, min(760px, 100vw)); }
#changes h3 { margin: 4px 0 10px; font-size: 15px; }
#changes h3 span { margin-left: 8px; color: var(--dim); font-size: 13px; font-weight: normal; }
#changes h3 ~ h3 { margin-top: 24px; }
#changes details { margin-bottom: 8px; border: 1px solid var(--line); border-radius: 6px; }
#changes summary { display: flex; gap: 8px; padding: 8px 12px; cursor: pointer; }
#changes summary code { min-width: 0; overflow-wrap: anywhere; font: 13px ui-monospace, monospace; }
#changes summary i { color: var(--dim); font-size: 13px; font-style: normal; }
#changes summary b { margin-left: auto; color: var(--dim); font-size: 13px; font-weight: normal; white-space: nowrap; }
#changes pre { margin: 0; padding: 6px 0; overflow-x: auto; background: var(--bg); border-radius: 0 0 6px 6px;
  font: 12px/1.5 ui-monospace, monospace; }
#changes pre span { display: block; width: max-content; min-width: 100%; padding: 0 12px; box-sizing: border-box; }
#changes .add { background: rgb(46 160 67 / .18); }
#changes .del { background: rgb(248 81 73 / .16); }
#changes .at { color: var(--dim); }
#changes .note { margin: 0; padding: 8px 12px; color: var(--dim); font-size: 13px; }
#context .bar .see { margin-left: auto; white-space: nowrap; }
""",
    dialogs="""
<dialog id="changes" class="drawer" tabindex="-1"><div class="bar"><h2></h2>
<button type="button" data-close data-hot="X" class="x" aria-label="Close" title="Close">&times;</button></div>
<div class="page"></div></dialog>
""",
    script="""
{
  const box = document.querySelector("#changes"), page = box.querySelector(".page");
  const see = make("button", {type: "button", className: "see", textContent: "View Changes"});
  addHot(see, "D");
  context.querySelector(".bar .x").before(see);
  see.addEventListener("click", async () => {
    const key = context.dataset.key;
    box.querySelector("h2").textContent = `${key}: Changes`;
    page.textContent = "Loading...";
    popUp(box);
    page.innerHTML = await look(`changes/${key}`) ?? "The board has stopped.";
    page.scrollTop = 0;
  });
}
""",
)
