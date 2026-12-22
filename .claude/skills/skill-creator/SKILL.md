---
name: skill-creator
description: Create a new skill, or improve one that misfires, by testing it on real prompts with and without the skill. Use when asked to turn a workflow into a skill, to fix or tighten a skill, or to check that a skill helps.
metadata:
  credits:
    author: Anthropic
    source: github.com/anthropics/skills, via github.com/poteto/noodle
    commit: 82d2921
    license: Apache-2.0, see LICENSE.txt in this folder
---

# Skill creator

Write the smallest skill that changes what the agent does, and check on real
prompts that it does. `writing-for-agents` covers how to word it; this skill
covers how to get there and prove it.

## 1. Pin down the job

Take what you can from the conversation: the steps used, the corrections made,
the formats seen. Then ask only what is missing:

1. What should the agent do that it doesn't do now?
2. What would a person type when they need it? Collect three real phrasings.
3. What does a good result look like, and how would someone check it?

If a script, a test or a gate can do the job, build that instead.

## 2. Draft it

`.claude/skills/<name>/SKILL.md`, with `name` equal to the folder and a
`description` that says what it does and when to use it. The description is all
the agent sees before it decides to load the skill. Keep the body to one page:
steps, the reason for any rule that isn't obvious, and the output format. Move
long reference material to a second file and say when to read it. Put
repeatable mechanics in a script.

## 3. Test it on real prompts

Write two or three prompts, plus one that is close but shouldn't trigger the
skill, and show them to the person. For each one:

1. Run it without the skill in a fresh session, and save the result.
2. Run it with the skill in another fresh session.
3. Write down what the skill changed, and what it cost in requests.

The person starts each session; print the command for them. For a change to a
factory skill, use the cases in `evals/cases/` (`python3 -B -m factory.replay`).

## 4. Improve or drop it

Fix the cause of each miss, not the one prompt that showed it. Delete any line
whose removal doesn't change a result. If the runs with and without the skill
look the same, the skill isn't needed: say so.

Finish by listing the skill in `README.md` and running
`python3 -B -m unittest tests.test_kit`.
