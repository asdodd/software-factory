---
name: models
description: Find out which models this machine can use, sort them into the light, standard, strong and review tiers in docs/models.md, and propose the update as an MR on this repo. Use when setting the factory up on a new machine, when docs/models.md still has placeholders, when a jam claude launch fails because a model is missing, when asked which models are available, or about once a month.
argument-hint: "[check | update]"
---

# Models

Keep `docs/models.md` true to what this machine can actually run. `check`
reports what changed and edits nothing. `update` (the default) also
proposes the edit.

Do it in this session, batching commands (see `AGENTS.md`). Never print or
record an API key or token: refer to it only by its variable name.

## 1. Find how to list models

Try these in order, and stop at the first one that gives a list:

1. **The recorded command:** "List available models" in `docs/models.md`, if
   it isn't still a placeholder.
2. **`jam`'s own help:** `jam --help`, `jam claude --help`, `jam codex --help`, and any
   subcommand the help mentions for models (`jam models`, `jam list` and
   the like). Read the help, don't guess flags. Note how `jam` picks a model
   and passes a first prompt: that fills in the "Launch command".
3. **The Models API** behind Claude Code, if the session has an endpoint
   and a key in its environment:

   ```bash
   base="${ANTHROPIC_BASE_URL:-https://api.anthropic.com}"
   key="${ANTHROPIC_API_KEY:-$ANTHROPIC_AUTH_TOKEN}"
   if [ -n "$ANTHROPIC_API_KEY" ]; then auth=(-H "x-api-key: $key"); else auth=(-H "Authorization: Bearer $key"); fi
   curl -sS "${auth[@]}" -H "anthropic-version: 2023-06-01" "$base/v1/models?limit=100" \
     | python3 -c 'import json,sys; [print(m["id"], "|", m.get("display_name","")) for m in json.load(sys.stdin).get("data",[])]'
   ```

   An internal gateway may not offer `/v1/models`. If it returns an error,
   say so and move on. For Codex models, use Codex's own model list (its
   help, or `/model` in a session), or OpenAI's `GET /v1/models` with
   `OPENAI_API_KEY`. Record each model as `<agent>:<model id>`.
4. **Ask the person** for the list, or for the command their team uses.

Record the method that worked, word for word, as "List available models".
Then the next run starts there.

## 2. Check they work (optional, cheap)

A listed model isn't always usable by this account. If the list came from
the API, check each model you plan to put in a tier with one request of
`max_tokens: 1`, in one script that prints only `model id: ok` or the error
type. Skip this when `jam` has its own check, or when the person says the
list is enough.

## 3. Sort into tiers

Use `docs/models.md` for what each tier is for. Rank by capability against
cost:

- **Within a family,** the naming says the tier. For Claude: Haiku is light,
  Sonnet is standard, and Opus and Fable are strong. A higher version number
  is newer. Prefer the newest of each, and keep the one before it second, as
  a fallback.
- **Other vendors' models** (if `jam` offers them): place them by the
  vendor's own tiering (mini, flash or small is light; flagship is strong).
  If you can't tell, ask; don't guess.
- **Review:** remove the "never pick" models (Sonnet 5.5 and Opus 5 for now,
  plus whatever the file lists), then pick the most capable model left. It
  must differ from every model in the `standard` and `strong` lists,
  because those build. If that leaves nothing, say so.
- A tier can list a model from the tier above as its last fallback, never
  one from below.
- Keep at least two models in each tier where the machine has them, so the
  `rate-limit` skill has somewhere to hand over to. If the ledger
  (`state/rate-limits.tsv`) shows a model limited often, put it lower in its
  tier's order.

Don't drop a model that's in use from `docs/models.md` just because it
didn't show up in one run. Ask first: the list method may be incomplete.

## 4. Report

Show a short table: tier, the models in order, and what changed since the
file was last checked (added, removed, reordered). Add anything the person
must decide, as numbered questions. For `check`, stop here.

## 5. Update this repo (with the go-ahead)

1. On this repo, branch `ai/models-<YYYY-MM-DD>-<user>` (your
   username on the code tool; check `git ls-remote` that it's free) from the default branch.
2. Edit `docs/models.md`: "Launch command", "List available models", the
   tier table, and the date the models were chosen. Change nothing else.
   Moving stages between tiers is a `retro` decision.
3. Write the MR with the `pr` skill. Under "Why", say what changed and how
   the list was obtained.
4. Show the diff and MR text. Push and open it only after the person's
   go-ahead. Never merge.

If the person needs the new models before the MR merges, they can use them
straight away: print the `jam` command for each tier from the new
values.
