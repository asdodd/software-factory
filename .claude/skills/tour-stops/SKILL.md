---
name: tour-stops
description: Decide whether a change to the factory's board belongs in its tour, add or move stops within the main tour's limit, and give a new feature an example to show while it has no data. Use at the end of any change to this kit that a person can see on the board, before its MR.
---

# Tour stops

The tour is how a new person learns the board. Keep it true, and short enough
to finish. This runs once the change works, before its MR is written.

## 1. Check what is there

Read the stops of each page the change touches: the `tour` and `deeper` of its
`factory/tab_*.py` or `factory/extra_*.py`, or `factory/board_tour.py` for the
board's own pages. A stop whose words or target the change made wrong is fixed,
whatever else you decide.

## 2. Is it significant?

Add a stop only when a person who doesn't know of the change would miss
something they can do: a new page, a new action or control, or a changed way of
working. A fix, a restyle, new wording or a faster path to the same thing gets
none. When it isn't significant, skip to step 5.

## 3. Place it

| Where | Holds | Limit |
|---|---|---|
| `tour`, the main one | One stop for each page, and what everyone needs on their first day | `MOST_STOPS` in `factory/tour.py` |
| `deeper`, one per sidebar section | How to do more on a page | None |

- A new page has one main stop. Everything else about it goes in `deeper`.
- A new action on a page that has a stop goes in `deeper`, or into that stop's
  words if one short clause covers it.
- **Main tour full?** Move the stops a person needs least on their first day
  into their section's `deeper`, until yours fits. Never move a page's only stop,
  and never raise the limit: a person does that.

A stop says what the thing is for in one or two sentences, and points at it. Give
it a `task` when trying it changes nothing, and `opens` when what it points at is
not yet on the screen.

## 4. Check it

```bash
python3 -B tests/run.py test_getting_started
node tests/browser/run.mjs start
```

Then say in the MR which stops you added, moved or changed, and the count of the
main tour against its limit.

## 5. Give it an example

A new page or feature that lists or draws data starts empty, and a new person
can't tell what it does. Show an example of it, as Environment Health and the
Planning pages do:

- **Only while there is nothing to show.** The first real item replaces it, and
  deleting the last one brings it back.
- **It says it is an example,** in the page's `.sample` note: **Sample Data**,
  that it is made up, and what to do to get their own.
- **Made up, and only to look at.** Nothing in it is saved, changes anything or
  starts an agent. Keep it in a `factory/sample_<name>.py` of its own.
- **Whole enough to teach:** it shows what the feature is for, such as a lesson
  with its diagrams, not a single placeholder row.

Add a browser check that empties the page and sees the example. A feature that
shows no data of its own needs none: say so in the MR.
