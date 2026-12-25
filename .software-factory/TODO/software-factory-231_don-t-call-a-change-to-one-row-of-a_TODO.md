# To-dos: Don't call a change to one row of a table big

- Ticket: [software-factory-231: Don't call a change to one row of a table big](https://github.com/asdodd/software-factory/issues/231)
- Repos: [software-factory](https://github.com/asdodd/software-factory)
- MR: [ai/software-factory-231](https://github.com/asdodd/software-factory/pulls?q=is%3Apr+head%3Aai%2Fsoftware-factory-231)
- Written: 2026-12-25

## The subcontractor's branch test can time out

**What to do:** Make `test_a_subcontractors_branch_moves_to_the_mrs_when_one_is_opened` pass when the computer is busy.

**Why it matters:** It failed once in a full run under gates, with "never saw two repos, one MR with CI running and one branch", and passed on the next run. A test that fails by chance costs a second run.

**Why not in the ticket:** It is outside the ticket's change and was seen only once.

**Where:** tests/test_board_sim.py

**Done when:** The test passes while a second full run of the suite is going.

**Kind:** bug
