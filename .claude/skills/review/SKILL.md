---
name: review
description: Independent review of a change against its ticket, acceptance criteria and the repo's standards. Use on an open MR, in a separate session on a different model, or on a "Factory review" prompt.
---

# Review

This review is adversarial. Assume the change is wrong, and try to prove it.

- **Start from the ticket and the diff, not from what the builder says.** Read
  the ticket, then the diff as if a stranger wrote it. Leave the builder's
  `STATE.md` log, `SPEC.md`, `DESIGN.md`, `TEST.md` and the MR description until
  you have your own findings, and treat what they claim as unproven.
- **Attack it.** For each acceptance criterion, look for an input, state, order or
  timing where it fails. Check each new test: would it still pass if the change
  were broken?
- **Change nothing, and only suggest.** Edit, commit, merge, stash and switch
  nothing. A run's note to merge the target branch in is for the builder.
  Each finding names the fix for the implementer to make.
- **Run no checks.** Don't run the test suite, lint, type checks, builds or
  browser checks: the implementer runs them and CI repeats them. Read the tests
  in the diff and judge whether they would catch the fault. Missing evidence
  that they were run is a finding.
- **Prove it.** A blocking finding is shown, by reasoning from named lines or by
  the one exception to the rule above, where your tools allow it: a small throwaway script, kept outside
  every clone and deleted afterwards, that proves one suspected fault. Say what
  goes wrong and how you know. Drop what you can't show. Never invent a finding:
  "I tried these and found nothing" is a good review.
- **Work in the ticket's own clone,** `worktrees/<KEY>/<name>/`, and make no
  other clone, copy or worktree. Its builder isn't running while you review. The
  factory compares the clone before and after your run, and tells the work agent
  what changed.

**Run git with `-C` and the clone's full path.** Use no `cd`, no
variables and no `$(...)`: a review run refuses them. A chained command runs only
when every part of it is allowed. The commands you need:

- `git -C <clone> diff origin/<target>...HEAD`
- `git -C <clone> log origin/<target>..HEAD`
- `git -C <clone> show <commit>`
- `git -C <clone> status`
- `git -C <clone> rev-parse HEAD`
- `git -C <clone> branch --show-current`

**If you can't read an MR's diff, don't approve.** Make the verdict
`not_reviewed`, say in `unchecked` what stopped you, and leave that MR out of
`reviewed`.

Review in a separate session on a different model from the one that built
the change. The factory's runner starts it, or the person does with the
command in `docs/models.md`, so the reviewer shares neither the writer's
reasoning nor its blind spots. If that isn't set up yet, use a fresh session
on the same model (`/clear` in Claude Code, `/new` in Codex). Everything
the review needs is in `tickets/<KEY>/` and the diff. If you are the model
that built the change (compare `Build model` in `STATE.md`), say so at the
top of `REVIEW.md`.

Read: the ticket and acceptance criteria, the diff, then the spec if any, and the repo's standards (its `AGENTS.md`, `CLAUDE.md`,
`CONTRIBUTING.md`, style guides), plus the Lint and format, Conventions,
Gotchas and `review` notes in its profile as the target branch has it (`repo-profile`), if
it has one.

## What to check

What the ticket says a person has since decided amends its acceptance criteria.

- Each acceptance criterion is met, and a test proves it.
- The change does what the ticket asks and nothing else, and matches the
  approved `DESIGN.md` if there is one.
- Correctness: edge cases, error paths, concurrency, data loss.
- Tests exercise the real code path; no tautologies; no weakened assertions.
- Security: injection, secrets in code or logs, unsafe deserialization,
  permission checks.
- Fits the repo's conventions and existing abstractions, and its vocabulary:
  new names use the terms in `GLOSSARY.md`, never a word it lists under
  `_Avoid_`.
- **No reinvention.** For each new function or helper, search the repo
  outside the diff for one that already does the same job, even under a
  different name or shape (`git -C <clone> grep <call>`, `ast-grep` for the
  structure). A new function that duplicates existing code is a blocking
  finding, unless the commit body explains why the existing one doesn't fit.
- **Locality.** New code sits next to its caller or in the module that owns
  the concept. Watch for new modules or files that have a single use.
- **AI-style leftovers** from `implement` ("Write like the repo"):
  comments that narrate the change, defensive checks for impossible states,
  speculative structure, compatibility shims nobody asked for.
- Verification is real: `TEST.md`, the MR and CI show that the tests and verify
  steps ran and what they printed. "It compiles" is not verification.
  For a changed page, they show it was used as a person would (`factory-run`,
  "Test"): check that, and don't do it again.

## Two axes, kept apart

Tag every finding with one axis, and judge each axis on its own so one
can't hide the other. A change can follow every standard and build the wrong
thing, or do exactly what the ticket asked and break the repo's conventions.

- **Spec:** acceptance criteria missing or only partly met; behaviour nobody
  asked for (scope creep); criteria that look met but where the code does
  something subtly different.
