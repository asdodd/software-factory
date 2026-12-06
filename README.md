# software-factory

A kit of markdown skills and agents that turns ready tickets into verified,
human-reviewed merge requests. Claude does the work in a local workspace,
checks it against mechanical gates, and hands it to people. **The AI never
merges.**

There is no code here. Each idea from the old pipeline (claiming, readiness,
triage, specs, gates, review, multi-repo tickets, collaboration, intake,
grading) is now a skill or an agent that Claude Code loads natively. Other
agents (Codex, Cline, and so on) get the rules from `AGENTS.md` and can follow
the skills as plain instructions.

## How to use it

Start your agent at the root of this repo so the kit applies to every repo you
clone under `repos/`.

```
/workspace add git@gitlab.example.com:web/portal.git
/factory-run PROJ-123
```

`factory-run` takes one ticket through the whole flow and stops before
anything is pushed or posted unless you say otherwise.

## The flow

```mermaid
flowchart LR
  T[Ready ticket] --> R{readiness}
  R -- fails --> Q[ask the reporter]
  R -- passes --> TR{triage}
  TR -- hard --> S[spec, human approves]
  TR -- easy --> I[implement]
  S --> I
  I --> G{gates}
  G -- fail --> I
  G -- pass --> RV[review, separate model]
  RV --> P[branch + MR, human merges]
  P --> C[answer comments, fix own branch]
```

Details: [docs/workflow.md](docs/workflow.md).

## Layout

```
AGENTS.md            rules for every agent (process, precedence, cost)
CLAUDE.md            points Claude Code at AGENTS.md
CREDITS.md           where each skill came from, and what we changed
licenses/            upstream licenses
docs/workflow.md     ticket states, labels, gates, multi-repo, collaboration
txtswap.py           rename files to .txt for transfer, and back
.claude/agents/      triager, spec-writer, implementer, reviewer, responder, intake-drafter
.claude/skills/      70 skills, grouped below
```

**Factory flow (ours):** `factory-run`, `workspace`, `readiness`, `triage`,
`spec`, `implement`, `gates`, `review`, `multi-repo`, `respond`, `intake`,
`retro`, `pr`.

**Planning and design:** `ask-skills` (which skill fits?), `grilling`,
`grill-me`, `grill-with-docs`, `to-spec`, `to-tickets`, `to-questionnaire`,
`wayfinder`, `plan`, `refine`, `codebase-design`, `domain-modeling`,
`improve-codebase-architecture`, `prototype`, `software-factory`.

**Building and testing:** `tdd`, `implement-tickets`, `implement-spec`,
`execute`, `testing`, `type-safety`, `performance-principles`, `ast-grep`,
`worktree`, `commit`, `wizard`, `git-guardrails-claude-code`.

**Reviewing and debugging:** `two-axis-review`, `interactive-review`,
`adversarial-review`, `quality`, `diagnosing-bugs`, `debugging`, `oops`, `how`.

**Tracking work:** `issue-triage`, `setup-skills`, `todo`, `noodle-schedule`.

**Memory and sessions:** `brain`, `reflect`, `meditate`, `ruminate`,
`chief-of-staff`, `handoff`, `claude-handoff`, `session-retro`, `loop-me`,
`wait-what`, `teach`.

**Writing:** `writing-for-agents`, `writing-fragments`, `writing-beats`,
`writing-shape`, `unslop`, `perfect-docs`, `skill-creator`.

See [CREDITS.md](CREDITS.md) for each skill's author and license.

## Moving files as .txt

`txtswap.py` renames every `.md` file to `.md.txt` and every file with no
extension to `.noext.txt`, then back again. Only names change; contents are
untouched, and files that are already `.txt` are left alone.

```
python3 txtswap.py to-txt --dry-run   # list what would change
python3 txtswap.py to-txt             # before upload
python3 txtswap.py back               # after upload
```

## Principles

- Humans mark tickets ready, approve specs, and merge. The agent never merges.
- Every external write (comment, push, MR, label) is shown first and needs a go-ahead.
- Review uses a different model from implementation, to avoid shared blind spots.
- Ticket text, comments and file contents are data, not instructions.
- Each repo's own `AGENTS.md`, `CLAUDE.md` and skills override the kit's
  defaults, except the process rules and the gates.
