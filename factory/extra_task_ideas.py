"""Task Ideas, on Recurring Tasks: tasks worth repeating, each of which opens Add Task filled in."""

import json
from html import escape

from factory.board_tab import Extra

WEEKLY = {"kind": "every", "n": 1, "unit": "weeks"}
MONTHLY = {"kind": "every", "n": 4, "unit": "weeks"}
IDEAS = (
    (
        "Look Back Over Merged Work",
        (
            "Read the commits and MR descriptions merged since last week, and the files in .software-factory/TODO/. "
            "Find what keeps coming back: the same kind of mistake, the same correction, the same slow step. Suggest a "
            "check, a rule or a script that would stop it, and name the commits that show it. Suggest nothing for what "
            "happened once."
        ),
        WEEKLY,
    ),
    (
        "Work Off To-Dos",
        (
            "Read the files in .software-factory/TODO/. Pick the ones that are still true, small, and clear about when "
            "they are done. Suggest one ticket for each, the most useful first."
        ),
        WEEKLY,
    ),
    (
        "Find Tests That Prove Little",
        (
            "Find behaviour that breaks something for a person when it is wrong and that no test covers, and tests that"
            " would still pass with the code they test removed. Suggest the tests worth writing or fixing."
        ),
        MONTHLY,
    ),
    (
        "Find Code Nobody Uses",
        (
            "Find functions, settings, files and dependencies that nothing uses any more. Search for each name in the "
            "whole repo, with its tests, scripts and docs, before you suggest removing it, and say where you looked."
        ),
        MONTHLY,
    ),
    (
        "Check the Docs Against the Code",
        (
            "Follow the README and the docs step by step against the code: commands, options, paths and examples."
            " Suggest a fix for each that is wrong today. Leave the style alone."
        ),
        MONTHLY,
    ),
    (
        "Make Slow Things Faster",
        (
            "Find the slowest steps that people wait for: tests, builds, start-up, pages. Use what the repo already "
            "measures. Suggest the changes that save the most time for the least code, with how to measure each."
        ),
        MONTHLY,
    ),
    (
        "Find Security Mistakes",
        (
            "Look for secrets in the code, input that reaches a command, a path or a query unchecked, and permissions "
            "wider than needed. Suggest a fix for each that is real, with the way it could go wrong."
        ),
        MONTHLY,
    ),
    (
        "Simplify One Thing",
        (
            "Find the one place where the code is harder than what it does: two ways to do the same thing, a layer that"
            " only passes on, a rule written twice. Suggest the smallest change that removes it and changes no"
            " behaviour."
        ),
        WEEKLY,
    ),
)


def _idea(name: str, ask: str, schedule: dict) -> str:
    given = escape(json.dumps({"name": name, "ask": ask, **schedule}))
    return f'<li><button type="button" data-idea="{given}">{escape(name)}</button><p>{escape(ask)}</p></li>'


EXTRA = Extra(
    keys={"T": "Task Ideas, on Recurring Tasks"},
    style="""
#ideas { width: min(760px, 94vw); }
#ideas ul { display: grid; gap: 14px; margin: 0; padding: 0; list-style: none; }
#ideas li p { margin: 4px 0 0; color: var(--dim); font-size: 13px; }
#recurring .bar .ideas { margin-left: auto; }
#recurring .bar .ideas + .when { margin-left: 0; }
""",
    dialogs=(
        '<dialog id="ideas" class="small" tabindex="-1"><div class="bar"><h2>Task Ideas</h2><button type="button"'
        ' data-close data-hot="X" class="x" aria-label="Close" title="Close">&times;</button></div><div'
        f' class="page"><ul>{"".join(_idea(*idea) for idea in IDEAS)}</ul></div></dialog>'
    ),
    script="""
const box = document.querySelector("#ideas"), form = document.querySelector("#task form");
const add = recurring.querySelector("[data-add]");
const open = make("button", {type: "button", className: "ideas", textContent: "Task Ideas"});
addHot(open, "T");
add.before(open);
open.addEventListener("click", () => popUp(box));
box.addEventListener("cancel", (event) => event.preventDefault());
box.addEventListener("click", (event) => {
  const given = event.target.dataset.idea;
  if (!given) return;
  box.close();
  add.click();
  for (const [name, value] of Object.entries(JSON.parse(given))) form.elements[name].value = value;
  form.elements.ask.focus();
});
""",
)
