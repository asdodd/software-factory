---
name: teach
description: Teach an engineer how a feature of a repo works, with an architecture diagram and a flow diagram. Use when asked "how does this work?", "teach me this" or "explain this feature", and by the board's How Does This Work? page.
---

# Teach

An engineer asks how something in a repo works. Teach it: they should come away
able to explain it to someone else and know where to start reading.

## 1. Find out how it works

Follow the explain mode of the [how](../how/SKILL.md) skill: state your reading
of the question, explore in slices when it is big, and read the code rather than
guess from names. Only read. If the repo doesn't have what was asked about, say
so, name the closest thing it does have, and stop.

## 2. Write the lesson

The answer is Markdown, and it starts with its title: one `#` line under 70
characters that names what was explained, such as `# How a refund is rounded`.
The board lists lessons by this title, so don't use "Explanation" or the
question as typed.

Then these sections, as `##` headings:

1. **In short**: what it does and why it exists, in a few plain sentences.
2. **Architecture**: one `mermaid` `flowchart` of the parts and what each
   depends on, then a sentence or two on how to read it.
3. **Flow**: one `mermaid` diagram of what happens, in order, from what sets it
   off to where it ends, drawn as the [flow-diagram](../flow-diagram/SKILL.md)
   skill says, without its marks for what is new. Then walk through it in
   numbered steps that name the files and functions.
4. **Key ideas**: the few types and terms needed to follow it.
5. **Where to start reading**: the files, and what each holds.
6. **Watch out for**: what would trip up someone changing it. Leave it out when
   there is nothing.

Teach before you list: say why a thing is there, and use one small example with
real values where it helps. Define a term the first time you use it. Say what
you could not confirm in the code.

## Diagrams

- Every node and arrow is something the code has or does.
- Keep each under about twelve nodes. Draw two small ones before one large one.
- Quote labels that hold punctuation, as in `a["load_config()"]`, and don't name
  a node `end`: both stop Mermaid from parsing the diagram.
- Use `flowchart TD` for more than four steps in a row.
- Set no colors or themes, so it reads in light and dark.
