---
name: teach
description: Teach an engineer how a feature works, in one repo or across several, with architecture and flow diagrams. Use when asked "how does this work?", "teach me this" or "explain this feature", and by the board's How Does This Work? page.
---

# Teach

An engineer asks how something works. Teach it: they should come away able to
explain it to someone else and know where to start reading.

## 1. Find out how it works

Work out from the question which repos it is about. It may name several, or
none. Follow the explain mode of the [how](../how/SKILL.md) skill: state your
reading of the question, explore in slices when it is big, and read the code
rather than guess from names. With several repos, follow the thread from one
into the next: the call, the message or the file that joins them. Only read. If
no repo has what was asked about, say so, name the closest thing there is, and
stop.

## 2. Write the page

The page is Markdown that starts with these lines:

```
---
title: How a refund is rounded
repos: billing, portal
topic: Data
---
```

- `title`: under 70 characters, naming what was explained. The board lists
  lessons by it, so don't use "Explanation" or the question as typed.
- `repos`: every repo the lesson draws on, by name, split by commas.
- `topic`: one of Architecture, Data, APIs, User Interface, Security, Build and
  Deploy, Testing, Operations, Automation, Other.

Then these sections, as `##` headings:

1. **In short**: what it does and why it exists, in a few plain sentences.
2. **Architecture**: `mermaid` `flowchart` diagrams of the parts and what each
   depends on, each followed by a sentence or two on how to read it.
3. **Flow**: `mermaid` diagrams of what happens, in order, from what sets it off
   to where it ends, drawn as the [flow-diagram](../flow-diagram/SKILL.md) skill
   says, without its marks for what is new. Then walk through it in numbered
   steps that name the files and functions.
4. **Key ideas**: the few types and terms needed to follow it.
5. **Where to start reading**: the files, and what each holds.
6. **Watch out for**: what would trip up someone changing it. Leave it out when
   there is nothing.

Name a file in backticks by its path from the repo's root, with the line when it
points at one, as in `billing/refunds.py:42`. When the lesson spans repos, put
the repo's name first: `portal/src/auth.ts:10`. The board links these to the
code, and watches those files for changes.

For someone new to a repo, add **Run it** after **Where to start reading**: how
to install, run and test it, with the commands as the repo's own files give them.
Never guess a command; say which you couldn't find.

Teach before you list: say why a thing is there, and use one small example with
real values where it helps. Define a term the first time you use it. Say what
you could not confirm in the code.

## Diagrams

A simple subject needs one architecture diagram and one flow diagram. A complex
one needs several, each at one level of detail, in the order that makes it
easiest to follow. Never squeeze it all into one.

- **Outside in**, when the reader needs the whole first: the repos and services
  and what passes between them, then one diagram for the inside of each part
  that matters. Suits a feature that crosses repos.
- **Inside out**, when one mechanism is the key to the rest: that core first,
  then what surrounds and calls it.
- Say before the first which way you go, and give each diagram a `###` heading
  that says what it zooms in on. A part keeps the same name in every diagram.

And for each:

- Every node and arrow is something the code has or does.
- Keep it under about ten nodes.
- Quote labels that hold punctuation, as in `a["load_config()"]`, and don't name
  a node `end`: both stop Mermaid from parsing the diagram.
- Use `flowchart TD` for more than four steps in a row.
- Set no colors or themes, so it reads in light and dark.

## 3. Follow-ups

Answer the follow-up itself, as briefly as it allows, with a diagram when one
explains it better. A page is rewritten whole, in the same form, with what the
follow-up taught put where it belongs, not added at the end.
