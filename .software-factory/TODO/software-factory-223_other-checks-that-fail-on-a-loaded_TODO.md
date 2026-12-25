# To-dos: Other checks that fail on a loaded computer

- Ticket: [software-factory-223: Other checks that fail on a loaded computer](https://github.com/asdodd/software-factory/issues/223)
- Repos: [software-factory](https://github.com/asdodd/software-factory)
- MR: [ai/software-factory-223](https://github.com/asdodd/software-factory/pulls?q=is%3Apr+head%3Aai%2Fsoftware-factory-223)
- Written: 2026-12-25

## A runner thread outlives its test folder

**What to do:** Make the test that runs `Runner.forever` in a thread stop it before the temporary folder goes. `Turn.__exit__` in factory/turns.py then fails on `state/slots/freed`.

**Why it matters:** One full test run failed on it, with 1 of 72 parts, and the next runs passed.

**Why not in the ticket:** It is outside the ticket's two checks and was seen once.

**Where:** factory/turns.py, factory/agent.py, the tests of the runner

**Done when:** The runner's thread has ended before its folder is removed.

**Kind:** bug

## Browser checks time out under load

**What to do:** Find why groups of `node tests/browser/run.mjs` (settings, repo import, recurring tasks) fail or pass the 90 second limit when the load is 30 or more.

**Why it matters:** A full browser run failed this way twice, and each group passed alone.

**Why not in the ticket:** The ticket covers only the `keys` check and one simulator test.

**Where:** tests/browser/run.mjs, tests/browser/page.mjs, tests/browser/extra/settings.mjs, tests/browser/recurring.mjs

**Done when:** A full browser run passes while the test suite is going.

**Kind:** bug
