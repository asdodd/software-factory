---
name: performance-principles
description: >
  Language-neutral performance rules for Python and C++ code, prioritized by impact: stop
  waiting in series, avoid repeated work, pick the right lookup structure, derive instead of
  syncing state, and measure first. Use when writing or reviewing code for performance, or when
  asked why something is slow. Distilled from the general rules in an upstream react-best-practices skill.
metadata:
  credits:
    author: Lauren Tan (poteto)
    source: github.com/poteto/noodle
    commit: 82d2921
    note: written for this repo from the ideas in react-best-practices; not an upstream skill
    license: MIT, see licenses/LICENSE-poteto-noodle
---

# Performance Principles

Measure before and after (`cProfile` or `py-spy` for Python; `perf`, a profiler or a benchmark
for C++). A rule that does not move the measurement is not worth the complexity.

## 1. Eliminate waits in series (highest impact)

- **Run independent waits together.** Two I/O calls that don't depend on each other run
  concurrently (`asyncio.gather`, a thread pool, `std::async` or a task system), not one after
  the other.
- **Start early, wait late.** Kick off slow work as soon as its inputs exist; block on it only
  where the result is used.
- **Wait only on the branch that needs it.** Don't fetch or compute something a later branch
  may never use.

## 2. Don't load what you don't use

- Import or link heavy dependencies only where needed; defer optional features until they are
  turned on.
- Initialize expensive singletons once per process, not per call.

## 3. Derive, don't sync

- **Derived values are computed, not stored.** If a value can be computed from others, compute
  it when read (or cache it with a clear invalidation rule) instead of keeping a second copy in
  sync.
- **Do the work where the event happens.** Put logic in the handler for the event that causes
  it, not in a watcher that reacts to the state change afterwards. Chains of watchers are hard
  to follow and run more often than needed.

## 4. Avoid repeated work

- **Build an index for repeated lookups.** Many lookups by key: build a dict or
  `std::unordered_map` once. Membership tests: a set, not a list scan.
- **Cache pure results** that are expensive and called with the same inputs
  (`functools.lru_cache`, a memo table), with a bounded size.
- **Hoist invariants out of loops**: compiled regexes, attribute or member lookups, allocations.
- **Combine passes.** One loop that filters and transforms beats several chained passes over a
  large collection.
- **Cheap checks first.** Compare lengths or sizes before contents; return early once the answer
  is known.
- **Min and max in one pass,** not by sorting.

## 5. Batch work against slow resources

- Batch reads and writes to disks, databases and devices instead of interleaving them one item
  at a time.
- Read configuration and other rarely changing data once, not on every call.

## 6. Don't optimise the wrong thing

- Don't add caching or memoization to cheap expressions; the bookkeeping costs more.
- Prefer copy-free views (`memoryview`, `std::span`, `std::string_view`) for large data, but
  keep immutability where it prevents bugs: correctness first.
