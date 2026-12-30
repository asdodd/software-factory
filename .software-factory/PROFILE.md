# Profile: software-factory

This kit itself. A ticket on it changes the ticket's own clone, never the
kit's main folder, which the running factory uses.

Repo: git@github.com:asdodd/software-factory.git
Default branch: main
Last checked: 2026-12-23 at commit 3537953

## Test

- Full suite: `python3 -B tests/run.py` (about 1 minute alone and up to 3 while other agents work, all it
  prints is what failed). That can pass a tool call's default limit of 2 minutes, so give the call 10 minutes or start
  it in the background. Start it in the background when the computer is busy. Run it once before each push,
  either by itself or as a command of the gates, not both. A failing part prints all it said, thousands of lines
  for the simulator, which buries the other failures: send the output to a file in `tickets/<KEY>/`, never in
  `worktrees/<KEY>/` (the review reports it), and read the names first with `grep -E '^FAILED|^Ran' <file>`.
  While you work, run only the files you touched: `python3 -B tests/run.py test_board test_store`
- One file: `python3 -B -m unittest tests.test_board`. One test: add `-k <part of its name>`
- The board's page in headless Chrome: `node tests/browser/run.mjs` (about 1 minute). Some of them:
  `node tests/browser/run.mjs keys claims`. Run them when `factory/board_page.py` or `factory/board.py` changes,
  and add checks there for what the page now does. On a busy computer the full run can pass 10 minutes and
  `recurring` can fail by itself, so start it in the background, not chained after the unit suite.
  `extra/planning`, `extra/start`, `extra/environment_editor` and `finished` can too: rerun a failed one by name
  before looking for a cause. Don't pipe a browser check into a filter, which shows nothing while it hangs.
- After changing a button or a title, in a `tab_*.py` or `extra_*.py` too, run `node tests/browser/run.mjs pages`:
  CI runs no browser check.
- CI runs in UTC. Run a test that formats a date or a time with `TZ=UTC` too.
- A new or removed `tab_*.py` or `extra_*.py` changes the sidebar or the Pick Features list: run
  `node tests/browser/run.mjs pick_features sidebar` too.
- A `tab_*.py` or `extra_*.py` script that adds to the header or sidebar can break `board`, which allows no
  drop-down in the header: run `node tests/browser/run.mjs board` too.
- The browser checks and the tests of the simulator depend on timing. Don't run both at once.
- Screenshots of the simulator's page: a script outside the clone that imports `drive` from
  `tests/browser/page.mjs`, starts `["factory.board_sim", "--port", "0", "--limits", "requests"]`, and calls
  `shot(name)`. Run it with `SHOTS=<folder> node <script>`. The folder has to
  exist already, for `tests/browser/run.mjs` too. Make it new and empty inside the ticket's folder, such as
  `tickets/<KEY>/shots`. The guard scans a folder a command names: a temporary one, or one with other files in it,
  got commands sandboxed until Chrome or the tests hung. So name no temporary folder in a command that runs checks,
  and write the script with the Write tool.
- Headless Chrome follows the computer's theme, so two plain screenshots can both be dark. Before each one, set the
  theme: `send("Emulation.setEmulatedMedia", {features: [{name: "prefers-color-scheme", value: "light"}]})`, then
  the same with `dark`.

## Lint and format

- Format first: `python3 -B -m factory.format`
- Ruff and mypy are not on PATH; don't look for them there. When building, from the clone's root,
  this installs them the first time and runs them (a review runs no lint):
  `[ -x state/lint/bin/mypy ] || { python3 -m venv state/lint && state/lint/bin/pip install -q ruff==0.16.9 mypy==2.3.1; }; state/lint/bin/ruff check . && state/lint/bin/mypy`
- Run it before every push, a fix after CI or a conflict too: `gates` runs no lint, and `factory.format` doesn't sort
  imports.

## Required MR sections

- `What changed`
- `Flow Diagram`
- `Why`
- `Acceptance criteria`
- `Blast radius`
- `How verified`
- `Architecture diff`

## Branches and merge order

- Target branch: main
- To update a ticket branch, merge `origin/main` into it; don't rebase (the history is merge commits).

## Conventions

- The board's own words: every important word of a button or title starts with a capital, a hot key is shown in a box
  at the right inside its button or text box, a small letter moves or opens something, and Shift and a letter changes
  something. Sorting is plain `S` and `D`, because it changes only the view. Approve, Release Claim and Halt All
  Tickets ask twice.
