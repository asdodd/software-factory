---
name: wayfinder
description: Plan work too big and too unclear for one session - before anyone can write a spec - as a map of decision tickets in the ticket tool (research, prototype, grilling and task tickets), resolved one per session until the way to the destination is clear. Use when asked to chart or wayfind a large, foggy piece of work, or to work through an existing map.
disable-model-invocation: true
argument-hint: chart <loose idea> | <map key> [ticket key]
metadata:
  credits:
    author: Matt Pocock
    source: github.com/mattpocock/skills
    commit: 3e16bfa
    license: MIT, see licenses/LICENSE-mattpocock-skills
    note: rewritten for this kit; upstream reads tracker operations from a setup-skills doc
---

# Wayfinder

Some work arrives as a loose idea: too big for one session, with the way from
here to the **destination** not yet visible. Don't charge at it. Chart the
way as a **map** of decisions, resolve them one at a time, and stop when
nothing is left to decide. The factory then builds it ticket by ticket.

**Plan, don't do.** Each ticket resolves a decision. The pull to "just build
it" means you've reached the edge of the map, so hand over to the factory
there (see "When the map is done").

## The map in the ticket tool

| Thing | What it is |
|---|---|
| Map | One item labelled `wayfinder-map` |
| Ticket | An item that belongs to the map, labelled `wayfinder-research`, `wayfinder-prototype`, `wayfinder-grilling` or `wayfinder-task` |
| Blocking | A link or line that names the tickets it waits for |
| Claim | Assigned to the person driving the map |
| Answer | A resolution comment on the ticket; a human closes it |

`docs/tools.md`, "Maps of decisions", says how each tool shows the map, its
tickets and what blocks them, and how to list the open ones.

Map and decision tickets never carry `ai-ready`, `ai-claimed` or `ai-task::` labels:
they are decisions, not build work.

Without access to the ticket tool (on a closed network, for example), keep the same shape
in files: `tickets/<MAP>/MAP.md`, plus `tickets/<MAP>/<NN>-<slug>.md` per ticket,
each with a `Blocked by:` line.

The map's description is the map itself. It is an index, not a store: each
decision lives in its ticket, and the map gives a one-line gist and a link.

```markdown
## Destination
<what the end looks like: a spec, a decision (ADR), or a set of build
tickets; one or two lines>

## Notes
<domain, repos, skills to consult, standing preferences>

## Decisions so far
- <ticket title> (<KEY>): <one-line answer>

## Not yet specified
<in-scope questions you can see coming but can't phrase yet>

## Out of scope
<work consciously ruled beyond the destination>
```

A ticket's description is only the question, sized to one session:
`## Question` and then the decision or investigation it resolves.

In anything a person reads, refer to tickets by title, not just by key.

## Ticket types

- **Research** (agent alone): read local docs, code and knowledge bases for
  a fact a decision waits on. Record the findings, with sources, in the
  resolution comment.
- **Prototype** (with a person): the `prototype` skill, when "how should it
  behave" is the question. Link the prototype; don't paste it.
- **Grilling** (with a person, the default): the `grilling` skill, with
  `domain-modeling` to record terms and decisions. If the person who holds
  the answer isn't available live, send them a questionnaire
  (`to-questionnaire`) and resolve the ticket from their answers.
- **Task** (either): manual work that must happen before a decision can be
  made, such as getting access or moving data.

Only the person answers their side of a grilling or prototype ticket. Never
answer it for them.

## Fog and scope

- **Ticket or fog?** If you can state the question precisely now (even if
  it's blocked), it's a ticket. If you can't phrase it yet, it goes under
  "Not yet specified". Don't pre-slice that fog: when the frontier reaches
  it, one patch may become several tickets or none.
- **Out of scope** is work past the destination. It never comes back unless
  the destination is redrawn. Close a ticket that turns out to be out of
  scope, and note it under "Out of scope".

## chart `<loose idea>`

1. **Destination.** Grill (`grilling`, `domain-modeling`) until the
   destination is clear. It fixes the scope.
2. **Frontier.** Grill again, breadth-first: the open decisions and the
   first steps you can take now. If there's no fog (the way is already
   clear), say so: this needs a `spec`, not a map.
3. **Show, then create.** Show the map and the tickets you can specify now,
   and create them only after the go-ahead. Create the issues first, then
   add what blocks each in a second pass, once every issue has a
   key.
4. Stop. Charting is one session's work, and it resolves nothing.

## `<map key>` [`<ticket key>`]: work through the map

1. Load the map's description, not every ticket.
2. **Choose a ticket.** Use the one named, or else the first frontier
   ticket: open, unassigned, with no open blockers. One query lists the
   candidates (`docs/tools.md`). Then check what blocks them.
   Claim it by assigning it, after the go-ahead.
3. **Resolve it** as its label says. Fetch related or closed tickets only
   when you need them.
4. **Record it.** Show the resolution comment and the new line for
   "Decisions so far", then post them after the go-ahead. Ask the person to
   close the ticket: humans own statuses (see `docs/workflow.md`).
5. **Update the map.** Create tickets for any new questions (create, then
   link). Move fog that is now specific out of "Not yet specified" into
   tickets. Close anything now out of scope.

Resolve one ticket per session, except research tickets, which can be done
several at a time. One agent: never work a map with several sessions at once
(see `AGENTS.md`).

## When the map is done

The frontier is empty and nothing is left under "Not yet specified". Deliver
the destination:

- a spec (the `spec` skill format), posted where the kit's plans go;
- a decision, as an ADR (`domain-modeling`), where the repo keeps them;
- build tickets, drafted with `intake` ("Splitting work that is too big"),
  each passing `readiness`. A human marks them ready, and the factory takes
  them from there.

Then show the person a short closing comment that links the result, and post
it on the map after the go-ahead.
