# To-dos: Set up the shared Linux machine

- Ticket: none
- Repos: [software-factory](https://github.com/asdodd/software-factory)
- MR: branch `ai/exp-todo-notes`
- Written: 2026-12-27

## Turn on withholding on the shared Linux machine

**What to do:** Install bubblewrap (sudo apt install bubblewrap). On newer Ubuntu versions, also allow it to make user namespaces, as the guard's page in docs/ describes. Then let one agent search a folder that holds a file the guard keeps back.

**Why it matters:** Until then, a command that reaches a held file through a folder is blocked there, not run without the file. Agents stop more often.

**Why not in the ticket:** Nobody can set that machine up yet. CI tests the same thing on Ubuntu.

**Where:** The machine itself. Nothing in the repo needs to change.

**Done when:** An agent on that machine gets the results of a search without the held file, and the note that names it.

**Kind:** check
