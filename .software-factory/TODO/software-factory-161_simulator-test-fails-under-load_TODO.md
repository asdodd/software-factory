# To-dos: Simulator test fails under load

- Ticket: [software-factory-161: Simulator test fails under load](https://github.com/asdodd/software-factory/issues/161)
- Repos: [software-factory](https://github.com/asdodd/software-factory)
- MR: [ai/software-factory-161](https://github.com/asdodd/software-factory/pulls?q=is%3Apr+head%3Aai%2Fsoftware-factory-161)
- Written: 2026-12-24

## A simulator test fails under load

**What to do:** Make `test_a_reply_and_a_merge_take_a_ticket_to_the_end` pass when the computer is busy.

**Why it matters:** It failed once in a review's full run, with "never saw both ready to merge", and passed alone. A test that fails by chance costs a second run.

**Why not in the ticket:** It turned up in the review, outside the ticket's change, and was seen only once.

**Where:** tests/test_board_sim.py

**Done when:** The test passes while a second full run of the suite is going.

**Kind:** bug
