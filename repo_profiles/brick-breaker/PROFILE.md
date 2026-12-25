# Profile: brick-breaker

Repo: git@github.com:asdodd/brick-breaker.git
Default branch: main
Last checked: 2026-12-24 at commit 8d23499

## Test

- Before pushing: `npm run check` (the tests, then a build that writes nothing)
- Full suite: `npm test`

## Build

- Full: `npm run build`

## Branches and merge order

- Target branch: main
- To update a ticket branch, merge `origin/main` into it; don't rebase (the history is merge commits).

## Gotchas

- Sibling tickets often conflict at the end of `test/game.test.js`, where each
  adds tests. Keep both blocks, and close the branch's last test with `});`,
  which the conflict leaves shared.
