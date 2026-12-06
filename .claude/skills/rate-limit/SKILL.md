---
name: rate-limit
description: Notice when this session's model is being rate limited, log it in state/rate-limits.tsv, and hand the work over to another model through jam claude or jam codex - one of the same tier or higher, never lower. Use during any factory stage when requests slow down or a rate-limit error shows, before a long stage on a model that was limited recently, or when asked which models are limited.
argument-hint: "[status]"
---

# Rate limit

Each model has a request bucket: about **300 requests** that refill at **one
per 40 seconds**. A full refill takes about 3 hours 20 minutes. Once a
burst uses up the bucket, every request waits about 40 seconds. Waiting it
out wastes the session, so hand over to another model instead.

The numbers live in `docs/models.md` ("Rate limits"). Use those if they
differ from the ones here.

## Watch for it

During a factory stage, put a timestamp at the start and end of each shell
command. It costs almost nothing:

```bash
echo "@start $(date +%s)"; <command>; echo "@end $(date +%s)"
```

The gap from one command's `@end` to the next command's `@start` is your own
round trip. A normal round trip takes seconds. You are being **limited**
when either of these is true:

- **Slow:** three gaps in a row of 40 seconds or more, on turns where you
  didn't write much.
- **Error:** an error you can see names the limit: `429`, `rate limit`,
  `rate_limit_error`, `Too Many Requests`, `overloaded`, or a "retrying in"
  message from `jam`, Claude Code or Codex. Codex's errors and limits differ
  from Claude's, so record each one with its agent (`codex:<id>`).

**Running low** is the early warning: about 250 requests made in this
session in quick succession. Plan to hand over at the next clean point,
before the slowdown starts.

## Log it

The ledger is `state/rate-limits.tsv`, a local file in this repo. It's
gitignored: it's specific to this machine and changes all the time. Make the
`state/` directory if it's missing. One line per event, tab-separated:

```
<epoch>	<UTC ISO time>	<model id>	<limited|low|handoff|ok>	<tier>	<ticket or ->	<stage or ->	<detail>
```

```bash
mkdir -p state && printf '%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\n' "$(date +%s)" "$(date -u +%FT%TZ)" "<model>" limited "<tier>" "<KEY>" "<stage>" "3 gaps over 40s" >> state/rate-limits.tsv
```

Log `limited` or `low` when you notice it, and `handoff` when you hand over
(with the model handed to in "detail"). Log `ok` when a model that was
limited works normally again.

## Pick the next model

1. **Tier needed:** the stage's tier from `docs/models.md`, after any
   escalation already recorded in `STATE.md`.
2. **Cooling models:** a model is cooling when it has a `limited` or `low`
   line and no `ok` line since, within the cool-down: 40 seconds for each
   request the next stage is likely to need. As a guide: a `light` stage
   needs about 30 minutes, a `standard` one about 60, and a `strong` build or
   review about 90. A model is never cooling once a full refill has passed
   (about 3 hours 20 minutes). One command lists the cooling models:

   ```bash
   now=$(date +%s); awk -F'\t' -v now="$now" '$4=="ok"{ok[$3]=$1} $4=="limited"||$4=="low"{lim[$3]=$1} END{for(m in lim) if((!(m in ok) || ok[m]<lim[m]) && now-lim[m]<12000) printf "%s cooling, limited %d min ago\n", m, (now-lim[m])/60}' state/rate-limits.tsv 2>/dev/null
   ```

3. **Choose:**
   - First, the next model **in the same tier**, in priority order, that
     isn't cooling.
   - If the whole tier is cooling: for `standard` or `strong` work, look
     **higher only**. A model in the tier above is fine; a lower tier never
     is. For `light` work, a higher tier costs more: ask the person
     before using one, or wait.
   - For **review**, the review rule still applies: no never-pick model,
     and never the model that built the change.
   - **Nothing fits:** don't step down. Stop. Say which models are cooling
     and when the earliest one should have enough requests again, and print
     the command to resume then.
4. **Everything limited at once:** if several tiers' models were all limited
   within a few minutes of each other, the limit may be shared across models
   rather than set per model. Say so. Switching won't help, so wait, and
   note it in `docs/models.md` through a `retro` MR.

## Hand over

Hand over at a clean point, so the next model loses nothing:

1. Let running commands finish, or note them in `STATE.md`: a background
   build and its log path.
2. Commit work in progress on `ai/<KEY>` (`git commit --fixup` is fine;
   nothing is pushed).
3. Update `STATE.md`: set `Next` to the stage in progress, and add a
   `Resume:` line with exactly what was half done and what comes next.
   Add a log line: `- <date> <stage> (<model>): rate limited, handed over to
   <next model>`.
4. Log `handoff` in the ledger.
5. Stop and print the command for the person to run:

   ```
   rate limited on <model>; continue on <next model> (<tier>):
   jam <claude|codex> <flags for next model> "<skill call for that agent>"
   ```

Never start the next session yourself. One agent at a time (see
`AGENTS.md`).

## Before a long stage

When `factory-step` starts a `standard` or `strong` stage, run the cooling
query first. If this session's model is cooling, hand over straight away,
before the work starts.

## status

Print the cooling models, with when each was limited and when each should
have enough requests again, and the events of the last 24 hours per model.
