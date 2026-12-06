---
name: design
description: Write a short design for a ticket as sample code - the interface changes (signatures, types, headers, data shapes, config) with no implementation - so a human can see the shape of the change before it is built. Use after the plan and before building, or when asked to sketch the interface or API change for a ticket.
---

# Design

The plan (`SPEC.md`) says what changes and why. The design shows the shape of
the change in code, so a reviewer sees the interfaces before anyone writes the
bodies. Read the plan, the code you will change, and the repo's profile
(`repo_profiles/<name>/PROFILE.md`) first. Use the vocabulary in the
`codebase-design` skill: aim for a small interface over a lot of behaviour, at
a clean seam.

## What to write

Save `tickets/<KEY>/DESIGN.md`. Keep it under about 80 lines; a reviewer
should read it in five minutes.

````markdown
# Design: <KEY> <summary>

## Interface changes

<For each changed or new public function, class, header, CLI flag, config key,
message or schema: a before and after, in the repo's language. Signatures,
types and docstrings only; bodies are `...` (Python) or omitted (C++).>

```diff
-def load(path: str) -> dict: ...
+def load(path: Path, *, strict: bool = True) -> Config: ...
```

```cpp
// include/store/reader.hpp (new)
class Reader {
 public:
  explicit Reader(std::filesystem::path root);
  std::expected<Record, ReadError> read(RecordId id) const;
};
```

## Data

<new or changed data shapes: dataclasses, structs, rows, files; "none" if none>

## Call flow

<a few lines or a small call tree: who calls the new interface and what it
calls; skip if obvious>

## Seams and tests

<the seams the tests will sit at (see the `tdd` skill), one line each>

## Alternatives

<one or two other shapes considered and why not; hard tickets only>
````

Leave out sections with nothing to say. If nothing public changes, the whole
design is one line: "No interface changes: <where the change sits>".

## Rules

- Sample code is a sketch, not an implementation: no function bodies, no
  tests, nothing compiled or committed. It lives in `tickets/<KEY>/`, not in
  the repos.
- Match the repo's style and names, and its type rules (see `type-safety`).
- For a hard ticket with a real choice of shape, try the `codebase-design`
  "design it twice" pattern: two or three different shapes, one after another,
  then pick one and list the others under Alternatives.
- A design that changes a public interface needs a human's approval before
  building, even on an easy ticket. Building follows the approved design; if
  the code shows the design was wrong, stop and say so instead of drifting.
