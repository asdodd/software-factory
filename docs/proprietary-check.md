# Proprietary check

We don't read proprietary information.
Before any file from outside this kit is opened, rendered, summarized or copied, it is checked.
A hook enforces this in Claude Code: the agent can't skip it.
The check prints only labels (`MARKING`, `BODY`, `UNCHECKED`, `CLEAR`) and the names of the parts, pages or paths that matched, never the text, so running it doesn't read the file.
It is the same check and guard as proposal-factory's: `hooks/` is identical in both kits except `proprietary-scope.conf`, so keep them in step.

## What it applies to

**Checked**: every file that comes from outside this kit:
- the cloned repos under `repos/` (and the branches checked out in `worktrees/`);
- a ticket's text and attachments: `tickets/<KEY>/TICKET.md` and `tickets/<KEY>/attachments/`;
- emails and files handed over for `intake`, and anything else the person gives you.

**Not checked** (the word "proprietary" appearing in these means nothing):
- this kit's own files: everything tracked in this repo, including `AGENTS.md`, `docs/`, `.claude/skills/`, `repo_profiles/` and `licenses/`;
- files the kit writes: `state/`, and the agent's own files in `tickets/<KEY>/` (`STATE.md`, `QUESTIONS.md`, plans, designs, review notes);
- build output in `builds/`, which is made from repo files that already passed.

The exact rules are in `hooks/proprietary-scope.conf`.

## How it is enforced

