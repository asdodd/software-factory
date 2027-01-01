---
name: pr
description: "Use when writing a pull request or merge request description, in any repo. One shared template so every PR reads the same."
metadata:
  credits:
    skill: show-me
    author: Dex Horthy
    organisation: Humanlayer
    url: "https://github.com/humanlayer/skills/blob/main/plugins/show-me/skills/show-me/SKILL.md"
---

# PR description

Every PR uses this template unless the repo's profile says otherwise. The
`gates` skill checks that every required section is present, so a PR written by
hand and one written by the factory flow look the same.

Pick the format in this order:

1. The repo's profile (as the target branch has it, `repo-profile`; "MR format"): its
   template or sections, title style and labels.
2. Otherwise, if the repo has its own template (`.gitlab/merge_request_templates/`,
   `.github/pull_request_template.md`), use it as below.
3. Otherwise, this template as it is.

The person chooses how a repo's own template is used, also one that the profile
names. The run's first text says which, else `[code] mr_template` in
`factory.toml`:

- `follow` (the default): keep its headings, order and checkboxes, and fill in every
  one. A section that `gates` still asks for goes after them.
- `answer`: use the profile's sections or this template, and answer each question
  of theirs in the section where it fits. What fits nowhere gets its own heading at
  the end. Keep word for word what a CI job or a bot reads.

The guidance below (smallest diagram, before and after, door and blast
radius) still applies to whatever sections the format uses.

```markdown
## What changed

<one or two sentences>

<one sketch: diff-sketch, call tree, or file tree>

## Flow Diagram

<Mermaid diagram of how work moves through this change, new steps marked>

## Why

<ticket key and one sentence, or the problem in one sentence>

<`Closes #<n>`, when the ticket is a GitHub or GitLab issue>

## Acceptance criteria

<the table that `python3 -B -m factory.acceptance <KEY> --table` prints>

## Blast radius

**Door:** <one-way or two-way>. <one sentence on rollback>

**Blast radius:** <one word>. <who or what is affected if this is wrong>

## How verified

**Before:** <output, failing test, or screenshot>

**After:** <the same thing, now right>

## Architecture diff

<Mermaid component graph of the boundaries this touches, changed parts marked>
```

Skip preambles. Keep prose to a sentence or two per section. Run the text
through `unslop` before showing it. Link the
ticket for the plan rather than copying the spec in. Use the repo's own
names for things. For a multi-repo ticket, name the sibling MRs and the merge
order under "Why".

`Closes #<n>` closes the ticket when the MR merges. Write it on a line of its own,
as `Closes <owner>/<repo>#<n>` when the issue is in another repo, and keep it
whenever you rewrite the description. With several MRs, only the one that merges
last has it, and the MR a `retro` opens on this kit never does. A ticket in another tool, such
as Jira, never gets one: write its key alone (`For PROJ-12`), since `Closes PROJ-12` or
`PROJ-12 #done` can close it on the merge, and closing it is a person's decision. For a stacked MR, follow `stacked-mrs`, "Publishing".

## The profile's own rules

A profile can ask for more than this template, such as screenshots of a visible change. Read its "MR format" and "Required MR
sections", and do what they say whichever format you use.

## What changed

Pick the smallest view that makes the point. Usually one, at most two.

- Logic: pseudocode, or a `diff` of it.
- Runtime flow: a call tree, or a `diff` of one.
- Files: a shallow tree, or a `diff` of one.

```diff
 src/
 |-- commands/
+|   `-- export.ts       # new: parses the export command
 `-- sessions/
```

Show only the files, calls, and states a reviewer needs. Do not list every
changed file; the diff already does.

## Flow Diagram

Follow the `flow-diagram` skill. If the change alters no flow, say so in one line
instead of drawing.

## Acceptance criteria

One row for each criterion of the ticket, in its words: pass or fail, and how it
was checked. Paste what the command prints rather than typing it, and paste it again
whenever a push changes a result. A ✅ needs evidence from this branch. Without a
ticket, list what was asked for and fill the same three columns by hand.

## How verified

Show a before and an after of the same check, so the reviewer sees the change
working rather than being told it works.

1. A screenshot, when the change is visible and the environment can take one.
2. Command output or a test run: the exact command, trimmed to the lines that matter.
3. A test that failed before and passes now, as pseudocode if it is long.

Name any check that could not run here and why.

## Blast radius

A two-way door is cheap to roll back: revert the commit and nothing is left
behind. A one-way door is not: migrations, deleted data, published APIs,
messages sent. Then say how far a mistake would reach: one module, one repo,
every consumer, every repo.

## For you to do

Add this section, whatever format the repo uses, when something is left that
only a person can do, so they see it before merging: one `- ` point each. Leave
the heading out when there is nothing to put under it.

## Merge conflicts

Add this section, whatever format the repo uses, once a conflict with the
target branch has been resolved on the MR. Leave it out otherwise.

```markdown
## Merge conflicts

> [!WARNING]
> **Check this before merging:** <what the target changed, what this MR does about it, and what could be wrong>

- `<file>`: <what each side wanted, and what the code does now>
```

A resolution is **major** if any of these is true. When unsure, call it major.

- Behaviour from either side was dropped or changed, or someone else's code was
  rewritten to fit.
- It touches a public interface, a schema or migration, stored data,
  permissions, security, or a default setting.
- A test's expectation changed because of it.

With a major one, put the section first in the description, with one warning
per major resolution. Otherwise put it last, without the warning, one line per
file; group files that only needed both sides kept. The warning stays until the
MR is merged, even if a later conflict is minor.

## Architecture diff

One Mermaid `flowchart` of the components (top-level modules, services, or
packages) this change touches and their dependencies. Mark what is new or
changed and leave the rest plain, so the shape of the change is visible at a
glance:

```mermaid
flowchart LR
  cli --> core
  core --> ports
  adapters --> ports
  core --> exporter["exporter (new)"]
  exporter --> ports
  classDef new stroke-width:3px,stroke-dasharray:4
  class exporter new
```

Keep it under about ten nodes. If the change touches no boundaries, say so in
one line instead of drawing.
