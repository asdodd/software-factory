# To-dos: A woken run can switch the branch of the folder the factory runs from

- Ticket: [software-factory-298: A woken run can switch the branch of the folder the factory runs from](https://github.com/asdodd/software-factory/issues/298)
- Repos: [software-factory](https://github.com/asdodd/software-factory)
- MR: branch `ai/software-factory-298`
- Written: 2026-12-27

## Keep a woken run from switching the running folder's branch

**What to do:** A cleanup wake started with its shell in the factory's running folder, and a bare git checkout meant for the ticket's clone switched that folder's branch. It was put back a few minutes later.

**Why it matters:** The factory runs from those files, so it can load code nobody meant it to run.

**Why not in the ticket:** The edit to the retro skill was refused by the run's permission mode.

**Where:** .claude/skills/retro/SKILL.md step 5, or a check in the hooks that refuses a branch change in the running folder

**Done when:** The retro step names the clone with git -C, or the branch change is refused.

**Kind:** bug
