# Measures

Which numbers say that this repo performs well, and how to tell a real change from noise.

## 1. Find the numbers that matter

Start from who waits or pays, not from what is easy to time:

| Kind of repo | Usually matters |
|---|---|
| Service or API | Latency at the median, 95th and 99th percentile, requests per second, error rate |
| Page or app | Time until it can be used, response to a click, size of what is loaded |
| Batch job or pipeline | Total time, items per second, peak memory, cost of a run |
| Library | Time and allocations of the few calls that its users make most (`repo-map`) |
| Model or algorithm | Quality on a fixed set, and the time and memory it takes |
| Command-line tool or build | Start time, full and incremental time, size |

Then look for what the project already uses: benchmarks, CI thresholds, dashboards, a repo that measures this one, limits in
the docs, and past MRs that argued about a number. A number already in use wins over a new one. Settle on one to three,
each with its unit, which way is better, and a limit if somebody set one.

## 2. Find where time goes

Follow one real request or job from start to end and list the stages it waits in. Measure latency from the outside, where
the user is, and per stage. Say which part of the code each stage belongs to, so an agent can tell whether its change can
affect a number at all.

## 3. Learn the noise

1. Run the benchmark ten times on one commit, after a warm-up. Note the median and the spread.
2. Compare two copies of that commit as if one were a change. The difference you see is the noise.
3. For a real comparison, alternate old and new (old, new, old, new), so that a busy computer slows both.

A difference within the noise is reported as "no change that we can measure". If the noise is bigger than the change people
would care about, use a longer run, a quieter machine, or a steadier number such as instructions or allocations.

Percentiles need enough samples: at least 100 for the 95th, and 1,000 for the 99th. Otherwise report the median only.

## 4. Say when to measure

Name the paths whose change needs it, and how long it takes. Other MRs say in one line why it doesn't apply.

## Record

- "Performance" in the profile: the numbers, today's values with the machine and commit, the noise, and the paths.
- A repo skill, `measure-change`, with the commands and the table to paste: number, before, after, change, noise, verdict.
