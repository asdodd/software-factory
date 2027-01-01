---
name: import-rules
description: Keep each repo's code in the parts where it belongs with allow and deny rules on Python imports and C++ includes, checked by a program. Use when setting up a repo, when the import check fails, when asked to stop one area from importing another, or for a recurring look for bad imports inside or across repos.
argument-hint: draft <repo> | check <repo> | audit [<repo>...]
---

# Import rules

A rule in `AGENTS.md` can be missed; a check can't. Each repo keeps its own rules, and
`factory/import_rules.py` in the kit checks them.

## Rules

They are in `.software-factory/imports.toml` in the repo, beside the profile. For a branch-only repo they are in
`repo_profiles/<name>/imports.toml` in the kit; pass that file with `--rules`.

```toml
roots = [".", "src", "libs/*/include"]   # where an import or include is looked up
exclude = ["third_party", "**/generated"]

[[rule]]
from = "src/ui"                          # a folder or file, with everything in it
deny = ["src/db", "psycopg", "boost"]    # paths in the repo, or outside modules and headers
allow = ["src/db/types.py"]              # exceptions
why = "The UI reaches data through src/services. Add what you need there."

[[rule]]
from = "libs/core"
only = ["libs/base"]                     # the only other parts of the repo it may use
why = "core stands on base alone, so that every app can link it."

[[independent]]
between = "src/features/*"               # none of these may use another
why = "Move what two features share to src/shared."
```

`*` stays within one folder and `**` crosses folders. `only` limits what comes from the repo itself; to keep out an
outside library, `deny` it. `why` is printed with each failure, so say what to do instead.

## Check

```
python3 -B <kit>/factory/import_rules.py <clone> --base origin/<target>
```

It fails only for imports the branch adds. What was there already passes, and the target's rules apply too, so an MR
can't loosen its own check. `--all` lists everything, old and new. The profile lists the command under "Lint and
format", so `gates` runs it with `--run`.

When it fails, move the code or use what `why` names. Don't get around it with `importlib`, a copied declaration or a
relative path. If the rule itself is wrong for the ticket, ask the person: a rule is loosened in its own MR, merged
first. Adding a rule needs no sign-off.

## Draft

1. Run `python3 -B <kit>/factory/import_rules.py <clone> --graph` (`--depth 3` for a deeper view). Read the README,
   ADRs and profile for what the parts are meant to be. A quoted include listed as outside the repo means `roots` is
   missing a folder.
2. Write only rules that you can give a reason for. Start with what the code already keeps to: shared code imports no
   app, core imports no interface, features don't import each other, and nothing imports another repo's internals.
   A direction that the graph shows almost only one way is a good one.
3. Run `--all`. Many failures for one rule mean it says how you'd like the code to be, not how it is. Keep it if the
   team wants that: old imports pass with `--base`. Otherwise drop it, and ask in the MR.
4. No rules is a fine answer for a small repo. Add the command to the profile when there are some.

Where the repo already uses a tool for this (import-linter, tach, Bazel visibility, Chromium `DEPS`), keep that tool
and add the rules there instead.

## Audit

For each repo, change nothing:

1. With rules, run `--all`. Group what fails by rule: each group is old debt to work off.
2. Run `--graph`, and read the commits of the last weeks for new directions: a part that imports one it never did, two
   parts that import each other, a feature that imports another, code reaching into a `detail`, `internal` or `_name`
   of a part it isn't in.
3. Across repos: take the other repos' package and header folder names from their trees, and search each repo for
   imports of them. An import of another repo's internals, or in the direction `REPOS.md` says it shouldn't go, counts.
4. Report each pattern once, with files and lines, what to use instead, and the rule that would stop it. Open a
   file before you report it: a folder's name alone proves nothing.

If you can't run the program, read the imports and includes yourself and say that no check was run.