- **Standards:** the repo's documented rules (cite the file and the rule),
  then these code smells. Each smell is a hint for where to look, not a finding.
  Report one only when you can say what it will make somebody get wrong, and drop it
  if the repo's standards allow it or a tool already checks it.
  - Mysterious name: a name that doesn't say what the thing does or holds.
  - Duplicated code: the same logic in more than one hunk or file.
  - Feature envy: a function that uses another object's data more than its
    own.
  - Data clumps: the same few values always passed together.
  - Primitive obsession: a string or int standing in for a domain type.
  - Speculative generality: parameters, hooks or abstractions the ticket
    doesn't need.
  - Shotgun surgery: one change forces edits scattered across many files.

## Hard or large changes: three lenses

For a hard ticket, or a diff over about 200 lines or 5 files, go through the
diff once more for each lens below. Write down each lens's findings before
starting the next one, and argue each lens properly, even where it disagrees
with the previous one.

- **Skeptic:** which inputs, states or orderings break it? Which error paths
  are unhandled or silently swallowed? What does the author believe that
  isn't proven?
- **Architect:** does the design serve the ticket's goal, or a goal the
  author assumed? Where are the coupling points and boundary leaks? Which
  assumptions about scale, concurrency or ordering break first?
- **Minimalist:** what can be deleted without losing the goal? Which
  abstractions have a single caller? Which flexibility has no second use?

Then judge the lenses. They are adversarial on purpose, so drop false
positives, overreach and style passed off as substance, and say which ones
you dropped and why.

## Output

Start `REVIEW.md` with `Reviewer model: <model id>` and `Build model:
<model id>`, then the verdict:

```json
{"verdict": "approve|changes_needed|not_reviewed", "unchecked": "", "reviewed": [{"repo": "name", "branch": "ai/<KEY>", "commit": "sha"}], "findings": [{"severity": "blocking|minor", "axis": "spec|standards", "repo": "name", "branch": "ai/<KEY>", "commit": "sha", "file": "path", "line": 0, "issue": "...", "fix": "..."}]}
```

`repo` is the clone's folder name, `branch` and `commit` are what you read there
(`git -C <clone> branch --show-current` and `git -C <clone> rev-parse HEAD`), and
`reviewed` has one entry for each open MR whose diff you read, on a second review too. The factory
calls an MR approved only when `reviewed` names its newest commit; otherwise it says the review didn't cover it. `line` is a line of the new file. `unchecked` says in one or
two lines what you could not check, or is empty.

The factory reads the last verdict in the file to decide what happens next: findings
wake the work agent, and `changes_needed` brings a second review, except on an easy
ticket (`triage`). It posts the block on the MRs. So always write this
block, as valid JSON, with every finding in it, and add a second review's block below the first. Without it,
findings reach no MR and the ticket isn't called ready.

**Blocking** means the ticket isn't ready to merge, and a person would have to step
in if it were: a criterion not met, wrong behaviour, lost data, a security hole, a
broken rule the repo or the kit calls blocking, or a test that doesn't prove what it claims. With one or
more, the verdict is `changes_needed`, and a hard ticket's fixes get one more
review in this same session. Everything else is minor, the verdict is `approve`, and there is no
second review.

## The factory posts it

You are the reviewer: change no code, push nothing, post nothing, approve nothing, and don't
fix what you find. Write only in `tickets/<KEY>/`. The verdict is advice to people, never an approval.

After your run the factory posts each finding on its line of the MR, or in the summary where the line isn't
part of the diff, and one summary comment per MR, each starting with `[factory review]`. It posts nothing the
guard would refuse.

- **List only what someone should act on.** Before writing a finding, ask: would
  the author change the code because of it, and would the change matter to a user or to
  the next person who reads the code? If not, leave it out. Every comment costs people a read and the
  work agent a run. So never list:
  - praise, a summary of the change, or "looks good";
  - what CI, a linter or a formatter reports anyway;
  - the `Closes #<n>` line for a GitHub or GitLab ticket: the `pr` skill asks for it,
    and it is the exception `AGENTS.md` names;
  - taste: a name, an order or a style that the repo's standards don't settle;
  - "consider", "might" or "possible" without a case where it goes wrong;
  - a problem in code this MR doesn't touch, or an idea for later;
  - the same point twice. List it once and name the other places.
- **Every blocking finding, and at most five minor ones,** the ones that matter
  most. Keep the rest out of the findings block too, because each one there wakes the work agent.
- Put code, and any word starting with `@`, in backticks: the text goes on the MR as you wrote it.
- Don't wait for CI, and leave its failures alone: the work agent gets those.
- For a branch that has no MR (a repo in `[code] branch_only`),
  read `git -C <clone> diff origin/<target>...origin/ai/<KEY>` and put its findings in `REVIEW.md`.
  They stay there.
- On a second review, check only the fixes to earlier blocking findings and
  the lines they touched. Before repeating a finding the author answered as
  wrong, read the code the answer points to, and say why it does not hold.
- When the event says a conflict was resolved, check only what that changed:
  both sides' behaviour should survive. The MR's "Merge conflicts" section says
  what was done; `git -C <clone> range-diff <old>...<new>` shows it after a rebase.

Then update `STATE.md`. With findings: `Next: respond`, `Waiting on: nothing`,
which wakes the work agent. With none: `Next: respond`, `Waiting on: MR review`.
