# Review session on a different model

A model reviewing its own work shares that work's blind spots. So the
`review` stage runs in a **separate session that you start**, on a model
that didn't write the code. The build session stops first, so only one
agent runs at a time (see `AGENTS.md`).

## Setup (fill in on the machine that runs the factory)

The `<...>` values below are placeholders. Replace them the first time the
kit runs on the remote machine, and update them whenever the available
models change.

- **Launch command:** `jam claude <flags that pick the model> "<first prompt>"`
  <how `jam` chooses a model and passes a first prompt: fill in>
- **List available models:** `<command>`
- **Never pick** (the models that build, plus any the team rules out):
  - Sonnet 5.5
  - Opus 5
- **Review model:** `<model id>` (chosen `<YYYY-MM-DD>`)

**Choosing the review model:** list the available models, remove every
model on the "never pick" list, and pick the most capable model left (the
provider's current flagship, not a small or fast tier). Record it above with
the date. If nothing is left after the removals, say so, and review on the
build model in a fresh session instead.

## How a review runs

1. The build session finishes `test` and stops. It prints the command to
   start the review, with the ticket key filled in:

   ```
   jam claude <flags for the review model> "/factory-step review <KEY>"
   ```

2. You start that command yourself. An agent never starts another agent.
3. The review session reads only `tickets/<KEY>/` and the diff, applies the
   `review` skill, and writes `REVIEW.md`, including the reviewer model. It
   then prints the next step: `publish`, or `build` if a finding blocks.
4. Continue in any session with `/factory-step next <KEY>`.

**Not set up yet** (the placeholders are still there): the review runs on
the same model in a fresh session (`/clear`, then
`/factory-step review <KEY>`), and `REVIEW.md` says so.
