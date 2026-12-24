# Profile: software-factory

This kit itself. A ticket on it changes the ticket's own clone, never the
kit's main folder, which the running factory uses.

Repo: git@github.com:asdodd/software-factory.git
Default branch: main
Last checked: 2026-12-23 at commit 3537953

## Test

- Full suite: `python3 -B tests/run.py` (about 1 minute, all it prints is what failed). Run it once before each push,
  either by itself or as a command of the gates, not both. While you work, run only the files you touched:
  `python3 -B tests/run.py test_board test_store`
- One file: `python3 -B -m unittest tests.test_board`. One test: add `-k <part of its name>`
- The board's page in headless Chrome: `node tests/browser/run.mjs` (about 1 minute). Some of them:
  `node tests/browser/run.mjs keys claims`. Run them when `factory/board_page.py` or `factory/board.py` changes,
  and add checks there for what the page now does.
- The browser checks and the tests of the simulator depend on timing. Don't run both at once.

## Lint and format

- Format first: `python3 -B -m factory.format`
- Once per clone: `python3 -m venv state/lint && state/lint/bin/pip install -q ruff==0.16.9 mypy==2.3.1`
- Then: `state/lint/bin/ruff check . && state/lint/bin/mypy`
- They aren't on the PATH. When you review in the ticket's clone, the agent that built it has usually installed them
  there already, so run the second command.

## Branches and merge order

- Target branch: main
- To update a ticket branch, merge `origin/main` into it; don't rebase (the history is merge commits).

## Conventions

- The board's own words: every important word of a button or title starts with a capital, a hot key is shown in a box
  at the right inside its button or text box, a small letter moves or opens something, and Shift and a letter changes
  something. Sorting is plain `S` and `D`, because it changes only the view. Approve, Release Claim and Halt All
  Tickets ask twice.

## Gotchas

- The board's CSS and JavaScript are strings in `factory/board_page.py`. A CSS line there that starts with `#` is
  taken for a comment by the gates, so select by class.
- When a ticket finishes an item of `TODO.md`, check it off (`- [x]`) in the same MR and leave its text. Move one that
  won't be done to "Not planned", and say why. Never delete one.
