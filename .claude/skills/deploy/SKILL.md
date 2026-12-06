---
name: deploy
description: Get a merged change deployed the way the repo deploys - release notes, a deploy checklist, the repo's pipeline or commands - with a human's go-ahead for every step that changes a running system. Use after a ticket's MRs are merged, or when asked to deploy or release a change.
---

# Deploy

The agent never merges, and it never deploys on its own. Deploying changes a
running system, so it is an external write: show each step and wait for the
person's go-ahead, as with a push.

## Before

1. Check every MR for the ticket is merged (by a human), in the merge order
   from the plan or `multi-repo`. If not, stop: deploy waits.
2. Read the repo's profile (`repo_profiles/<name>/PROFILE.md`), section
   "Deploy": how this repo ships (a CI pipeline on merge, a release tag, a
   package, a manual install), where, who may deploy, and how to roll back. If
   the profile has no Deploy section, ask, then propose adding one with the
   `repo-profile` skill.
3. Write `tickets/<KEY>/DEPLOY.md`:

```markdown
# Deploy: <KEY>

What ships: <MRs and commits, per repo, in order>
Where: <environments, in order, for example test then production>
How: <pipeline, tag, or commands from the profile>
Checks after each step: <the signals the monitor stage will watch>
Rollback: <exact steps, and what cannot be rolled back>
Release notes: <two or three lines for users or operators>
```

## Deploy

- **Pipeline deploys** (most repos): confirm the pipeline started and passed;
  report its status. Nothing to run.
- **Commands**: run them only if the profile says the agent may, and only
  after the person says go for that environment. Otherwise hand the person the
  checklist; for long or fiddly manual steps, offer a script with the `wizard`
  skill.
- One environment at a time. After each, run the quick checks from
  `DEPLOY.md` before moving on. If one fails, stop and recommend the rollback;
  a human decides.

## After

Record in `DEPLOY.md` what was deployed where and when (versions, tags,
commit SHAs). Next stage: `monitor`.
