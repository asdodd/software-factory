---
name: flow-diagram
description: Draw how work moves through a change - the states a thing passes through, or the steps from trigger to result - as one small Mermaid diagram. Use for the "Flow Diagram" section of an MR description, or when asked to show a flow or lifecycle.
---

# Flow diagram

A flow diagram shows what happens, in order: what sets it off, what it passes
through, and where it ends. The `pr` template's "Architecture diff" shows
which parts depend on which. If yours would read the same with its arrows
unlabelled, it is an architecture diagram.

## 1. Pick what moves

Name the one thing that moves through this change: a ticket, a request, a
file, a job. Then pick the type:

| What the change affects | Type |
|---|---|
| Where the thing can be, and what moves it on | `stateDiagram-v2` |
| The steps and decisions it goes through | `flowchart` |
| Who sends what to whom, where the order matters | `sequenceDiagram` |

If the change alters no flow (docs, a rename, a config value), write one line
in the section saying so.

## 2. Draw it from the code

Read the code for each arrow, and draw what it does now, not what the plan
said.

- **Label every arrow** with what triggers it: a command, an event, a
  decision's answer.
- **Show each way out**, including the failure or refusal a reviewer would ask
  about.
- **Mark what is new or changed**: a dashed outline on nodes, `(new)` on
  arrows. Use outlines, not fills, so it reads in light and dark.
- **Use the words the code and the ticket use** for states and commands.
- **Keep it under about ten nodes.** Past that, draw only the part that
  changed.
- **Use `flowchart TD` for more than four steps in a row.** The page shrinks a
  wide `LR` chart until its text is too small to read.

A lifecycle:

```mermaid
stateDiagram-v2
  classDef new stroke-width:3px,stroke-dasharray:4
  Queued: queued
  Running: running
  Paused: paused (new)
  [*] --> Queued: submit
  Queued --> Running: a worker is free
  Running --> Paused: pause (new)
  Paused --> Queued: resume (new)
  Running --> [*]: finished, or failed three times
  class Paused new
```

Steps and decisions:

```mermaid
flowchart LR
  upload["file uploaded"] --> size{"over 10 MB?"}
  size -- "no" --> store["stored"]
  size -- "yes" --> split["split into parts (new)"]
  split -- "each part" --> store
  split -- "a part fails" --> refuse["upload refused (new)"]
  classDef new stroke-width:3px,stroke-dasharray:4
  class split,refuse new
```

## 3. Check it

- Follow each path from start to end against the code. Every arrow is
  something the code does, and every new path in the diff is in the diagram.
- Quote `flowchart` labels that hold punctuation, and don't name a node `end`:
  both stop Mermaid from parsing it.
- Look at it rendered once the MR is open. A diagram that fails shows as an
  error box or as plain code.
