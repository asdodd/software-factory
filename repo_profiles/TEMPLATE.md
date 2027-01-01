# Profile: <name>

<!--
Copy to .software-factory/PROFILE.md in the repo. For a repo in the kit's [code]
branch_only, copy to repo_profiles/<name>/PROFILE.md in the kit instead, where <name>
is the repo's directory under repos/. Keep each section to a few lines. Leave a section out rather than
guess; an empty section means "use the kit's default". Mark anything not yet
confirmed by running it or asking the team with "(unverified)".
-->

Repo: <clone URL>
Default branch: <main>
Last checked: <YYYY-MM-DD> at commit <short sha>
Owners: <team or people who confirm changes to this profile>

## Build

- Full: `<command>`
- Fast or incremental: `<command>`
- One target: `<command with a placeholder for the target>`
- Needs: <toolchain versions, env vars, services>
- Time: full <N> min, incremental <N> min (last measured <YYYY-MM-DD>)

## Test

- Full suite: `<command>` (about <N> minutes; run it in the background)
- One test: `<command with a placeholder for the test name>`
- Slow, flaky or environment-dependent tests: <names and what to do>
- Quick subset: `<command>` (about <N> seconds; what it covers)

## Speed

What makes work in this repo faster. Leave it out until a run finds
something; `retro` adds to it.

- Build tree: <yes, if full builds are slow enough to build while editing; the build dir to keep warm>
- Compiler cache: <ccache or sccache, if installed, and how to turn it on without editing build files>
- Prebuilt dependencies: <repos this one builds against that a ticket rarely changes, and how to point at a shared build>
- Other tips: <whatever saved time here>

## Hardware

What a computer needs. Leave it out when any computer will do.

- Build, unit tests, full tests, run: <for each: GPU needed, optional or not used; memory; disk>
- Without that machine: <what still runs, which CI runner has it, and the command a person runs>

## Performance

- Numbers that matter: <name, unit, which way is better, limit if there is one>
- Today: <value, spread between runs of one commit, machine, commit>
- Measure when these change: `<path>`

## Lint and format

- `<command>` (auto-fixes: yes or no)
- Import rules, if there is an `imports.toml` beside this file: `python3 -B <kit>/factory/import_rules.py . --base origin/<target>`
  (`<kit>` is the factory's folder; see the `import-rules` skill)

## Run

- How to run it locally: `<command>`, with sample input <path>

## Deploy

- How it ships: <pipeline on merge to main | release tag | package | manual install>
- Environments, in order: <test, staging, production>
- Who may deploy: <team; may the agent run the commands after a go-ahead? yes or no>
- Commands or pipeline: `<command or pipeline name>`
- Rollback: `<command or steps>`; what cannot be rolled back: <migrations, sent messages>

## Monitor

- Signals: <log paths, metrics, job results, error rates, dashboards a person checks>
- How to read them: `<commands>`
- Normal looks like: <baselines>
- Watch for: <how long after a deploy>

## MR format

- Template: <"kit pr template", or a path such as .gitlab/merge_request_templates/Default.md, or the sections listed below>
- What it asks: <each question of the template, and what a good answer is here; which parts a CI job or a bot checks>
- Title: <style, for example "[KEY] Short summary">
- Labels or reviewers: <what to suggest; the person still approves>

## Required MR sections

The headings every MR description must have; `gates` checks that each is there.
They take the place of the kit's `pr` template list. Leave the section out to
keep the default.

- `<heading, without the ##>`

## Plans and decisions

Leave this out to use the `spec` skill's defaults: the plan is posted as a
ticket comment, and no ADRs are written.

- Plan for approval: <ticket comment | another place the team names>
- ADRs: <the repo's own path such as docs/adr/, or "profile" for docs/adr/
  beside this file>
- Vocabulary: <the repo's own GLOSSARY.md, or "profile">
- Group profiles: <repo_profiles/<name>+<name>/ directories that cover this
  repo, if any; repo_profiles/shared/ always applies>
- Product or design docs to read: <Confluence space or page, if any>

## Branches and merge order

- Target branch: <main>
- Merge order with other repos: <for example "after shared-config">

## Guard check

Results of the guard's check for this repo (see the kit's docs on the guard), shared with the team.

- Declined (marked files; never open or edit): <paths>
- Cleared body mentions: <the clear command and what it covers, for example --path 'repos/<name>/src/*' "copyright headers">, by <role>, <YYYY-MM-DD>

## Protected paths

Paths to treat as protected on top of the kit's list. A profile can add
protected paths, never remove them.

- `<path>`

## Conventions

Rules the review should enforce here that the repo does not write down
itself.

- <rule>

## Gotchas

Things that went wrong before, so they do not go wrong again.

- <what happened, and what to do instead>

## Skill notes

Additions to a kit skill for this repo only, one line or a few per skill.
They add to the skill; where one conflicts with it, the note wins for this
repo (but never over the process rules or the gates). A note can also name a repo
skill, a longer procedure in `skills/` beside this file.

- `tdd`: <for example "integration tests go in tests/integration and need the fixture DB">
- `review`: <...>
