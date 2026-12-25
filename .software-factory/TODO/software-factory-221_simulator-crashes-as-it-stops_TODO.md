# To-dos: Simulator crashes as it stops

- Ticket: [software-factory-221: Simulator crashes as it stops](https://github.com/asdodd/software-factory/issues/221)
- Repos: [software-factory](https://github.com/asdodd/software-factory)
- MR: [ai/software-factory-221](https://github.com/asdodd/software-factory/pulls?q=is%3Apr+head%3Aai%2Fsoftware-factory-221)
- Written: 2026-12-25

## The simulator can crash while it stops

**What to do:** Make the simulator stop cleanly while its watch thread is still running or writing.

**Why it matters:** A full test run failed with Fatal Python error: _enter_buffered_busy, could not acquire lock for stderr at interpreter shutdown, in thread (watch), and the gates had to run again.

**Why not in the ticket:** It is outside the ticket's change. It was seen once, and six reruns of tests/test_board_sim.py passed.

**Where:** factory/board.py (the thread started on setup.watch), factory/board_sim.py, tests/test_board_sim.py

**Done when:** A stop while the watch thread writes leaves exit code 0, with a test that shows it.

**Kind:** bug
