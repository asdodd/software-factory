# To-dos: Accept a GitHub ticket number in a why-comment

- Ticket: [software-factory-232: Accept a GitHub ticket number in a why-comment](https://github.com/asdodd/software-factory/issues/232)
- Repos: [software-factory](https://github.com/asdodd/software-factory)
- MR: [ai/software-factory-232](https://github.com/asdodd/software-factory/pulls?q=is%3Apr+head%3Aai%2Fsoftware-factory-232)
- Written: 2026-12-25

## The simulator's every-state test can miss the retry card

**What to do:** Make `test_its_tickets_reach_every_state_the_board_can_show` pass when the computer is busy.

**Why it matters:** One full run failed on it with "never saw {'retry'}", and the next runs passed. A test that fails by chance costs a second run.

**Why not in the ticket:** It is outside the ticket's change and was seen only once.

**Where:** tests/test_board_sim.py, factory/board_sim.py

**Done when:** The test passes while a second full run of the suite is going.

**Kind:** bug
