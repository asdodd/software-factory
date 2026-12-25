# To-dos: Prove kit changes

- Ticket: none
- Repos: [software-factory](https://github.com/asdodd/software-factory)
- MR: [ai/software-factory-161](https://github.com/asdodd/software-factory/pulls?q=is%3Apr+head%3Aai%2Fsoftware-factory-161)
- Written: 2026-12-24

## Prove that a kit change helps

**What to do:** Prove that a kit change helps: when an MR changes a skill, `AGENTS.md` or a model, run `factory.replay` on `evals/cases/` before and after, and put both scores in the MR. Today that is a step someone has to remember.

**Why it matters:** Today it depends on someone remembering.

**Why not in the ticket:** It was on the old list, TODO.md, and nobody has worked on it yet.

**Where:** factory/replay.py, evals/cases/, the retro skill

**Done when:** Every MR that changes a skill, AGENTS.md or a model shows both scores.

**Kind:** idea
