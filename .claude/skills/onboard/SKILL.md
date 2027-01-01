---
name: onboard
description: Walk a new person from nothing to their first merged ticket, or give a repo what the factory needs (its profile, AGENTS.md, and to-dos for missing tests or CI). Use when someone is new to the factory, asks how to start or how it works, wants to add a repo, or when a ticket says "Set up <repo> for the software factory".
argument-hint: "[<repo> | <git-url>]"
---

# Onboard

Without an argument, walk the person through "A new person". With a repo, a URL or a setup ticket, go to
"Set up a repo".

## A new person

They may never have seen this kit. Take one step at a time: say in a sentence or two what it is for, give the one
command or button, and wait until they say it worked. Skip what is done already. Use plain words, and explain MR,
claim and profile the first time you say them. If a step fails, fix it with them before the next one.

First see where they are, in one command:

```
ls factory.toml repos; python3 -m factory status; python3 -B -m factory.check; python3 -B -m factory.onboard
```

1. **What it is.** They write tickets and merge. An agent plans, builds, tests and opens the merge request (MR), and
   asks when it can't decide. The factory never merges.
2. **Practice.** They run `python3 -m factory try` in another terminal. It opens a practice board with a tour of every
   page. Suggest three things there: answer a ticket in Needs You, claim one in Up Next, and halt one. Ctrl+C ends it.
3. **Settings.** They run `python3 -m factory setup` in their terminal. It asks them questions, so don't run it for
   them. Never ask for, read or print a token: setup says which one is needed and where it goes. It ends by
   checking everything.
4. **Repos.** For each repo they named: clone it with the `workspace` skill, then "Set up a repo" below.
5. **Start.** `python3 -m factory` starts it and opens the board. Show them Getting Started, under
   Settings & Help at the bottom of the sidebar. It lists what the board can do, so don't recite that yourself.
6. **First ticket.** Help them pick something small in one repo that a test can prove, and write it with New Ticket:
   a description of what and why, then acceptance criteria. `readiness` has the four checks. They press Claim themselves.
7. **What comes back.** Its card moves to Needs You when it has a question or an MR to merge. They answer on the card,
   and merge where the code is. Clean Up then clears what the ticket left on this computer.

End with the three things to remember: watch Needs You, Hot Keys, at the bottom of the sidebar, lists the keys, and
Halt All Tickets stops everything safely.

## Set up a repo

Works the same in a conversation and for a setup ticket. In a ticket, work in its own clone and skip step 1.

1. If it isn't in `repos/` yet, add it with the `workspace` skill, which has the guard check it first. If it isn't in
   `[scope] repos` in `factory.toml`, tell the person to run `python3 -m factory setup` again and add it: until then
   no ticket on it can be claimed.
2. See what it lacks: `python3 -B -m factory.onboard <repo>` (add `--path <clone>` in a ticket). A ticket that
   names several branches gets one MR into each, with what that branch lacks: check out each one before `--path`. In a
   branch-only repo the files go into this kit once, whatever the branches.
3. Write only what is missing:

   | Missing | Do |
   |---|---|
   | Profile | Draft it with `repo-profile`, "draft". Prefer the commands CI runs. Run the fast ones, and mark the rest (unverified). |
   | Agent instructions | A new `AGENTS.md` of at most ten lines: what the repo is, and "Commands and conventions: `.software-factory/PROFILE.md`". Repeat no command there. If either `AGENTS.md` or `CLAUDE.md` exists, change neither. |
   | Import rules | Where the repo has Python or C++ in parts worth keeping apart, draft `.software-factory/imports.toml` with `import-rules`, "Draft", and name its check in the profile. |
   | Tests, CI | Don't add them here. Write one to-do each with `python3 -B -m factory.todo add`: what to test or run first, and why. |

4. Leave a section out rather than guess. Put what only the team can answer in the MR as numbered questions: who may
   deploy, the MR format, paths nobody may touch.
5. Commit, and run the command from step 2 with `--path` again. It has to say `ready`.
6. Run `gates` with `--allow "new docs=the repo's profile and agent instructions"`, and open one MR on a branch. In a
   conversation, show it first (`AGENTS.md`, external writes).

A setup ticket may also say to learn the repo. Then follow `.claude/skills/learn-project/SKILL.md` after step 5, and put
what it finds into the same MR.

**Branch-only repos** (`[code] branch_only`): write nothing of the factory's in them, `AGENTS.md` and to-dos included.
The profile goes in `repo_profiles/<repo>/PROFILE.md` in this kit, on a kit branch, with the to-dos in the kit too.
In a setup ticket, clone this kit for the ticket with `python3 -B -m factory.workspaces <KEY> <kit>`, run step 2 there
(add `--config` with the factory's own `factory.toml`), and open the MR on the kit.

Tell the person what the repo has now, what it still lacks, and which questions wait for them in the MR. Say in one line
that they can type `/learn-project <repo>` when they want the factory to know it better. Never start that yourself.
