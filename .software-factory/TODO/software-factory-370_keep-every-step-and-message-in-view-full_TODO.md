# To-dos: Keep every step and message in View Full Context, not just the last

- Ticket: [software-factory-370: Keep every step and message in View Full Context, not just the last](https://github.com/asdodd/software-factory/issues/370)
- Repos: [software-factory](https://github.com/asdodd/software-factory)
- MR: [ai/software-factory-370](https://github.com/asdodd/software-factory/pulls?q=is%3Apr+head%3Aai%2Fsoftware-factory-370)
- Written: 2026-12-28

## The full context's header breaks at a phone's width

**What to do:** At 390 px the drawer's title wraps one letter per line and its buttons run off the right edge.

**Why it matters:** The panel can't be read or closed by button on a phone.

**Why not in the ticket:** It was there before software-factory-370, which changes only the conversation.

**Where:** factory/board_page.py, the `.drawer > .bar:first-child` rule (flex-wrap: nowrap)

**Done when:** A browser check at 390 px shows the title on normal lines and every header button inside the panel.

**Kind:** bug
