# To-dos: Clean up the Recurring page, with flexible schedules and hot keys

- Ticket: [software-factory-139: Clean up the Recurring page, with flexible schedules and hot keys](https://github.com/asdodd/software-factory/issues/139)
- Repos: [software-factory](https://github.com/asdodd/software-factory)
- MR: [ai/software-factory-139](https://github.com/asdodd/software-factory/pulls?q=is%3Apr+head%3Aai%2Fsoftware-factory-139)
- Written: 2026-12-25

## Try the hot keys on a real keyboard and on Windows

**What to do:** Go through the Keys list by hand, with Ctrl+Enter on Windows and Cmd+Enter on a Mac.

**Why it matters:** The checks press keys through the browser's own interface, which skips what the system does with them.

**Why not in the ticket:** It needs a person at each computer.

**Where:** factory/board_page.py

**Done when:** Every key on the list did what it says on both.

**Kind:** check

## Say in one place when to note a finding

**What to do:** `factory-run` and `retro` tell the agent different times to write down what the kit got wrong. Keep one.

**Why it matters:** An agent that follows one skips the other.

**Why not in the ticket:** It is a rule about every run, not about this ticket's page.

**Where:** .claude/skills/factory-run/SKILL.md, .claude/skills/retro/SKILL.md

**Done when:** Only one of the two says when, and the other points to it.

**Kind:** debt
