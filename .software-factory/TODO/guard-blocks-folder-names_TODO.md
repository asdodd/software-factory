# To-dos: Guard blocks folder names

- Ticket: none
- Repos: [software-factory](https://github.com/asdodd/software-factory)
- MR: [ai/software-factory-161](https://github.com/asdodd/software-factory/pulls?q=is%3Apr+head%3Aai%2Fsoftware-factory-161)
- Written: 2026-12-24

## The guard blocks commands that only name a folder

**What to do:** The guard blocks commands that only name a folder and read nothing in it, such as `cd ~/folder` or a path inside a text.

**Why it matters:** Agents lose requests on commands that read nothing.

**Why not in the ticket:** It was on the old list, TODO.md, and nobody has worked on it yet.

**Where:** hooks/proprietary-guard.py

**Done when:** `cd` to a folder, and a path inside a text, pass; reading a file there is still checked.

**Kind:** bug
