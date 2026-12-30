# MR habits

How this team writes, labels, assigns and merges its MRs.

## Collect

`python3 -B -m factory.tool survey mrs > tickets/learn-<YYYY-MM-DD>/mrs.txt` counts labels, assignees, reviewers, target
branches and headings in the latest MRs of each repo. Then read each MR template in the repo, `CODEOWNERS`, the CI
jobs that read an MR's title, labels or text, and three whole MRs that were merged without a question.

## Answer

- **Template:** where it is, whether there are several and when each is used. For each question in it: what a good answer
  looks like here, from the MRs. Which parts do people delete or leave empty? Which does a CI job or a bot check?
- **Title and branch:** the pattern, and whether something checks it.
- **Labels:** which ones each kind of change gets, who sets them, and what they start, such as a build or a release.
- **Assignees and reviewers:** who is picked and by what rule: the author, an owner, a rota. Does the tool do it by itself?
- **Merging:** squash, rebase or a merge commit, how many approvals, a merge queue, and who presses the button.

## Record

- "MR format" in each repo's profile: the template's path, what each question wants in a line, the title, labels, assignees
  and reviewers. What differs between branches goes in "Branches and merge order".
- "Required MR sections" only for headings that a merged MR here always has. `gates` stops an MR without them, and the
  list replaces the kit's.
- Whether an agent copies the template or answers it in the kit's sections is the person's choice in Settings, **MR
  Template**. Don't decide it in the profile. Write what a CI job checks word for word, because that holds either way.
