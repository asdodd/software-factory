---
name: type-safety
description: >
  Type safety guidelines for Python and C++. Apply when writing or reviewing typed Python
  (type hints, mypy or pyright) or modern C++: no unchecked casts, validate external data at the
  boundary, model variants as tagged unions, exhaustive matching, and making impossible states
  unrepresentable. Use when the user mentions type safety, narrowing, unions or variants, or asks
  to make types stricter. Adapted from an upstream ts-best-practices skill.
metadata:
  credits:
    author: Lauren Tan (poteto)
    source: github.com/poteto/noodle
    commit: 82d2921
    note: written for this repo from the ideas in ts-best-practices; not an upstream skill
    license: MIT, see licenses/LICENSE-poteto-noodle
---

# Type Safety

Make the type checker (mypy or pyright for Python, the compiler for C++) catch the bug before
it runs. Apply when writing or reviewing code.

| Rule | Python | C++ |
|------|--------|-----|
| No unchecked casts | Avoid `typing.cast` and `# type: ignore`. Each one is a claim nobody checks. If you must, give the reason on the same line. | No C-style casts or `reinterpret_cast`. Use `static_cast` only where the conversion is known safe; prefer a checked conversion (a range check, `gsl::narrow`). |
| Unknown over anything | External data (files, sockets, env, JSON) is `object` until validated. `Any` switches checking off for everything it touches. | Raw bytes and `void*` stay at the boundary. Parse into a typed struct once, then pass the struct. |
| Validate at the boundary | Parse once into a dataclass, `TypedDict` or pydantic model, and reject bad input there. Inner code trusts the type. | Parse once into a value type whose constructor or factory checks invariants, returning `std::expected` or `std::optional` on failure. |
| Tagged unions for variants | A `Union` of frozen dataclasses, each with a `Literal` kind field. No bags of optional fields. | `std::variant` of small structs, or an `enum class` plus data. No struct with flags saying which fields are valid. |
| Narrowing order | Prefer: `match` on the variant, then `isinstance`, then a `TypeGuard`/`TypeIs` function, then a cast. | Prefer: `std::visit`, then `std::holds_alternative`/`std::get_if`, then a checked `dynamic_cast`; never an unchecked downcast. |
| Type guards must check | A `TypeGuard` or `TypeIs` function must actually verify the claim. Name it `is_x` or `has_x`. | A predicate that gates a cast must test exactly what the cast assumes. |
| Exhaustiveness | End a `match` over a union with `case _: assert_never(x)` so a new variant fails type checking. | Use `std::visit` with an overload set and no catch-all, or a `switch` over an `enum class` with no `default` and `-Wswitch-enum` treated as an error. |
| Impossible states | If a bug needs "can this combination happen?", the type is too loose: split it into variants. | Same: if two fields must change together, they belong in one variant alternative. |
| Ownership and mutability | Prefer immutable (`frozen=True`, tuples, `Final`) unless mutation is the point. | Express ownership: `std::unique_ptr` for owners, references or `std::span` for borrows, no owning raw pointers. Mark results that must be used `[[nodiscard]]`. |

## Tooling

- Python: run mypy or pyright in strict mode on changed files; treat a new `Any`, `cast` or
  `type: ignore` as a review finding.
- C++: compile with warnings as errors (`-Wall -Wextra -Werror`, plus `-Wconversion` and
  `-Wswitch-enum` where the codebase allows) and run clang-tidy where the repo has it.
