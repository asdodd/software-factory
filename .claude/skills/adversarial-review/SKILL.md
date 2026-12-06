---
name: adversarial-review
description: >-
  Adversarial code review from distinct critical lenses, run one after another by you in this
  session (no subagents).
  Produces a synthesized verdict with findings and lead judgment. Triggers: "adversarial review".
schedule: "After cook sessions that produce large diffs (200+ lines), implement plan phases, or complete a planning session"
metadata:
  credits:
    author: Lauren Tan (poteto)
    source: github.com/poteto/noodle
    commit: 82d2921
    license: MIT, see licenses/LICENSE-poteto-noodle
---

# Adversarial Review

Review the work from several adversarial lenses, one after another. Each lens attacks from a distinct
angle grounded in brain principles. The deliverable is a synthesized verdict - do NOT make
changes.

**No subagents** (see the CRITICAL section in `AGENTS.md`): run every lens yourself, in this
session. To keep the lenses independent, finish and write down each lens's findings before
starting the next, and argue each lens in earnest, even where it disagrees with the last.

## Step 1 - Load Principles

Read `brain/principles.md`. Follow every `[[wikilink]]` and read each linked principle file.
These govern reviewer judgments.

## Step 2 - Determine Scope and Intent

Identify what to review from context (recent diffs, referenced plans, user message).

Determine the **intent** - what the author is trying to achieve. This is critical: reviewers
challenge whether the work *achieves the intent well*, not whether the intent is correct.
State the intent explicitly before proceeding.

Assess change size:

| Size | Threshold | Reviewers |
|------|-----------|-----------|
| Small | < 50 lines, 1-2 files | 1 (Skeptic) |
| Medium | 50-200 lines, 3-5 files | 2 (Skeptic + Architect) |
| Large | 200+ lines or 5+ files | 3 (Skeptic + Architect + Minimalist) |

Read `references/reviewer-lenses.md` for lens definitions.

## Step 3 - Run Each Lens in Turn

For each lens, in order (skeptic, architect, minimalist), review the work using the checklist in
`references/reviewer-prompt.md` and write that lens's findings down before moving on. Stay
read-only unless a lens needs to run tests.

## Step 4 - Verify and Synthesize Verdict

Confirm every lens produced a findings list (an empty list is fine; a skipped lens is not).

Deduplicate overlapping findings.
Produce a single verdict using the format in `references/verdict-format.md`.

## Step 5 - Render Judgment

After synthesizing the lenses, apply your own judgment. Using the stated intent and brain
principles as your frame, state which findings you would accept and which you would reject -
and why. The lenses are adversarial by design; not every finding warrants action. Call out
false positives, overreach, and findings that mistake style for substance.

Append the Lead Judgment section to the verdict (see `references/verdict-format.md`).
