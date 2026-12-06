---
name: adversarial-review
description: >-
  Adversarial code review on a different model. Spawns reviewer subagents on a model other
  than your own to challenge work from distinct critical lenses.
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

Spawn reviewers on a **different model** from your own to challenge work. Reviewers attack from distinct
lenses grounded in brain principles. The deliverable is a synthesized verdict - do NOT make
changes.

**Hard constraint:** Reviewers MUST run on a model other than the one you are running on.
Use the Agent tool with an explicit `model` override (for example `sonnet` when you are Opus,
`opus` when you are Sonnet), or a defined reviewer agent whose model differs from yours. A
reviewer on your own model shares your blind spots, which defeats the purpose.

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

## Step 3 - Spawn Reviewers on a Different Model

Note which model you are, then pick a different one for every reviewer.

Spawn one reviewer subagent per lens, all in the same turn so they run in parallel. Build each
reviewer's prompt using the template in `references/reviewer-prompt.md`, and tell each one to
return its findings as its final report. Reviewers are read-only unless one needs to run tests.

Name each result after its lens: skeptic, architect, minimalist.

## Step 4 - Verify and Synthesize Verdict

Record which model the reviewers ran on, and confirm each reviewer returned a report. If a
reviewer failed or returned nothing, note the failure in the verdict - do not silently skip a
reviewer.

Deduplicate overlapping findings.
Produce a single verdict using the format in `references/verdict-format.md`.

## Step 5 - Render Judgment

After synthesizing the reviewers, apply your own judgment. Using the stated intent and brain
principles as your frame, state which findings you would accept and which you would reject -
and why. Reviewers are adversarial by design; not every finding warrants action. Call out
false positives, overreach, and findings that mistake style for substance.

Append the Lead Judgment section to the verdict (see `references/verdict-format.md`).
