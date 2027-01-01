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
| github.com/obra/superpowers, `.claude/skills/diagnosing-bugs/condition-based-waiting.md` only | Jesse Vincent | `522986d` | MIT, `licenses/LICENSE-superpowers` |
| github.com/anthropics/skills, via poteto/noodle | Anthropic | `82d2921` | Apache-2.0, `.claude/skills/skill-creator/LICENSE.txt` |
| github.com/markdown-it/markdown-it 15.2.2, `factory/web/markdown-it.min.js` | Vitaly Puzrin, Alex Kocharin | - | MIT, `licenses/LICENSE-markdown-it` |
| github.com/mermaid-js/mermaid 13.0.0, `factory/web/mermaid.min.js` | Knut Sveidqvist | - | MIT, `licenses/LICENSE-mermaid`; notices of what it bundles are at the top of the file |
| github.com/xtermjs/xterm.js 6.0.0, `factory/web/xterm.js`, `xterm.css`, and its addon-fit 0.11.0, `factory/web/xterm-addon-fit.js` | The xterm.js authors | - | MIT, `licenses/LICENSE-xterm` |
| spec.commonmark.org 0.31.2 examples, `tests/data/commonmark-0.31.2.json` | John MacFarlane | - | CC BY-SA 4.0 |
| humanlayer/skills `show-me` | Dex Horthy (Humanlayer) | - | credited in `.claude/skills/pr/SKILL.md` |

## Matt Pocock (mattpocock/skills)

| Skill here | Upstream name |
|---|---|
| `codebase-design` | same |
| `diagnosing-bugs` | same |
| `handoff` | same |
| `improve-codebase-architecture` | same |
| `domain-modeling` | same |
| `git-guardrails-claude-code` | same |
| `grilling` | same |
| `prototype` | same |
| `tdd` | same |
| `to-questionnaire` | same |
| `wayfinder` | same (rewritten for Jira) |
| `wizard` | same |
| `writing-for-agents` | same |

## Lauren Tan / poteto (poteto/noodle, poteto/how)

| Skill here | Upstream name |
|---|---|
| `ast-grep` | same |
| `performance-principles` | (new, from react-best-practices) |
| `type-safety` | (new, from ts-best-practices) |
| `unslop` | same |
| `worktree` | same |
| `how` | same |

## Anthropic (via poteto/noodle)

| Skill here | Upstream name |
|---|---|
| `skill-creator` | same |

## Our own

`factory-run`, `factory-step`, `workspace`, `readiness`, `triage`, `spec`,
`design`, `implement`, `gates`, `review`, `deploy`, `monitor`, `maintain`,
`multi-repo`, `respond`, `intake`, `retro`, `repo-profile`, `research`, `models`, `rate-limit`, and
`pr` (its template is adapted from Dex Horthy's `show-me`).

## What we changed

The full history is in git: the first upstream commit is the unchanged copy.

- **Renamed** to avoid clashing with our skills or Claude Code's built-in
  commands: `implement` -> `implement-tickets`, `triage` -> `issue-triage`,
  `retro` -> `session-retro`, `code-review` -> `two-axis-review` (Matt);
  `review` -> `interactive-review` (poteto).
  `ask-matt` -> `ask-skills` and `setup-matt-pocock-skills` -> `setup-skills`
  to keep skill names generic. Cross-references were updated to match.
- **Dropped Matt's `pr`**: our `pr` covers the same job and credits the same source.
- **Removed skills that need the internet**: `research` (upstream's web research; our
  `research` is a different, local skill), `find-skills`,
  `codex`, `noodle`, `setup-pre-commit`, `migrate-to-shoehorn`,
  `setup-ts-deep-modules`. Links were removed from the rest.
- **Removed web and non-Python/C++ skills**: `react-best-practices`,
  `frontend-design`, `interaction-design`, `make-interfaces-feel-better`,
  `ts-best-practices`, `go-best-practices`, `scaffold-exercises`, and the UI
  branch of `prototype`. Their useful ideas live on in `type-safety` and
  `performance-principles`, written for this repo.
- **Rewritten or added here:** `skill-creator` is cut to one page, without
  upstream's eval viewer, scripts and grader agents. `wizard/template.sh` is
  written here to the interface upstream's skill describes.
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
- **Removed** helper scripts and Codex `openai.yaml` metadata (the five manual
  skills later got a minimal one back, holding only the Codex invocation policy), and converted
  every file to plain ASCII for the low-to-high transfer.
- **Generic examples**: personal names in examples were replaced (for example
  "Matt decided" -> "the user decided").

- **Consolidated** to cut overlap and skills written for other projects. We
  removed 38 skills and moved their useful parts into the skills we kept:
  - `review` now has the three lenses from `adversarial-review` and the
    separate spec and standards axes from `two-axis-review` (with its smell
    list). It also has the verification check from `quality`.
    `interactive-review` was dropped.
  - `diagnosing-bugs` now has the environment-first checks and the
    anti-patterns from `debugging` and `oops`.
  - `intake` now has the vertical-slice splitting from `to-tickets`.
  - `implement` now has the commit rules from `commit`.
  - `grilling` now records decisions the way `grill-with-docs` did.
  - `worktree` was rewritten for plain git; upstream it drives Noodle's CLI.
  - `wayfinder` was removed in the consolidation, then brought back, rewritten
    for Jira: an epic as the map, labelled child issues, and "is blocked by"
    links. It replaces the tracker doc from `setup-skills` that upstream
    needs.
  - `improve-codebase-architecture`, `to-questionnaire` and `handoff` were
    removed in the consolidation, then brought back as manual side skills.
    They now save to `tickets/` instead of `/tmp` or the current directory,
    and architecture findings become tickets through `intake`. The batch
    `retro` reads transcripts, an idea taken from `ruminate`.
  - The `git-guardrails-claude-code` hook script is now written out inside
    the skill.
  - Removed with nothing moved: the Noodle `brain/` memory system (`brain`,
    `reflect`, `meditate`, `ruminate`, `refine`, `todo`); Noodle's runner
    skills (`execute`, `plan`, `quality`, `oops`, `testing`, `debugging`); Matt
    Pocock's tracker workflow (`setup-skills`, `issue-triage`, `to-spec`,
    `to-tickets`, `implement-spec`,
    `implement-tickets`); article writing (`writing-beats`,
    `writing-fragments`, `writing-shape`, `perfect-docs`); and personal
    session tools (`ask-skills`, `session-retro`, `loop-me`,
    `teach`, `wait-what`, `grill-me`, `grill-with-docs`, `software-factory`,
    `interactive-review`, `two-axis-review`,
    `adversarial-review`, `commit`). They are all in git history.
