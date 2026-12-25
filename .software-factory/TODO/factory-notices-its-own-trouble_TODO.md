# To-dos: Factory notices its own trouble

- Ticket: none
- Repos: [software-factory](https://github.com/asdodd/software-factory)
- MR: [ai/software-factory-161](https://github.com/asdodd/software-factory/pulls?q=is%3Apr+head%3Aai%2Fsoftware-factory-161)
- Written: 2026-12-24

## Notice a ticket or run in trouble

**What to do:** Notice its own trouble: a ticket that sits still, a run that failed or was repeated, a review that asked for the same thing again. Make them suggestions on the Recurring page, with no model call to find them.

**Why it matters:** A person has to find it by hand.

**Why not in the ticket:** It was on the old list, TODO.md, and nobody has worked on it yet.

**Where:** factory/recurring.py, factory/attention.py

**Done when:** The Recurring page suggests them, with no model call to find them.

**Kind:** idea

## Run the batch retro on a schedule

**What to do:** Run the batch `retro` on a schedule, as a recurring task. It has never been run, so what repeats across tickets is only found by hand.

**Why it matters:** What repeats across tickets is found only by hand.

**Why not in the ticket:** It was on the old list, TODO.md, and nobody has worked on it yet.

**Where:** factory/recurring.py, the retro skill

**Done when:** A recurring task runs it.

**Kind:** idea

## Learn from what a person changes

**What to do:** Learn from what a person changes in a plan or asks for after a review: collect those across tickets, and propose a rule or a check once the same one comes up again.

**Why it matters:** The same correction is made on ticket after ticket.

**Why not in the ticket:** It was on the old list, TODO.md, and nobody has worked on it yet.

**Where:** the retro skill

**Done when:** A correction that comes up again is proposed as a rule or a check.

**Kind:** idea

## Remove as well as add

**What to do:** Remove as well as add: find rules, skill steps and profile notes that no recent run needed, or that say the same thing twice, and propose shorter ones.

**Why it matters:** The rules only grow.

**Why not in the ticket:** It was on the old list, TODO.md, and nobody has worked on it yet.

**Where:** the retro skill

**Done when:** Unused and repeated text is proposed for removal.

**Kind:** idea
