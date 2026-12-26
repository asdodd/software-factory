"""View Changes, in a ticket's full context: what its agent committed, read from the ticket's own clones."""

from html import escape
from pathlib import Path

from factory.board_tab import FULL_CONTEXT, IN_A_TICKET, Extra, Source
from factory.diffs import File, clones, diff, files

FILE_LINES = 600
SHOWN_LINES = 6000
OPEN_FILES = 5
KINDS = {"+": "add", "-": "del", "@": "at", "\\": "at"}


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
    text = diff(clone)
    if text is None:
        return f"<h3>{escape(clone.name)}</h3><p>Its changes can't be read.</p>"
    found = list(files(text))
    if not found:
        return f"<h3>{escape(clone.name)}</h3><p>Nothing is committed yet.</p>"
    added, gone = (sum(file.count(sign) for file in found) for sign in "+-")
    shown, room = "", SHOWN_LINES
    for n, file in enumerate(found):
        room -= min(len(file.lines), FILE_LINES)
        if room < 0:
            shown += f'<p class="note">{len(found) - n} more files, in the MR</p>'
            break
        shown += _file(file, n < OPEN_FILES)
    counted = f"{len(found)} file{'s' if len(found) > 1 else ''}, +{added} &minus;{gone}"
    return f"<h3>{escape(clone.name)} <span>{counted}</span></h3>{shown}"


def _changes(source: Source, now: float) -> str:
    return (
        "".join(map(_repo, clones(source, source.key))) or "<p>It has no clone on this computer, so look at the MR.</p>"
    )


EXTRA = Extra(
    area=FULL_CONTEXT,
    views={"changes": _changes},
    keys={IN_A_TICKET: {"D": "View Changes"}},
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