- In a button only `to`, `the`, `an` and `&` stay lowercase (`tests/browser/pages.mjs`). Before picking a hot key,
  read the ones taken (`git grep 'data-hot=' factory`, and each tab's `keys`). `G` stays unused.

## Gotchas

- A review or a kit MR may run `gates` from the branch under review, so whatever a check trusts has to be read at the
  target ref, never from the files beside the running code. Don't tell the kit apart from another repo by a file it
  has (software-factory-162, two review rounds).
- A browser check that passes alone and fails beside the suite is often one of these: the setup popup opens after
  10 s and takes the keys (`box('warning').showModal = () => {}`), a click lands on a button that is still disabled,
  or a state is waited for after "Halt All", when the interrupted tickets sit in retry.
- The `board`, `keys` and `pages` browser checks count every `<article>` in the document as a ticket card. One that is
  in the page when it loads breaks them at "cards appear", so use a `div` there.
- The board's CSS and JavaScript are strings in `factory/board_page.py`, `tab_*.py` and `extra_*.py`. A CSS line
  there that starts with `#` is taken for a comment by the gates, so select by class, or write `dialog#name`.
- A browser check's `window` globals must not take a name that the page's script declares, such as `cards`: the page's
  one wins, and the check fails with `is not a function`.
- Work left for later is in `.software-factory/TODO/`, written with `python3 -B -m factory.todo add`. Delete a section
  when you finish it, and the file with its last one. What we decide against goes in
  `.software-factory/NOT_PLANNED.md` with the reason; don't propose those again. From a ticket's clone,
  `factory.todo add` also needs `--config <the factory's factory.toml>`.
- A test of code that writes settings removes `FACTORY_RUN` from `os.environ`: an agent's run sets it, which makes
  the write do nothing or be refused, and CI doesn't.
- Don't await a new request in the board page's `refresh()`: `call()` waits for it while `once()` holds the form, so
  a quick second click is dropped.
- A rule for every agent covers every place that starts an agent program, not only `factory/agent.py`:
  `factory/catalog.py`, attach and replay start them too.
- A ticket added to `CASES` in `factory/board_sim.py` changes the card counts that `tests/browser/board.mjs` and
  `keys.mjs` expect, and one the factory holds also takes a claim slot (`MAX_TICKETS`). Update them in the same change.
- `tests/browser/keys.mjs` expects the number of entries in the `?` list (`HOT_KEYS`). Update it when you add one.
- In the screenshots of a changed page, check: outlines are whole on all
  four sides (a box that scrolls clips them); labels, check boxes and fields share a left edge; things on one line
  are level and don't wrap.
- The `comments` gate accepts a why-comment only with a link to an ADR or a ticket, such as `ADR-12`, `ABC-123`,
  `#142` or `software-factory-142`. Without one, put the reason in a docstring or the commit message. New `#` lines
  in the example `.toml` files are rejected too, so write an example as a setting, not a comment. So is a `#`
  inside a line of a Python docstring.
- `test_kit` fails when modules in `factory/` import each other in a circle. Run `python3 -B tests/run.py test_kit`
  after adding a module or an import between them.
- A path under the state or control folder, a lock file's too, is built only in `factory/store.py`. `test_store`
  fails otherwise, so run it after adding one.
- `factory.format` can put back a blank line you deleted, such as one under a `class` line. After it runs, read
  `git diff` before you report a layout fix as made.
- The guard refuses a shell command that names its own files or the agent settings beside a redirect, `rm` or `cp`,
  even for a file in your clone. Write and change such text with the Write and Edit tools.
- CI (`.github/workflows/ci.yml`) installs no poppler, markitdown, soffice or tesseract. There the guard refuses a PDF,
  Outlook or image file as unchecked whatever its rules say, so a test of those rules proves nothing unless it puts
  stand-ins on `PATH` (`stand_in_for_missing_tools` in `tests/test_check.py`; software-factory-225, one review round).
- Never copy a file of the guard out of the kit, such as to `/tmp` to compare versions: the guard blocks every
  command that names the copy, `rm` too. To run new tests against the target's version, export it (`implement`,
  "Before reporting done") and copy only the tests in.
- The guard also refuses a command that reaches a very large folder. Keep scratch scripts and downloads in their own
  `mktemp -d` folder and name it in full, never `cd /tmp`. It refused a heredoc whose script text held a `~`, naming
  a folder under the home folder: write such a script with the Write tool.
- A setup test that leaves out a tool's `url` runs the settings check against the real service. Stub
  `factory.check.find` in it.
- The check of the settings and the factory's start ask each repo's git server, and a fake service is none. A test of
  either stubs it: `mock.patch.object(git_access, "problems", return_value=[])`.
