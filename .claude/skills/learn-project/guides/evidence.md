# Evidence

What an approver has to see in an MR here to press approve without running it themselves.

## 1. Learn from past approvals

Read the last 20 merged MRs, and those that were closed or took the most rounds:

- What did reviewers ask for that wasn't there? Each thing asked for twice is evidence that should be there from the start.
- What did they look at before approving: a picture, a number, a test, a diagram?
- What went wrong after a merge, and what in the MR would have shown it? Look at reverts and quick fixes.
- Who approves? A user, an operator, a maintainer and a safety reviewer each need something else.

Little history means the person's answer counts more. Mark the rest `open`.

## 2. Make the table

One row for each kind of change this repo really gets, from its history. For example:

| Change | The approver asks | Evidence | From |
|---|---|---|---|
| A page | Does it look right, also on a phone? | Two screenshots, before and after | `show-change` |
| The hot path | Is it slower? | The table with the noise | `measure-change` |
| A file format | Can the others still read it? | The users' checks, and the merge order | `repo-map` |
| A refactor | Does anything behave differently? | "240 cases compared, all equal" | `show-change` |

Each row answers one question. Leave out evidence that no approver would miss: a long MR gets read less.

## 3. Choose pictures and diagrams

- **Which Mermaid diagram,** if any, for which row: states for a lifecycle, a sequence where the order between parts
  matters, a flowchart for steps, an entity diagram for a schema. Name the parts by this repo's own words
  (`flow-diagram`). Say when to draw none.
- **Pictures:** how they are made here, and where they go. Find out how this code tool takes a picture in a description, and
  try it once in a draft that the person has agreed to. Don't commit pictures to the repo to show them. Where an agent
  can't post one, save it, and name its place under "For you to do".
- Check that a picture holds no names, keys or customer data. Use made-up data.

## 4. Try it as the approver

Take one merged MR for two of the rows, and write its evidence as the table says. Read only that, not the diff. Could you
approve? What would you still ask? Fix the table until the answer is nothing.

## Record

- Headings that every MR needs: "Required MR sections" in the profile. Keep to those that always apply, because `gates` stops
  an MR without them, and once this list exists, it replaces the kit's.
- The table: a repo skill, `mr-evidence`, named in "Skill notes" for `pr` and `review`, so that the review asks for the same
  things.
