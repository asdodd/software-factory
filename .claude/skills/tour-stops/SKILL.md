---
name: tour-stops
description: Decide whether a change to the factory's board belongs in its tour, and add or move stops within the tour's limits. Use at the end of any change to this kit that a person can see on the board, before its MR.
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
none. When it isn't significant, stop here and say so in the MR.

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
