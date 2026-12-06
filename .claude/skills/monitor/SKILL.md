---
name: monitor
description: Watch a deployed change against the signals the repo's profile names - logs, metrics, error rates, job results, user reports - and the ticket's acceptance criteria, and report whether it is healthy. Use after a deploy, or when asked whether a change is working in its environment.
---

# Monitor

Read `tickets/<KEY>/DEPLOY.md` and the repo's profile
(`repo_profiles/<name>/PROFILE.md`), section "Monitor": what to look at, how
(commands, log paths, dashboards a person checks), what normal looks like,
and for how long to watch.

## Check

1. Gather what you can reach in one go: run the profile's monitor commands,
   read the named log files, query the job results. For signals you cannot
   reach (a dashboard on another network), ask the person for the numbers or a
   paste, with numbered questions.
2. Compare with the baseline from before the deploy, and with the ticket's
   acceptance criteria: does the fix or feature work where it runs?
3. Long windows: run the checks again later in the same session (a background
   command that waits is fine), or come back with `/factory-step monitor <KEY>`.

## Report

Write `tickets/<KEY>/MONITOR.md`:

```markdown
# Monitor: <KEY>

Window: <from, to>
Verdict: healthy | degraded | broken
Signals: <signal: before -> after, one line each>
Acceptance criteria in production: <met or not, per criterion>
Actions: <none | rollback recommended | follow-up ticket drafted>
```

- **Healthy** over the window: next stage `maintain`.
- **Degraded or broken**: say so plainly with the evidence, recommend
  rollback or a fix, and draft a ticket with the `intake` skill. A human
  decides on rollback; never roll back on your own.
