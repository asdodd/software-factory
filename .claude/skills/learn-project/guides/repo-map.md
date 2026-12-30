# Repo map

What connects the repos, and what that means for a change that touches more than one.

## Find the links

Search every repo of the project for the others' names, package names, image names and artifact names. Look in:

| Kind of link | Where it shows |
|---|---|
| Code | imports, includes, `find_package`, dependency files and their lock files, submodules |
| Build | base images, downloaded artifacts, CI jobs that start another repo's pipeline or use its templates |
| Data | file formats, schemas, messages, API routes and config keys that one side writes and the other reads |
| Checks | a repo that measures, tests or simulates another, such as one of metrics for an app |
| Release | a repo that pins or bundles the others' versions |

Data links are the ones a dependency file doesn't show, so search for the names of fields, topics and routes too.

## For each link, say

- **How it is used:** which functions, files or messages. "Portal calls `render()` and reads `report.json`", not "portal
  uses it".
- **How it is pinned:** a version, a commit, a branch, or nothing. Nothing means that a merge reaches the other side at
  once.
- **What breaks it,** and which check would notice. If none would, that is a to-do.
- **Whether a change here should run the other repo's checks,** and the command. A repo that measures this one belongs in
  `measures`.

## Merge order

Work it out from the pins, not from habit:

- The side that is used goes first when the change only adds. Users follow once the new version can be had.
- A change that breaks its users takes three merges: add the new way, move each user, remove the old way.
- Where users pin a version, name the step between the merges: a tag, a published package, a moved submodule.

Check it against history: find two or three past changes that touched several repos and compare the order they merged in.
Where that differs, ask rather than overrule it.

## Who builds each repo

Another company or team may build some of them. Signs: `CODEOWNERS`, the group the repo is in, the email domains of the
commits (count them; never copy an address), a contributing guide, or a mirror that only gets big imports.

Signs aren't proof, and it decides where the factory may write. Suggest each one to the person as a question: whether it
belongs in `[code] branch_only`. Never set that yourself, and write nothing in such a repo.

## Structure of each repo

In a few lines: its main folders and what each is for, where a change of each common kind goes, what is generated, and
what is copied from another repo. Name folders, not files, because files move.

## Record

`REPOS.md`, in the folder that `repo-profile`, "Where records live" gives for these repos. The factory names it to each
agent that starts, and to the one that looks through a plan, so keep it to what they need:

- One Mermaid `flowchart` of the repos, each arrow labelled with what crosses it.
- A table of the links: From, To, What Crosses, Pinned How, What Breaks It, Which Check Notices.
- The structure of each repo.
- The merge order in each repo's "Branches and merge order", or in `REPOS.md` when it covers several repos.
- Owners in `repo_profiles/shared/OWNERS.md`, once a person has confirmed them.
