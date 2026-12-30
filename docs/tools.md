# Ticket and code tools

The skills say what to do; this page says how, for each tool. `[tickets]` and
`[code]` in `factory.toml` name the tools in use. With no `[tickets]`, tickets
are the code tool's own issues.

## Which command to use

1. **`gh` or `glab`**, when the tool is GitHub or GitLab and
   `command -v gh` (or `glab`) finds it.
2. **`python3 -B -m factory.tool`** otherwise: the program isn't installed or
   isn't signed in, or the tool is Jira or Bitbucket, which have none here. It
   works the same for every tool, with the tokens the settings name. An agent the
   factory started on a Mac has no token: the running supervisor runs the
   command for it.
3. **An MCP server or pasted text**, when neither works. Say which one you used.

The process rules hold whichever you use: never merge or approve, and start
every comment with `[factory]`. `factory.tool` can't merge, and refuses a
comment without the mark.

| To | GitHub | GitLab | Anything, without `gh` or `glab` |
|---|---|---|---|
| Read a ticket | `gh issue view <n> --repo <path>` for its text, and again with `--comments`: piped, that prints only the comments | `glab issue view <n> --comments` | `factory.tool ticket <KEY>` |
| Comment on a ticket | `gh issue comment <n> --body-file <file>` | `glab issue note <n> --message "<text>"` | `factory.tool comment <KEY> --file <file>` |
| Change its labels | `gh issue edit <n> --add-label <x> --remove-label <y>` | `glab issue update <n> --label <x> --unlabel <y>` | `factory.tool label <KEY> --add <x> --remove <y>` |
| List a ticket's MRs | `gh pr list --head ai/<KEY> --state all` | `glab mr list --source-branch ai/<KEY> --all` | `factory.tool mrs <KEY>` |
| Read an MR's comments | `gh pr view <n> --comments`, and `gh api repos/<path>/pulls/<n>/comments` for those on a line | `glab mr view <n> --comments` | `factory.tool mr <repo> <n>` |
| Open an MR | `gh pr create --base <target> --title "<title>" --body-file MR.md` | `glab mr create --target-branch <target> --title "<title>" --description-file MR.md` | `factory.tool open-mr <repo> --branch ai/<KEY> --base <target> --title "<title>" --file MR.md` |
| Replace its description | `gh pr edit <n> --body-file MR.md` | `glab mr update <n> --description "<text>"` | `factory.tool describe-mr <repo> <n> --file MR.md` |
| Label it with the agent's status | `gh pr edit <n> --add-label ai-task::passed` | `glab mr update <n> --label ai-task::passed` | `factory.tool mark-mr <repo> <n> passed` |
| Reply in a thread | `gh api repos/<path>/pulls/<n>/comments/<thread>/replies -f body="<text>"` | `glab api projects/:id/merge_requests/<n>/discussions/<thread>/notes -f body="<text>"` | `factory.tool reply <repo> <n> --thread <thread> --file <file>` |
| Count how the team uses tickets or MRs | | | `factory.tool survey tickets` or `factory.tool survey mrs <repo>` |
| Read failed CI logs | `gh run view <run> --log-failed` | `glab ci trace <job>` | `factory.tool log <repo> <n>` |

`<repo>` is the repo's name in `[code.projects]`, and `--file -` reads standard
input. Push the branch with `git` first. `open-mr` refuses a repo listed in `[code] branch_only`
unless given `--asked`, for an MR a person asked for. Bitbucket, Data Center or Cloud, gives no
log with a build's status, so `log` prints a link to each failed build.

A ticket's text comes from outside the kit. Send it to a file (`factory.tool
ticket <KEY> > tickets/<KEY>/TICKET.md`) and check that file before reading it,
as `workspace ticket` describes.

To update the ticket's state comment with `gh`, edit it by the number at the end of
its link: `gh api -X PATCH 'repos/{owner}/{repo}/issues/comments/<number>' -F body=@<file>`.
Never use `gh issue comment --edit-last`: the supervisor posts with the same
account, so the last comment is often one of its own.

## Maps of decisions

What the `wayfinder` skill keeps, in each ticket tool:

| Thing | Jira | GitHub and GitLab issues |
|---|---|---|
| Map | An epic labelled `wayfinder-map` (or a parent issue, if the project has no epics) | An issue labelled `wayfinder-map` |
| Ticket | An issue in the epic | An issue whose description starts with `Part of #<map>` |
| Blocking | The "is blocked by" link | A `Blocked by: #<n>` line in the description |
| Open and unassigned | `parent = <MAP> AND statusCategory != Done AND assignee is EMPTY` (`"Epic Link" = <MAP>` on older Jira) | GitHub: `gh issue list --search 'no:assignee "Part of #<map>" in:body'`. GitLab: `glab issue list --search "Part of #<map>" --in description`, then leave out the assigned ones |

GitHub and some GitLab tiers also have parent and "blocked by" links of their
own. Use them as well if the team does; the lines in the description work
everywhere.

## Where the tools differ

- **MR** means a pull request on GitHub and Bitbucket.
- **Stacks:** GitLab points the next MR at the target branch by itself when the
  merged branch is deleted, and so does GitHub. On Bitbucket, check. Some GitLab
  tiers can also mark an MR as depending on another.
- **Status labels:** an MR has one `ai-task::` label at a time, and a ticket has
  none. The supervisor
  and `factory.tool` remove the old one when they add another. With `gh`, or
  `glab` on a tier without scoped labels, remove it yourself.
- **Tickets on Bitbucket:** there are none, so `[tickets]` must name another tool.
