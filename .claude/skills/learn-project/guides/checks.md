# Checks

What must run before an MR, for which change, and in which order.

## Formatters and linters

CI decides, then the repo's config, then what people really do:

1. Take the commands from CI and `.pre-commit-config.yaml`, with their versions. A different version of a formatter
   changes other lines.
2. Run each on an unchanged checkout. If it wants changes there, the repo isn't kept to it: record "only on lines you
   change", and how to do that.
3. Look for two tools that own the same files, and find which one CI believes.
4. Note generated and vendored paths that no formatter may touch.

## Tests

1. List the suites with what each needs, such as a service, data, a GPU or a password, and time each one that runs here.
2. Make a table from paths to tests: "changed `src/parser/`: run `tests/parser`, then `tests/end_to_end/test_report.py`".
   Get it from what the tests import, and from which tests changed in the same commits as which source files.
3. Run the fast suite twice on an unchanged checkout. A test that gives two answers is flaky: name it.
4. Name what CI doesn't run. That is where an MR can be green and wrong, so `evidence` needs it.

## Record

- "Lint and format" and "Test" in the profile, with times. The table goes under "Test" when it is under ten rows.
- Tests that must run but don't in CI: a line in "Skill notes" for `gates`, and a to-do.
