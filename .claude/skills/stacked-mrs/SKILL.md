---
name: stacked-mrs
description: Deliver one ticket that is too big for one MR as a stack of small MRs, each based on the one before, so reviewers read one small part at a time. Use when a ticket's plan comes to more than 15 files or 600 changed lines, when planning, building, publishing or rebasing a stacked ticket, or when asked to stack MRs.
---

# Stacked MRs

A ticket with one coherent goal can still need more code than one MR should
hold. Don't make a reviewer read 2,000 lines at once, and don't split the
ticket itself: keep one ticket and deliver it as a **stack**, an ordered run
of small MRs where each is based on the one below it.

Split into separate tickets instead (`intake`, "Splitting work that is too
big") when the parts are separate goals that could be prioritised, owned or
shipped on their own, or when the stack would need more than five parts.

## When to stack

The plan (`spec`) estimates the size. Plan a stack when the change is more
than about 15 files or 600 changed lines in one repo (or the limit agreed for
the repo). A stacked ticket is always hard: the stack is part of the plan a
human approves before any code is written.

## Planning the parts

Add a `## Stack` section to `SPEC.md`, one entry per part, in merge order:

```markdown
## Stack
1. <title>: <what this part delivers>. Files: <modules>. ~<lines> lines.
   Verified by: <tests that prove it on its own>.
2. ...
```

Cut the parts so each one:

- **Stands alone.** It builds, passes the full tests and lint, and leaves the
  target branch working and deployable if nothing above it ever merges. New
  code that isn't finished yet is unreachable (not wired in), not broken.
- **Has one purpose** a reviewer can state in a sentence, and fits the size
  limits: 15 files and 600 changed lines per part.
- **Comes in a readable order.** A usual order is: prefactoring that makes
  the change easy (no behaviour change), then new types, interfaces or schema,
  then the logic with its tests, then wiring it in and turning it on last.
  A mechanical change across the codebase (a rename) is a part of its own.
- **Carries its own tests.** Tests go in the part whose code they test, never
  in a "tests" part at the end.

Don't add a feature flag only to make a part stand alone: leaving the code
unwired until the last part does the same job. Use one only if the ticket or
the repo's conventions ask for it.

The `design` skill's `DESIGN.md` marks which part each interface change
lands in.

## Branches

Part `n` lives on `ai/<KEY>-<n>`, branched from part `n-1` (part 1 from the
target branch). Every repo in a multi-repo ticket uses the same numbering for
its own stack; a repo that needs only one MR uses plain `ai/<KEY>`.

## Building and testing

Build the parts in order, each with `implement` on its own branch. Finish one
part (its commits, its tests passing) before starting the next. If building a
later part shows an earlier one needs a change, make it on the earlier
branch, then rebase every branch above it (see "Changing a lower part").

The `test` stage covers every part: the full tests and lint on each branch
(start them in the background), and `gates` on each part's own diff,
`git diff ai/<KEY>-<n-1>...ai/<KEY>-<n>` (the target branch for part 1). The
size gate applies per part. `TEST.md` has a section per part.

The review reads each part as its own diff, against its entry in the
`## Stack` section, then the stack as a whole against the ticket. One review
session covers the whole stack.

## Publishing

Write one MR description per part with `pr`. Each MR:

- has the title `[<KEY> <n>/<total>] <part title>`;
- targets the branch of the part below it (part 1 targets the target
  branch), so its diff shows only that part;
- says under "Why" which part it is, links the MRs below and above it, and
  says "merge after !<lower MR>".

Where the GitLab tier supports MR dependencies, also set each MR to depend on
the one below. Show every branch, MR title and description, and the one
ticket comment that lists the stack in merge order. Push and open them all
only after the go-ahead.

## After publishing

The `respond` skill handles each MR, plus these stack rules:

- **Changing a lower part.** Fix it on its branch, then rebase each branch
  above it in order (`git rebase ai/<KEY>-<n-1>` on `ai/<KEY>-<n>`), re-run the
  tests and gates on every branch that moved, and push them together with
  `--force-with-lease` after the go-ahead.
- **A part merged.** Rebase the next part onto the target branch. If the
  merge was squashed, use `git rebase --onto origin/<target> <old tip of the
  merged part> ai/<KEY>-<n>` so its commits aren't replayed. Retarget its MR
  to the target branch (GitLab does this itself when the merged branch is
  deleted; check). Then test, gate and push as above.
- **Merge order.** Humans merge from the bottom up. If someone merges a part
  out of order, say so on both MRs and stop for a human.
- **Deploy** waits for the whole stack unless the repo deploys every merge,
  in which case each part is deployed and watched as it merges. That's safe
  because each part stands alone.

## State

`STATE.md` lists every part on its own line under `Branch:`, with its MR and
status (`building`, `open`, `merged`). Attempts count per part.
