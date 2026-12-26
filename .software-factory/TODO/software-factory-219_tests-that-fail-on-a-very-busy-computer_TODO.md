# To-dos: Tests that fail on a very busy computer

- Ticket: [software-factory-219: Tests that fail on a very busy computer](https://github.com/asdodd/software-factory/issues/219)
- Repos: [software-factory](https://github.com/asdodd/software-factory)
- MR: [ai/software-factory-219](https://github.com/asdodd/software-factory/pulls?q=is%3Apr+head%3Aai%2Fsoftware-factory-219)
- Written: 2026-12-26

## Three tests failed at load 50 that software-factory-255 doesn't name

**What to do:** Make these pass on a very busy computer: test_check's test_each_issue_concerns_the_services_it_stops, and test_board_sim's test_a_full_factory_takes_no_more_until_a_ticket_is_done and test_a_reply_and_a_merge_take_a_ticket_to_the_end.

**Why it matters:** Each failed full run has to be read and rerun, and a full run takes about 20 minutes then. The first reported an extra Agents entry, and the board tests failed on the untouched target branch too.

**Why not in the ticket:** The ticket adds a Bitbucket adapter and doesn't touch these.

**Where:** tests/test_check.py, tests/test_board_sim.py

**Done when:** The three tests pass while a second full run of the suite is going.

**Kind:** bug
