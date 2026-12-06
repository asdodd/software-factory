# Credits

Most skills in `.claude/skills/` come from other people's open-source work. Each
one names its source in a `metadata.credits` block in its own frontmatter. This
page lists them all, along with what we changed.

## Sources and licenses

| Source | Author | Commit | License |
|---|---|---|---|
| github.com/mattpocock/skills | Matt Pocock | `3e16bfa` | MIT, `licenses/LICENSE-mattpocock-skills` |
| github.com/poteto/noodle | Lauren Tan (poteto) | `82d2921` | MIT, `licenses/LICENSE-poteto-noodle` |
| github.com/poteto/how | Lauren Tan (poteto) | `b1ef429` | MIT, `licenses/LICENSE-poteto-how` |
| github.com/anthropics/skills, via poteto/noodle | Anthropic | `82d2921` | Apache-2.0, `.claude/skills/skill-creator/LICENSE.txt` |
| humanlayer/skills `show-me` | Dex Horthy (Humanlayer) | - | credited in `.claude/skills/pr/SKILL.md` |

## Matt Pocock (mattpocock/skills)

| Skill here | Upstream name |
|---|---|
| `ask-skills` | same |
| `codebase-design` | same |
| `diagnosing-bugs` | same |
| `domain-modeling` | same |
| `git-guardrails-claude-code` | same |
| `grill-me` | same |
| `grill-with-docs` | same |
| `grilling` | same |
| `handoff` | same |
| `implement-spec` | same |
| `implement-tickets` | `implement` |
| `improve-codebase-architecture` | same |
| `issue-triage` | `triage` |
| `loop-me` | same |
| `perfect-docs` | same |
| `prototype` | same |
| `session-retro` | `retro` |
| `setup-skills` | same |
| `software-factory` | same |
| `tdd` | same |
| `teach` | same |
| `to-questionnaire` | same |
| `to-spec` | same |
| `to-tickets` | same |
| `two-axis-review` | `code-review` |
| `wait-what` | same |
| `wayfinder` | same |
| `wizard` | same |
| `writing-beats` | same |
| `writing-for-agents` | same |
| `writing-fragments` | same |
| `writing-shape` | same |

## Lauren Tan / poteto (poteto/noodle, poteto/how)

| Skill here | Upstream name |
|---|---|
| `adversarial-review` | same |
| `ast-grep` | same |
| `brain` | same |
| `commit` | same |
| `debugging` | same |
| `execute` | same |
| `interactive-review` | `review` |
| `meditate` | same |
| `oops` | same |
| `performance-principles` | (new, from react-best-practices) |
| `plan` | same |
| `quality` | same |
| `refine` | same |
| `reflect` | same |
| `ruminate` | same |
| `testing` | same |
| `todo` | same |
| `type-safety` | (new, from ts-best-practices) |
| `unslop` | same |
| `worktree` | same |
| `how` | same |

## Anthropic (via poteto/noodle)

| Skill here | Upstream name |
|---|---|
| `skill-creator` | same |

## Our own

`factory-run`, `workspace`, `readiness`, `triage`, `spec`, `implement`, `gates`,
`review`, `multi-repo`, `respond`, `intake`, `retro`, and `pr` (its template is
adapted from Dex Horthy's `show-me`).

## What we changed

The full history is in git: the first upstream commit is the unchanged copy.

- **Renamed** to avoid clashing with our skills or Claude Code's built-in
  commands: `implement` -> `implement-tickets`, `triage` -> `issue-triage`,
  `retro` -> `session-retro`, `code-review` -> `two-axis-review` (Matt);
  `review` -> `interactive-review` (poteto).
  `ask-matt` -> `ask-skills` and `setup-matt-pocock-skills` -> `setup-skills`
  to keep skill names generic. Cross-references were updated to match.
- **Dropped Matt's `pr`**: our `pr` covers the same job and credits the same source.
- **Removed skills that need the internet**: `research`, `find-skills`,
  `codex`, `noodle`, `setup-pre-commit`, `migrate-to-shoehorn`,
  `setup-ts-deep-modules`. Links were removed from the rest.
- **Removed web and non-Python/C++ skills**: `react-best-practices`,
  `frontend-design`, `interaction-design`, `make-interfaces-feel-better`,
  `ts-best-practices`, `go-best-practices`, `scaffold-exercises`, and the UI
  branch of `prototype`. Their useful ideas live on in `type-safety` and
  `performance-principles`, written for this repo.
- **No subagents** (we pay per request; see `AGENTS.md`): removed
  `chief-of-staff`, `claude-handoff` and `noodle-schedule`, which exist only to
  run other agents, and our own `.claude/agents/`. Every skill that spawned
  subagents, agent teams or parallel sessions (`how`, `adversarial-review`,
  `two-axis-review`, `implement-spec`, `execute`, `plan`, `interactive-review`,
  `wayfinder`, `worktree`, `ruminate`, `meditate`, `skill-creator`,
  `codebase-design`, `improve-codebase-architecture`, `grilling`, `ask-skills`)
  now does the same work itself, one step after another.
- **Rewritten**: `adversarial-review` runs its lenses in turn instead of on
  Codex; `improve-codebase-architecture` writes a Markdown report instead of an
  HTML page that loads code from a CDN; `prototype` is logic-only with a
  terminal Python demo; `tdd` examples are pytest and GoogleTest.
- **Removed** helper scripts and Codex `openai.yaml` metadata, and converted
  every file to plain ASCII for the low-to-high transfer.
- **Generic examples**: personal names in examples were replaced (for example
  "Matt decided" -> "the user decided").

Some poteto skills (`execute`, `quality`, `oops`,
`debugging`) were written for the Noodle runner and mention `.noodle/` files.
Noodle itself is not included.