`.claude/settings.json` registers `hooks/proprietary-guard.py` as a Claude Code `PreToolUse` hook.
Before every `Read`, `Grep` and `Bash` call it:
1. works out the files the call would touch: the file read, the folder searched, and every existing path written in the shell command;
2. skips the ones `hooks/proprietary-scope.conf` exempts (the kit, the agent's own ticket files, `state/`, `builds/`, system folders);
3. checks the rest with `hooks/proprietary-check.sh`, and remembers the result, so a file is checked once until it changes. It keeps 8 bytes for each file that passed and a line for each document with a finding, at most 4 MB of each;
4. holds back each file that has a `MARKING`, is `UNCHECKED`, or has a `BODY` mention nobody has cleared, and tells the agent which files and where, never the text.

A `BODY` mention is let through when the file is an exact copy of a version of one of the kit's own files on its `main` branch, as last fetched from `origin`. So other clones of this kit don't hold up a command. A copy with any change is held back, and so is a version that is only on another branch.

Holding back means one of two things:
- **The command runs without the file.** So it is for a shell command, also when it names the file. It runs in a sandbox: `sandbox-exec` on a Mac, bubblewrap (`bwrap`) on Linux. Opening the file fails there, whatever program tries, and the other files can be read. The agent is told which files are missing from its result.
- **The call is blocked.** So it is for `Read`, `Grep` and `Monitor`, and for a shell command on a computer without a sandbox that works (below).

`git diff` and `git show` leave the held file out and show the rest. The guard adds that to the command, after it ran it once itself and found the word nowhere in the files it would show. A command with only these, `cd`, and programs such as `head` needs no sandbox, so it also works in a review and on Linux without `bwrap`.

A command that runs without files also can't:
- read the git history of a repo with a held file, since that could show the file. `git status`, `git log` without file contents, `git diff` and `git show` still work when nothing else in the command could read the history: no scripts, variables, `$( )` or parentheses;
- read a folder with more than 50,000 files outside the kit, or one whose check takes over a minute, other than the files and folders the command names (on Linux it stays blocked);
- change the guard's files or the agent settings. That's why such a command may name them beside a `>` or an `rm` (on Linux it stays blocked);
- on Linux, leave a program running in the background;
- start or update the factory, whose agents would then have no sandbox of their own;
- on a Mac, run a program that needs more rights than you have, such as `sudo`, `top` or `crontab`. `ps` works.

On Linux, install bubblewrap (`sudo apt install bubblewrap`). Newer Ubuntu versions also need to allow it to make a sandbox: [an AppArmor profile](https://code.claude.com/docs/en/sandbox-troubleshooting.md#add-an-apparmor-profile-for-bubblewrap). Until `bwrap --dev-bind / / --unshare-pid --proc /proc true` works, such commands are blocked.

Claude Code matches permission rules against the command as the guard changed it, so a rule could miss it.
A command is therefore blocked, not changed, if a deny or ask rule could match it: the kit's (`factory/merge_rules.py`), those in the kit's and your own Claude settings, and those of the factory's run.
So is every command that needs the sandbox in a run that may use only some Bash commands, such as a review.
A rule given only on the command line of a session you start yourself isn't seen.

It also keeps the agent from changing the guard: writes to `hooks/` or `.claude/settings*.json` fail, and it blocks any command that mentions the clearances, the guard's state (`~/.config/proprietary-guard/`) or `proprietary-clear`.
The person changes those themselves.
When a ticket asks for a change to the guard, an agent may make it in that ticket's worktree of this kit and open an MR, which does nothing until a person merges it.

The guard needs `python3` (standard library only); the check needs `unzip`, `awk`, `sed`, Poppler (`pdftotext`, `pdfinfo`), LibreOffice (`soffice`) for legacy formats, `ocrmypdf` for scanned PDFs, `tesseract` for images and `markitdown` for `.msg`.
A missing tool shows as `UNCHECKED`, and that result isn't kept, so the file is checked once the tool is installed.

`tesseract` is optional. `git add` and `git commit` take an image without it, since they show nothing of it; `factory.gates` checks the images of a branch before its pull request. Install it when an agent has to read an image.

## Check up front

Scan a repo right after cloning it, and again after a `sync` or `pull` (the cache means only changed files are checked again); scan a ticket's text and attachments after saving them:

```
python3 -B hooks/proprietary-guard.py --scan <file-or-folder>... [--all]
```

It prints a count and the `MARKING`, `UNCHECKED` and uncleared `BODY` files (50 of each unless `--all`), or `CLEAR`.
The guard lets this command through and its results fill the cache.
To check one file by hand without the cache, `hooks/proprietary-check.sh <file>` prints its labels.

## Clearing a body mention

Only the person clears, in their own terminal (the script refuses to run inside an agent session, and the guard blocks the agent from running it):

```
hooks/proprietary-clear.sh <file> "why it is ordinary text"       # one file, by its SHA-256
hooks/proprietary-clear.sh --path '<glob>' "what this covers"     # every file whose full path matches,
                                                                   # e.g. --path 'repos/acme/src/*' "copyright headers"
```

Clearances go to `~/.config/proprietary-guard/clearances.tsv` with who and when.
A file cleared by SHA-256 needs clearing again if it changes.
A `MARKING` or `UNCHECKED` file can't be cleared.

## What the result means

| Result | Meaning | Do |
|---|---|---|
| `MARKING` | "Proprietary" is in a slide master or layout, a header or footer (watermarks live there), document properties or a sensitivity label, the top or bottom three lines of a PDF page longer than eight lines, or an email's subject or label. | **Don't read it.** No opening, extracting, rendering, copying into a repo, summarizing or quoting. Tell the person the file name and where the marking is. Record it as declined (below). Don't copy it anywhere. |
| `BODY` only | The word is in the content (often harmless, e.g. an RFP telling offerors how to mark proprietary data). | Don't read it yet. Tell the person which parts or pages matched and ask whether it is a proprietary marking. A marking: decline as above. Ordinary text: the person clears it with `hooks/proprietary-clear.sh` (above), then go ahead; record it (below). |
| `UNCHECKED` | Part of the file couldn't be checked (encrypted, damaged, unknown type, tool missing, embedded object). | Don't read it. Tell the person what couldn't be checked; install the tool or get a readable copy, then check again. |
| `CLEAR` | No match. | Go ahead. |

The person can't waive a `MARKING` in chat.
If they believe the file is cleared for use, they supply a copy that no longer carries the marking, and that copy is checked like any other.

## Recording decisions

The guard trusts only each person's own clearances (`~/.config/proprietary-guard/clearances.tsv`).
So the team can see them, record decisions about a repo in its profile (the `repo-profile` skill), section "Guard check":
- **declined** paths (`MARKING`): never open, render or edit them; treat them as protected paths too;
- **cleared** body mentions: the `hooks/proprietary-clear.sh` command used, who ran it and when.
  A teammate who agrees runs the same command in their own terminal.

A clearance covers only what it names.
A new `BODY` hit outside it, found after a sync, goes back to the person.

For a ticket's text or attachments, record declined and cleared files in `tickets/<KEY>/STATE.md`.

## Limits

The guard is a strong guard against slips, not a guarantee, so the rule in `AGENTS.md` still applies on its own:
- It reads text, not pictures: a marking drawn as an image can slip through.
- In a shell command it sees the paths written in it. The text after the `-c` or `-e` of a shell, Python, Node, Perl or Ruby counts too, wherever that program is in the command. A path hidden in a variable, built by a script, or in a script's own file is not seen.
- A folder named in a shell command is checked only when the command can read file contents (`grep`, `cat`, `find`, `cp -r`, `python` and similar); `cd`, `git -C` and `ls` don't trigger it.
- A folder you `cd` into is left out only when everything else in the command names things or reads files it names (`ls`, `git status`, `cat notes.md`, `| head`). After anything else that reads, it is checked.
- A path in the text of `echo`, `printf` or a `git commit`, `gh` or `glab` message is not checked, unless the command also has a substitution, a redirect to a file, a `<`, a group or loop, or a pipe into anything but `head` or `tail`. Folders above the kit (`/`, your home folder) are not walked. Nor are folders outside it with more than 50,000 files: they are blocked, or withheld on a Mac (above).
- It runs only in Claude Code. In another agent (Codex), follow the procedure by hand: `--scan` before reading, and the person clears.
- What `git diff` and `git show` leave out is judged by the held files on disk and the word. A part of an older version that doesn't have the word, under a name the file no longer has, can show.
- If the guard itself fails, it blocks the call (fails closed). If `python3` is missing, the hook can't run and Claude Code lets the call through, so keep `python3` installed.

If you see a proprietary marking on a rendered page or slide, stop, close it, and treat the file as `MARKING`.
