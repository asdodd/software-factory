# To-dos: Tests that hang, hide errors or flake

- Ticket: none
- Repos: [software-factory](https://github.com/asdodd/software-factory)
- MR: [ai/recur-lessons-fd6f97](https://github.com/asdodd/software-factory/pulls?q=is%3Apr+head%3Aai%2Frecur-lessons-fd6f97)
- Written: 2026-12-30

## The test runner hides an import error

**What to do:** When a test module fails to load, have tests/run.py print its name and the error.

**Why it matters:** A circular import gave only "'_FailedTest' object is not iterable", and took three requests to find (software-factory-384).

**Why not in the ticket:** The daily lessons run changes no code or tests.

**Where:** tests/run.py, parts()

**Done when:** A module that can't be imported is named, with its error.

**Kind:** bug

## A simulator test can hang for ever

**What to do:** Bound the loop in test_the_simulator_goes_on_after_any_error so it fails instead, for example with a thread and a join timeout.

**Why it matters:** When _loop raised before tick, the suite hung 17 minutes inside gates with no output (software-factory-397).

**Why not in the ticket:** The daily lessons run changes no code or tests.

**Where:** tests/test_board_sim.py

**Done when:** A _loop that fails before tick fails the test within seconds.

**Kind:** bug

## Checks that fail under load

**What to do:** Make test_a_ticket_made_on_the_board_gets_its_mr, the planning check "Space marks tickets to plan together", and the extra/environment_editor, extra/start and finished browser checks wait for the state they need.

**Why it matters:** Each cost reruns of several minutes (software-factory-379, 383, 401, 402).

**Why not in the ticket:** The daily lessons run changes no code or tests.

**Where:** tests/test_board_sim.py, tests/browser/extra/, tests/browser/finished.mjs

**Done when:** They pass in full runs on a loaded computer.

**Kind:** bug

## A page script that doesn't parse is found late

**What to do:** Check that the board page's script parses, for example with node --check in tests/browser/run.mjs before the checks, or in CI.

**Why it matters:** A merge left two functions of one name, 49 of 50 browser checks failed, and unit tests, lint and gates saw nothing (software-factory-385).

**Why not in the ticket:** The daily lessons run changes no code or tests.

**Where:** tests/browser/run.mjs, factory/board_page.py

**Done when:** Such a script fails one check that names the error.

**Kind:** check
