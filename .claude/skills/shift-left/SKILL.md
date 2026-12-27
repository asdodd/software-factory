---
name: shift-left
description: Fix a problem a person found, then add the earliest check that would have found it before them, and show that check failing without the fix. Use when the person says "shift left", asks what could have caught something, or reports a bug that got past the tests, the gates or a review.
---

# Shift left

A person found this, so every check before them missed it. Leave behind the
fix, the check that finds it next time, and proof that the check works.

## 1. Fix it

See it go wrong first, with one command you can run again. Fix the cause. For a
hard one, follow `diagnosing-bugs`.

## 2. Ask what could have caught it

Go through the checks in the order a change meets them:

1. the types, the linter and the compiler
2. a unit test
3. a test of the parts together, or of the page in a browser
4. `gates`, or a CI job
5. a check when the program starts or reads its settings
6. the review: its skill, or the repo's profile
7. monitoring

For each, say in a line whether it could have seen this, and if so, why it
didn't: there is none, it looks elsewhere, it is skipped, or it can't fail.

Pick the earliest one that can see it. Prefer one that catches this kind of
mistake over one that knows only this case. Repair a check that should have
failed before you add another beside it.

## 3. Add it

Add that one check, in the place and style the repo already has for it. When it
belongs in a file you may not change here (CI, lint settings, the gates, the
guard), write out the exact change for the person, and add the earliest check
that you may.

## 4. Show it red, then green

Run the check without the fix and with it. Leave your own checkout alone:

```bash
T=$(mktemp -d) && git archive HEAD | tar -x -C "$T"
git show "<commit before the fix>:<fixed file>" > "$T/<fixed file>"    # each file of the fix, not the check
```

Run the check in `$T`, then in the clone, with the same command. It has to fail
in `$T` because of this problem: an import error or a missing file proves
nothing. When the check needs something the fix added, keep that in `$T` and undo
only the lines that change the behaviour. If the check passes there, it doesn't
catch the problem. Go back to step 2.

## 5. Look for others

Run the new check, or a search for the same pattern, over the rest of the repo.
Fix what your ticket covers, and draft the rest with `intake`.

## 6. Say it

In the MR's "How verified", or in your answer:

```
Cause: <one sentence>
Missed by: <the checks that could have seen it, and why each didn't>
Now caught by: <the check, and how early it runs>
Without the fix: <command, and the lines that fail>
With the fix: <same command, passing>
Also found: <other cases, or none>
```
