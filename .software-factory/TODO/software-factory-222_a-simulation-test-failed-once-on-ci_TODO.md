# To-dos: A simulation test failed once on CI

- Ticket: [software-factory-222: A simulation test failed once on CI](https://github.com/asdodd/software-factory/issues/222)
- Repos: [software-factory](https://github.com/asdodd/software-factory)
- MR: [ai/software-factory-222](https://github.com/asdodd/software-factory/pulls?q=is%3Apr+head%3Aai%2Fsoftware-factory-222)
- Written: 2026-12-25

## Find why a run that ends early was not continued

**What to do:** `test_a_run_that_ends_early_is_continued` got the calls `['']` and not `['', 'build']` once, on CI with Python 3.11, and passed on the rerun. Find the cause and fix it.

**Why it matters:** A test that fails by chance stops an MR for no fault of its own, and may point at a run that is not continued.

**Why not in the ticket:** The ticket changed a task idea and a skill, not the runner or this test.

**Where:** tests/test_simulation.py, HappyPathTest

**Done when:** The cause is named and the test passes on a loaded computer.

**Kind:** bug
