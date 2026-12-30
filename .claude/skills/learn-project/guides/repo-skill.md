# Writing a repo skill

A repo skill is a short procedure that is true for one repo, or one group of repos.

## Where it lives

`skills/<name>/SKILL.md` in the folder of the profile (`repo-profile`, "Where a profile lives"):

| For | Folder |
|---|---|
| A repo | `.software-factory/skills/<name>/` in it |
| A branch-only repo | `repo_profiles/<repo>/skills/<name>/` in the kit |
| Several repos | `repo_profiles/<name>+<name>/skills/<name>/` in the kit |

Not in the repo's `.claude/skills/`: that belongs to its team, and would load in everyone's sessions.

## How agents find it

Nothing loads it by itself. The profile's "Skill notes" names it for the stage that needs it, with the condition:

```markdown
- `implement`: before changing `src/render/`, follow `skills/show-change/SKILL.md` for the "before".
- `pr`: fill "How verified" as `skills/mr-evidence/SKILL.md` says.
- `review`: check the MR against the table in `skills/mr-evidence/SKILL.md`.
```

A repo skill without such a line is never read.

## What it holds

```markdown
---
name: <verb-object>
description: <what it produces, and when>
---

# <Title>

Learned at commit <short sha> on <YYYY-MM-DD>. Tried on <MR>: <what came out>.

## When
<the paths or kinds of change it is for, and when to skip it>

## Steps
<commands that run as they are written, each with what a good result looks like>

## What to paste
<the exact table, picture or lines for the MR>

## When it fails
<known noise, a missing machine or service, and what to say in the MR then>
```

- At most about 60 lines. Move a longer script into a file beside it.
- Text files only. Large samples stay where the repo keeps them.
- No keys, addresses of people or private hosts. Say which setting holds them.
- It can add to a kit skill for this repo. It can never loosen a gate or a rule in `AGENTS.md`.

`writing-for-agents` has the rest on wording.
