# To-dos: Share the branch move and delete logic between the three code hosts

- Ticket: [software-factory-126: Share the branch move and delete logic between the three code hosts](https://github.com/asdodd/software-factory/issues/126)
- Repos: [software-factory](https://github.com/asdodd/software-factory)
- MR: [ai/software-factory-126](https://github.com/asdodd/software-factory/pulls?q=is%3Apr+head%3Aai%2Fsoftware-factory-126)
- Written: 2026-12-25

## Move and delete a branch on GitLab and Bitbucket

**What to do:** Make a ticket from a built recurring item on each, then dismiss another.

**Why it matters:** The calls that move and delete a branch have only met recorded answers.

**Why not in the ticket:** It needs a real service, which its simulator tests stand in for.

**Where:** factory/gitlab.py, factory/bitbucket.py

**Done when:** On each service the branch moved to `ai/<ticket>`, and a dismissed one was gone.

**Kind:** check

## factory.format calls a change big when it only moves literals

**What to do:** Look at whether lines inside long strings and tables should count towards the size that needs a person's yes.

**Why it matters:** A small change to a table asked for `--big`, which stops an unattended run.

**Why not in the ticket:** It was noticed while the ticket's own change was being formatted.

**Where:** factory/format.py

**Done when:** A change to one row of a long literal is not called big, and a reformatted file still is.

**Kind:** debt
