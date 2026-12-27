# To-dos: Code host and ticket adapters

- Ticket: none
- Repos: [software-factory](https://github.com/asdodd/software-factory)
- MR: [ai/software-factory-161](https://github.com/asdodd/software-factory/pulls?q=is%3Apr+head%3Aai%2Fsoftware-factory-161)
- Written: 2026-12-24

## Try the Jira and Bitbucket adapters for real

**What to do:** Try the Jira and Bitbucket adapters against real servers. They have only met stand-ins. GitLab has worked a ticket from claim to reviewed MRs on gitlab.com; a self-hosted server hasn't been tried. That includes both Bitbucket adapters, Data Center and Cloud: Cloud was written from Atlassian's published description of its API, with no account to try it on.

**Why it matters:** Stand-ins can't show where a real server differs.

**Why not in the ticket:** It was on the old list, TODO.md, and nobody has worked on it yet.

**Where:** factory/jira.py, factory/gitlab.py, factory/bitbucket.py, and the MR search links in factory/todo.py

**Done when:** Each has claimed, commented, read CI and found an MR on a real server, and a to-do file's GitLab MR link found its MR after the branch was deleted. Bitbucket has no link yet: add one if a real server has it.

**Kind:** check

## Read Bitbucket Pipelines logs and progress

**What to do:** For `bitbucket-cloud`, give a failed build's Pipelines log and a running pipeline's steps, as the GitHub and GitLab adapters do.

**Why it matters:** An agent woken by a failed build gets only a link it may not be able to open.

**Why not in the ticket:** The ticket asked for what Data Center does, and Data Center has no logs to read.

**Where:** factory/bitbucket.py, BitbucketCloudCode

**Done when:** `log` prints a failed step's log, and the board shows a running pipeline's step.

**Kind:** idea
