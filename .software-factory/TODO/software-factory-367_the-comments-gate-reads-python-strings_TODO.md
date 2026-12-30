# To-dos: The comments gate reads Python strings

- Ticket: [software-factory-367: The comments gate reads Python strings](https://github.com/asdodd/software-factory/issues/367)
- Repos: [software-factory](https://github.com/asdodd/software-factory)
- MR: [ai/recur-lessons-102aa3](https://github.com/asdodd/software-factory/pulls?q=is%3Apr+head%3Aai%2Frecur-lessons-102aa3)
- Written: 2026-12-29

## Find Python comments with the tokenizer

**What to do:** In .py files, take comments from Python's tokenizer, so that a hash inside a string literal is not one. This changes a gate, so the ticket needs the line May change: gates.

**Why it matters:** CSS id selectors, hex colours and a JavaScript template inside Python strings gave seven false findings. An unattended run may not use --allow, so the styles had to be rewritten.

**Why not in the ticket:** A gate changes only when a person asks.

**Where:** factory/comments.py, tests of the comments gate

**Done when:** An added line with a hash inside a one-line or multi-line Python string passes, and an added comment still fails.

**Kind:** bug
