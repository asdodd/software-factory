# To-dos: Keep each repo's profile in the repo itself

- Ticket: [software-factory-162: Keep each repo's profile in the repo itself](https://github.com/asdodd/software-factory/issues/162)
- Repos: [software-factory](https://github.com/asdodd/software-factory)
- MR: [ai/software-factory-162](https://github.com/asdodd/software-factory/pulls?q=is%3Apr+head%3Aai%2Fsoftware-factory-162)
- Written: 2026-12-25

## Read required MR sections from the target branch's profile

**What to do:** Have gates take the required MR sections from the profile factory/profiles.py finds on the target branch, instead of from --section flags the agent passes.

**Why it matters:** An agent that reads the branch's own profile, or leaves a flag out, lets an MR drop a section its repo requires. Protected paths are already read by the code.

**Why not in the ticket:** The ticket's protected paths were done; sections have no fixed, machine-readable form in the profiles yet, and this came up as a gap after the MR was written.

**Where:** factory/gates.py, repo_profiles/TEMPLATE.md (MR format), the gates skill. A change to gates.py needs a ticket that asks for it.

**Done when:** A test shows gates failing an MR that lacks a section the target branch's profile requires, with no --section passed.

**Kind:** idea
