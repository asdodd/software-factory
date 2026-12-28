"""Task Ideas: on Recurring Tasks. Pick one to open Add Task already filled in."""

import json
from html import escape

from factory.board_tab import OTHER_PAGES, Extra

DAILY = {"kind": "every", "n": 1, "unit": "days"}
WEEKLY = {"kind": "every", "n": 1, "unit": "weeks"}
MONTHLY = {"kind": "every", "n": 4, "unit": "weeks"}
OPS = "Check Operations"
IDEAS = (
    (
        OPS,
        (
            "Read what the checks of the running environments found, in the file this run was given. Without one,"
            " answer []. For each problem in it, and for a number that has crept up, look in these repos and in the"
            " commits of the last weeks for what may cause it: a deployment, a query, a leak, a limit that is set too"
            " low. Suggest a fix in code or configuration for each cause you can show, the one that hurts people most"
            " first, with the check, when it began, the lines you suspect, and how to tell that it is fixed. One"
            " suggestion for problems with the same cause. If you can't show a cause, suggest what to log or measure so"
            " that the next look can."
        ),
        DAILY,
    ),
    (
        "Track Flaky Tests",
        (
            "Find tests that can fail by chance. In the commits of the last weeks, look for tests that were rerun, "
            "retried, skipped, given more time or called flaky. In the tests, look for fixed sleeps, real clocks, "
            "random values without a seed, network calls, shared files or ports, and tests that need an order. Read "
            "the to-dos in .software-factory/TODO/ about them too. Suggest one fix for each test, the one that has "
            "failed most first, with its name, the cause and the proof. Fix the cause: a longer wait, a retry or a "
            "skip is no fix."
        ),
        WEEKLY,
    ),
    (
        "Weekly Maintenance",
        (
            "Find the small upkeep that pays off soonest, in the files that the commits of the last weeks changed "
            "most: a function that has grown too long, logic that is written twice, a misleading name, a deprecated "
            "call, a TODO comment that can be done now. Suggest one small refactor for each, that changes no behaviour"
            " and that the tests there now would catch if it did."
        ),
        WEEKLY,
    ),
    (
        "Find CI Fixes",
        (
            "Read the CI files and the scripts they run. Find steps that can fail without failing the job, checks that"
            " never run on an MR, actions or images without a pinned version, work done twice, caches that miss, and "
            "jobs with no time limit. In the commits of the last weeks, find what kept breaking CI. You can't see "
            "CI's own results, so say what the files show. Suggest a fix for each, the one that costs people the most"
            " first."
        ),
        WEEKLY,
    ),
    (
        "Remove Redundant Tests",
        (
            "Find tests that prove nothing: no assertion, an assertion that is always true, one that only repeats the "
            "code or checks a mock, or one that would still pass with the code it tests removed. Find tests that check"
            " the same thing as another one. For each, suggest to fix it if the behaviour matters, or else to remove "
            "it, and name the test that still covers that behaviour."
        ),
        MONTHLY,
    ),
    (
        "Improve the Architecture",
        (
            "Follow steps 1 and 2 of .claude/skills/improve-codebase-architecture/SKILL.md. Suggest the candidates it"
            " would rate Strong, each as one ticket: the files, what makes them hard to change or test now, what would"
            " change, and which tests would get simpler."
        ),
        MONTHLY,
    ),
    (
        "Find Hidden Errors",
        (
            "Find errors that nobody would hear about: exceptions that are caught and dropped, exit codes that are "
            "ignored, calls with no time limit, and messages that don't say what to do. Suggest a fix for each that "
            "could hide a real problem from a person, with how it would happen."
        ),
        MONTHLY,
    ),
    (
        "Harden the Codebase",
        (
            "Find where unexpected input would crash the code or make it do the wrong thing. Start where data comes in:"
            " arguments, forms, files, settings, environment variables, and answers from other services and programs."
            " For each, try empty, missing, very long, wrong type, wrong encoding, damaged, out of range, repeated and"
            " out of order. Check what goes out too: a file half written when it stops, a result that can be empty or"
            " wrong with nobody told, and output that the next step can't read. Suggest a fix for each that can really"
            " happen, the likeliest and most harmful first, with the exact input, what happens now, what should happen,"
            " and a test that sends that input. Check input once, where it comes in, with an error that says what to"
            " do. Catching every error to keep going is no fix."
        ),
        WEEKLY,
    ),
    (
        "Keep the Profile True",
        (
            "Compare the repo's profile, AGENTS.md and CLAUDE.md with the code, the build files and CI: commands, "
            "paths, versions, branches and rules. Suggest a fix for each line that is wrong today, and for a command "
            "that agents need and that is missing."
        ),
        MONTHLY,
    ),
    (
        "Look Back Over Recent Work",
        (
            "Run the batch retro in .claude/skills/retro/SKILL.md, as it says for a recurring task. Read "
            "state/corrections.tsv and the files in tickets/, and in each repo the commits of the last weeks and "
            ".software-factory/TODO/. Suggest a check or a rule for a mistake or correction that came up more than "
            "once, and shorter text for rules, skill steps and profile notes that no recent run needed or that say "
            "the same twice. Name the tickets or commits that show it."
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
        "Find Missing Tests",
        (
            "Find behaviour that breaks something for a person when it is wrong and that no test covers. Start with"
            " what the commits of the last weeks fixed. Suggest the tests worth writing, and what each would have"
            " caught."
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
    area=OTHER_PAGES,
    page="recurring",
    keys={"recurring": {"T": "Shows task ideas"}},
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
