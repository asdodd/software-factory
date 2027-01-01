# Software factory: design suggestions

Dec 20, 2026 · @Alex

## Summary

Build the supervisor and handoff layer first: ticket state must outlive any agent session, and the kill switch, sandbox and knowledge records all hang off that split. This doc collects suggestions for the air-gapped, classified factory, on top of the existing pipeline (intake, triage, spec, implement, review, verify, CI/CD, monitoring).

Constraints: the factory runs offline on a classified network, with a government-cloud model endpoint, and is built against simulators before it sees real tickets. Code is Python, pluggable, with external connections set in config files and features turned on by config or a command-line argument. Code stays minimal: the kit supplies the core, and the factory's agents design what else they need.

Priority order:

1. Separate ticket state from session state; a supervisor reconciles the two.
2. A persistent global kill switch that the supervisor checks before any start or restart.
3. A structured handoff file per ticket, so any agent can resume work.
4. Knowledge records the code does not carry: ADRs, glossary, customer decisions.
5. A workspace-provider interface now, with a true sandbox behind it later.

Deferred until the factory is further along: intake injection defense and skill supply chain controls (see Deferred items).

The sections after Decided and Still open are background and roadmap. Where they differ from Decided, Decided wins.

## Decided

- Review agents can be spawned by either the ticket agent or the supervisor.
- Customer decisions live in the software factory, in the cross-repo profiles, until a later decision moves them.
- Contributor tokens reuse the existing technology on the air-gapped side.
- Every change has a human gate. Agent status shows on the MR, as the labels ai-task::passed, ai-task::failed and ai-task::needs-attention.
- The session tool is tmux when installed, otherwise GNU screen.
- The supervisor is systemd user units with linger around a stateless reconciler. The reconciler is a plain command, which a timer or a custom daemon can run. `factory.supervisor watch` (`factory/loop.py`) is the long-running one: it runs the same pass every minute, and looks for news between passes.
- On a machine without systemd, such as a Mac, `factory/local.py` starts and stops the supervisor, the board and the agents instead, from the same folder. Everything runs from the kit's own checkout, so nobody works in it: every change to the kit is made in a worktree, and `python3 -m factory update` stops the factory before it pulls. If the pulled version doesn't come up and finish a pass in time, the version before runs again and the person is told why, in the terminal and on the board (software-factory-229). If the files change while it runs, the board lists that under Factory Issues.
- Agents linger: each claimed ticket gets a systemd user service (`factory-agent@<KEY>`, enabled so it survives reboots) that sleeps until the ticket's inbox has events. The model is called only on a wake. Each wake resumes the ticket's saved session; when there is none, or it is lost, a fresh session rebuilds from `STATE.md` and `handoff.json`.
- One run takes a ticket from start to open MR. The runner then starts a separate review agent, in its own session on its own model, which comments on the MR and changes nothing. It works in the ticket's own clones and runs no tests, lint or builds; a small throwaway script outside them may prove one suspected fault. The factory compares the clones before and after each review run (commit, branches, changed and untracked files, worktrees; ignored files don't count), logs any change and tells the work agent, and reverts nothing itself. Its findings wake the work agent, which resumes the session it built the change in. A review with no findings wakes nobody. The review is adversarial: it sets out to prove the change wrong, starts from the ticket and the diff in a fresh session, and is not told to read the builder's notes. A second review runs only when the first found something blocking, or when a person asked for a major change, and it resumes the first review's session. `max_reviews` (default 2) limits them, except those that follow a person's request. An easy ticket gets no second review by itself, and one without a readable difficulty counts as hard. A person sets the default model and effort of each step (triage, plan, build, review); the reviewer may be a small one. Two switches, off by default, let the factory pick from the person’s ranking by a ticket’s difficulty and by what is left of the limits (`docs/models.md`). Steps on different models or efforts are separate runs of the one work session.
- After that only news wakes the work agent: comments, ticket edits, a failed CI run, a conflict. News is held until it has been quiet for `quiet_minutes` (default 10) and CI has finished, up to `max_hold_minutes` (default 240). What `user` or `people` write is not held, so a person gets a fast answer; for everything else fewer requests matter more. A conflict is not held either: resolving it starts CI again, so waiting for the current run saves nothing. Review findings wait for CI, but not for quiet.
- The factory never closes a ticket: a person does. Once every MR is merged and nothing is left to do, the agent runs once more, its service is turned off and Clean Up runs by itself, while the ticket stays open with `ai-claimed` on it, so nobody claims it again (`[supervisor] finish_merged`, on by default). It goes on when a pushed branch has no MR or it waits for an answer. What Clean Up keeps stays on the card.
- When the ticket is merged, its agent runs once more, in the session it built the change in. It lists what a person should clean up, which the ticket's Clean Up card shows, and looks back on the kit. The ticket is retired after that run, or after four hours if the run can't finish. A halted ticket, and one a person drives, is retired at once.
- A ticket needs no repo label or field. A `Repo:` line in its text says where to start, and a ticket with one is claimed only if `[scope]` `repos` lists every repo on it. An issue without that line starts in the repo it lives in, and `Repo: any` says that this repo means nothing. Its agent picks the repos when none is named, and may also change any other repo in `[code.projects]`. After each run, every repo that `STATE.md` lists is tracked with the ticket: its MR, CI, conflicts and comments. A repo without an address there can't be tracked: the agent asks before pushing to it, and the card names it.
- A ticket's retro notes a lesson and opens no MR. Lessons are files in the state folder, so Clean Up leaves them. When new ones wait, one run a day (`[supervisor] lesson_hours`) collects them into one MR, only while no ticket waits for an agent. The run pushes its branch, and the factory opens the MR and only then marks the lessons taken. That MR belongs to no ticket, needs no go-ahead, and each person's factory opens its own. A person still merges it (software-factory-330).
- A change to this kit that a ticket's retro proposes at once, because it is serious, is tracked like any other repo of that ticket: same `ai/<KEY>` branch, on the same card, until it is merged or closed. The kit's address comes from its own git remote, so it needs no entry in `[code.projects]`, as long as the same tool hosts it. The agent opens that MR without a go-ahead; a person still merges it.
- The supervisor watches CI, not the agent. It learns each repo's usual duration from passed runs and looks again when a run should be done, right after an agent's run, and every five minutes once CI has ended, since a person can run it again. A pass wakes nobody: the supervisor labels the ticket and says it is ready.
- An agent may push its `ai/` branch, open its MR and comment there without a go-ahead. It never merges or approves an MR and never closes a ticket. The runner denies the usual commands for that whatever `factory.toml` says, but a pattern can be got around, so the accounts' own rights are the real limit (`docs/isolated-environment.md`, Layer 1).
- `reviewer` marks a comment by someone who can push to the MR's repo and, when `[scope]` `reviewers` lists any, is on that list. It can ask for changes to that MR's code; only `from_person` can approve or instruct.
- If a ticket waits on a person, the supervisor posts what it needs, once. After `max_auto_wakes` runs (default 10) without a person, it stops and asks.
- Events leave the inbox only after a wake succeeds. A failed wake is retried with backoff; after `max_failures` in a row (default 5) the supervisor asks a person, whose next comment starts it again.
- At most `max_agents` agents are awake at once, default 1, because the model provider charges per request (see AGENTS.md), and at most `max_per_model` of them on one model (default 0, no limit of its own); sleeping agents cost nothing and don't count. Each works on its own ticket, in its own clone of each repo (`worktrees/<KEY>/<name>`), which the runner makes before the run (`factory/workspaces.py`), so tickets share no branches, git settings or locks. When an agent is free, tickets with an open MR go first, then the most urgent, then the one that has waited longest (`factory/turns.py`). `max_tickets` (default 5) caps how many tickets are claimed and not finished at once, picked or claimed automatically; the board shows how many are. Tickets in a person's own conversations are extra, and one can be handed over even when the factory is full. Reviewers start after the ticket agent stops. Only a human raises these limits, in config.
- A ticket can need several repos; one agent works all of them, with one `ai/<KEY>` branch and one MR per changed repo (the `multi-repo` skill). `halt --repo` stops any ticket known to touch that repo. Until an agent has listed its repos nothing blocks it there, so every run is told which repos are halted. An `ai/<KEY>` branch or MR in any of its repos counts as taken; for a ticket that names none, a branch in any repo does.
- Tickets and code are chosen separately, in `[tickets]` and `[code]`, so any ticket tool goes with any code tool. With no ticket tool set, the code tool's own issues are the tickets. Each tool is one adapter that also checks its own setup, listed in `factory/services.py`; nothing else in the factory names a tool.
- The supervisor claims only inside a configured scope: the ticket projects and repos listed, in one of three modes: `mine+unassigned` (default, tickets assigned to you or to nobody, which it then assigns to you), `mine` (only those assigned to you) or `any` (also tickets assigned to someone else, who stays the assignee). With no scope set, it claims nothing; halting still works. It never claims a ticket with `ai-claimed` or an existing `ai/<KEY>` branch or MR.
- A person picks which ready ticket is claimed next, from the board's Up next list (`claim = "pick"`, the default). With `claim = "auto"` the supervisor claims the most urgent ones by itself. `max_tickets` limits both. Up next and the board's columns are sorted by the ticket's priority, in the order Jira gives its priorities, and a ticket whose priority isn't known goes last; tickets don't block each other, so nothing tracks that.
- An agent owns its ticket until every MR is merged, the ticket is closed with no open MR, deleted, or released by a person, who uses Release Claim on the board (`factory.supervisor release`), removes `ai-claimed` or untracks it. The factory never gives a claim up by itself, halted or not. Release Claim stops the agent, removes the factory's labels and says so in a comment; if the tracker doesn't answer, each pass tries again. With `claim = "auto"`, a ticket released that way waits until a person claims it. A heartbeat older than `lease_minutes` (default 15) gets the agent restarted, at most `max_restarts` times (default 3) unless it stayed up for a whole lease in between; after that the supervisor sets `ai-task::needs-attention`, comments, and still keeps the claim. A ticket on which nothing failed and nothing moves is found by the board (`factory/stalled.py`): it highlights one that should go on by itself after `stuck_minutes` (default 60), and one that waits for a person after 24 times that. It reads local files only and changes nothing; the factory's own looks at CI don't count as something happening.
- A claim is a `[factory] claim:` comment. The first claim since its owner's last `[factory] released:` wins; a supervisor that finds an earlier claim backs off. A claim that never got its `ai-claimed` label expires after `lease_minutes`.
- Each reconcile polls the tracker for changes on claimed tickets (comments, MR notes, ticket edits, failed pipelines, conflicts) and puts them in the ticket's inbox, which wakes its agent. A pass runs every minute, and looks at everything about a ticket every `poll_minutes` (default 2). Between passes, `watch` reads local files every second and tends the ticket that changed, and every `look_seconds` (default 10) asks each project what changed and tends those tickets; with nothing claimed it only passes, every `idle_look_seconds` (default 60). Every GET is conditional, so on GitHub an unchanged answer costs nothing. Near a tool's request limit, or when told to wait, it slows down and says so on Factory Issues. Each factory keeps its own offset, so several on one machine don't ask at once. Each look also reads the newest commit on each repo's default branch, and when it moved, whoever merged, that repo's tickets are checked for conflicts at once. The code tool knows an MR's conflicts; for a pushed branch without one, the supervisor merges it with the default branch in a bare copy of its own (`factory/mirror.py`), if the repo is cloned under `repos/`. None of this calls a model. Every comment an agent or the supervisor posts starts with `[factory]`, or `[factory review]` for a review's findings; those don't wake it. The review agent posts nothing: it writes `REVIEW.md`, and the supervisor posts the block in it, each text once. It calls an MR approved only when the block approves and names that MR's commit as reviewed; otherwise it says the review didn't cover the MR, and the ticket isn't called ready. What the guard or the code tool refuses isn't posted, and the ticket isn't called ready. A review run may edit only the ticket's folder and may not push or post, where the agent's program has the flags for that (`review_only` and `review_never` in `[agent]`). Everything else does, the person's own comments included, even though agents post with the person's account. Only comments by `user` and `people` in the scope can approve or instruct; the rest are data.
- A person wakes an agent with `python3 -m factory.supervisor prompt <KEY> "<text>"`, which puts the text in its inbox.
- A ticket has only the labels `ai-ready` (a human hands it over), `ai-claimed` (the lock) and `ai-complete` (every MR is merged, and a comment says which). A person's other factories list what is complete from that label and comment. Its open MRs carry one `ai-task::` status. ai-task::passed means only that the agent’s checks passed, never that a human approved.
- The structured handoff is `tickets/<KEY>/handoff.json`; `STATE.md` stays the readable view of the stage.
- The supervisor code is a minimal Python package, `factory/`, in this repo. `supervisor.py` plans each pass and holds the commands; claiming (`claims.py`), starting and stopping agents (`lifecycle.py`), news from the tracker (`watcher.py`), a person's own conversations (`conversations.py`) and what the board shows (`reports.py`) are its parts.
- The supervisor, the runners, the hook and the board share nothing but files. `factory/store.py` is the only module that names those files and lists their fields, and a test fails when another one does.
- The vocabulary file is GLOSSARY.md: glossary, ubiquitous language and acronyms in one file. The kit never uses CONTEXT.md, because the name doesn’t say what the file holds.
- Halting stops the agents and keeps their tickets claimed. Resuming starts each agent again in the same session, where it stopped. Both use only local files, so they work while the tracker is down. A halt flag that can't be read halts everything.
- The halt flag lives in `control_dir`, outside the workspace. The agent's systemd unit mounts it read-only; full protection needs a separate account for the supervisor.
- An agent resolves its MR's conflicts with the target branch itself, on its own branch, and asks only when an accepted ADR or customer decision is in the way or the tests keep failing. The MR's "Merge conflicts" section says what it did, and a resolution with major consequences goes at the top as a warning and in a comment on the MR. A person still reviews and merges.
- Each merge can make a repo's other MRs conflict again, so conflicts are handed out one at a time per repo: to the highest priority, then the ticket claimed first, and only when no other MR there could merge without a person's help. The other cards say which MR they wait for. A person's message lets a ticket's conflict go ahead of its turn. A conflict whose solution changed what the code does gets one more review, whatever `max_reviews` says.
- An MR has no size limit. One ticket is one MR per repo; a stack only when a person asks for it. A repo someone else owns, such as a subcontractor's, can be listed in `[code] branch_only` in the settings, by itself or through its group or project (`team/contractors/`): agents push the branch there and open an MR only when a person asks.
- The mechanical gates are code (`factory/gates.py`), and an exception needs a reason that is printed. Judgement stays in `review`.
- Factory evals started: `evals/cases/` holds replayed bugs and traps, scored by `factory/replay.py`. Run them before changing a skill or model.
- The workspace interface is `factory/sandbox.py`: create, run, snapshot, destroy, plus a prebuilt image per repo.
- A conversation a person started passes to the factory in one of two ways. If the person asked it to make a ticket for the work and its MR is open, that counts as the go-ahead, and the agent says it is handing over. Otherwise the agent asks, and a yes in the chat is enough. Until then the supervisor may watch the ticket, but never starts or wakes an agent on it, however long the conversation is idle.
- If the person keeps typing in a conversation after its handover, that takes the ticket back: the agent says so and the supervisor returns to watching. If the factory's agent is mid-run, the conversation says so and waits for that run to end. Handing over again then needs a yes in the chat. A review that the person's takeover stopped doesn't count: it runs again after the handover, and the next reviewer is told that a person prompted the implementer, so it reads the files again.
- A Claude Code hook that runs when the person sends a message may take a handed-over ticket back and refresh the heartbeat. It makes no model requests and ignores the factory's own runs. The ticket that builds it may add it to `.claude/settings.json` and `hooks/`, and leaves the proprietary guard unchanged. Codex conversations follow a written rule instead.
- A tracked conversation has a session record like an agent's, with a `driver`. Work with no ticket yet gets a `DRAFT-` key, which the supervisor never looks up. Tickets a person drives don't count towards `max_tickets`. Halting one blocks its handover, and ends a factory run still in progress, but leaves the conversation alone. Handing over needs a ticket inside the scope.
- `factory/board.py` shows tracked work as a terminal table, a page served to this machine, or one self-contained HTML file. Showing it reads only local files, with the standard library alone, and calls no model or tracker. Only the served page also runs `factory/check.py`, every 5 minutes, every 30 seconds while something is wrong, and at once when the settings change: it looks for missing settings and tokens, and has each tool's adapter ask whether it answers and shows each project and repo. A problem is shown only once it has lasted 10 seconds, and one from a pass only once two passes in a row had it; until then the page says it is checking. Lights at the top right show whether each tool and agents can be used; for agents that means their programs are installed and no run has found them signed out. No command asks how an account is signed in: a run that ends because the program is signed out says so (`factory/sign_in.py`). Such a run counts as no failed run, and until one works, one run at a time tries again, 5 minutes apart. The page shows what it finds in a window that stays until the person closes it with its X, then in a list at the top until it is fixed. That list also has the last pass's errors and says when passes have stopped; an error about one ticket is only on its card, or on its Up Next row before it is claimed. The table has one text entry. On the served page, a clicked ticket opens to show its details, links to the ticket, to each of its MRs and to each pushed branch that has no MR yet (such as one in a subcontractor's repo), and its own text entry. View Full Context slides a panel in from the right with the ticket's plan, design and whole conversation, where the person can reply, or approve what waits for approval; the bar at the top halts and resumes everything, and filters the page. A sidebar, which expands to show names next to its icons and the kit's version (its commit's date and ID), switches between the dashboard, Up Next, which lists every ready ticket, shows how many are claimed, and claims one (opening it has the supervisor list them again if the list is over a minute old, and a claim that fails says why in a window), Completed Tickets, the list of closed tickets kept in `state/done/`, Models, which lists every model the provider reports with its limits, and Factory Issues, which lists what is wrong with the factory itself now. Above the columns is what each chosen model has left of the limit it is closest to. It shows limits on requests, on tokens or of a subscription, one of them at a time, as `[limits]` says or the provider reports. The supervisor gets them on each pass from the provider itself, as `[limits]` says, never by asking a model. A Claude subscription's 5-hour and weekly limits are shown only as Claude Code's status line last reported them; when there are none to show, the board says which it is: nothing reported yet, a report that can't be read, or limits that have started again since. Nothing is counted or estimated. A typed line becomes one `factory.supervisor` command, so it counts as the person's word. The page updates in place with its own script, and no other script can run on it. The served page needs a link with a random token, new each time. Both also show each ticket's title and its status in the tracker, and each agent's latest message, cut to 200 characters on the card, from the logs Claude Code keeps in `~/.claude/projects` and Codex keeps in `~/.codex/sessions`. The guard hasn't checked those texts, so `--html` and piped output, which an agent could read, leave them out. A log in a shape the board doesn't know, or one Codex has compressed, shows none.
- Recurring tasks belong in this board, on its Recurring Tasks page. Each person sets their own: what to look for, which repos, when (every so often, on days of the week, or only by hand), how many finds may wait, and whether it produces suggestions (the run can only read), branches, or draft MRs. A ticket is made only by the person's button, or for a task set to draft MRs. The tasks are in `recurring.json` in the control folder; a run has no ticket, takes a turn only while no ticket waits for one, and obeys the halt flag.

## Still open

- [ ] Trace storage: confirm the proposal under What else to track, including the retention period and who may read traces.

## Supervisor lifecycle

The ticket, not the agent, decides when work ends. A supervisor polls the ticket every couple of minutes, reconciles it against what is running, and retires the agent’s service once the ticket is closed and no MR is open. The board then keeps the ticket under Needs You as a cleanup task, which lists the worktrees, ticket files and merged or closed MRs’ branches it left, until a person marks it cleaned, or presses Clean Up.

Clean Up deletes by rules in code, with no model call. A commit may go when it is on the main branch or in a merged MR; a merge into another `ai/` branch counts only once that branch’s work has reached the main branch. A clone also stays for a stash, uncommitted or untracked files, or an ignored file that looks like a person’s own, and a branch on the host stays if it moved on, has an open MR or never had one. Whatever can’t be shown to be safe is kept, with the reason. The computer that made a ticket’s clones is recorded in the factory’s own state and is not posted on the ticket.

The Mermaid version of the lifecycle diagram, which renders in GitLab, is under GitLab version below.

The lifecycle is the same whether a user started the agent by prompt or a service picked the ticket up. A user can ask a prompt-started agent to become a lingering service, so it survives box shutdowns.

### GitLab version (Mermaid, top to bottom)

Paste this into a GitLab markdown file. The edge numbered 6 in `linkStyle` is the kill path; update that number if edges are added or reordered.

```mermaid
%%{init: {'theme': 'base', 'themeVariables': {'fontFamily': 'Inter, Arial, sans-serif', 'fontSize': '14px', 'lineColor': '#9a9a8f'}, 'flowchart': {'curve': 'basis', 'nodeSpacing': 60, 'rankSpacing': 36, 'padding': 14}}}%%
flowchart TB
    A["Ticket tagged<br/>ai ready"] --> B["Claim ticket<br/>with a lease"]
    B --> C["Start agent<br/>and reviewers"]
    C --> D["Work, and poll<br/>for news"]
    D --> E{"Ticket closed,<br/>no MR open?"}
    E -- no --> D
    E -- yes --> F["<b>Retire service</b><br/>linger unit removed"]

    K["<b>Halted flag set</b><br/>stop all, keep claims"]
    K -. halts pollers and agents .-> C

    classDef step fill:#ffffff,stroke:#9a9a8f,stroke-width:1.5px,color:#1f1f1f,rx:8,ry:8
    classDef decision fill:#ffffff,stroke:#9a9a8f,stroke-width:1.5px,color:#1f1f1f
    classDef done fill:#e6f0fb,stroke:#2f76d2,stroke-width:2.5px,color:#1f1f1f,rx:8,ry:8
    classDef kill fill:#fbe9e9,stroke:#d03b3b,stroke-width:2.5px,color:#1f1f1f,rx:8,ry:8

    class A,B,C,D step
    class E decision
    class F done
    class K kill

    linkStyle 6 stroke:#d03b3b,stroke-width:1.5px,stroke-dasharray:5 5
```

- **Ticket state and session state are separate.** One published design [rejects tying them together](https://deepseekv4pro.com/guides/deepseek-superagent-domain-model), because that ties completion to whether a model process is alive.
- **Reconcile, don’t just poll.** OpenAI’s Symphony spec [aligns what is running with what should be running](https://gyliu513.github.io/jekyll/update/2026/05/07/openai-symphony.html), even when a human changes the ticket out of band.
- **The supervisor confirms retirement.** The agent can request it; the supervisor checks that the ticket is closed with no open MR, then removes the service.
- **Heartbeat and lease.** Each agent writes a heartbeat about once a minute, asleep or awake. A heartbeat that stops means the agent died, not that it gave up the ticket: the supervisor restarts it and keeps the claim.
- **Survive shutdowns.** Run each agent as a systemd user service with linger enabled, started and stopped through the supervisor.
- **One ticket, or several.** An agent can own one ticket or a set, and stays up until every ticket in its set is closed.
- **Spawn reviewers.** The ticket agent or the supervisor starts review agents; each is bound to the same ticket and retired with it.

### Human gate and status labels

Every change needs a human approval before it merges, whatever the agent’s status. Enforce this in GitLab, not in agent behavior: protected branches, merge approval rules that require a human, and approval by the MR author or committer disabled, so no agent account can approve or merge.

| Label | Meaning | Next step |
| --- | --- | --- |
| ai-task::passed | The agent’s checks passed and the evidence is attached | A human reviews and merges |
| ai-task::failed | The checks failed or the agent stopped | A human triages or reassigns |
| ai-task::needs-attention | The agent passed most checks but not all, and the gaps are listed on the ticket | A human decides whether the gaps matter |

Scoped labels (the double colon) are mutually exclusive in GitLab, so an MR carries one status at a time. Check that your GitLab tier supports scoped labels.

## Kill switch and human control

The kill switch is a persistent halted flag that the supervisor checks before it starts, restarts or respawns anything. Without it, lingering services and replenishing pollers bring back whatever you stopped. A ticket whose record can't be read is stopped by any halt that could be meant for it: everything, its key, or any repo. It keeps its claim and its slot, the supervisor reports it on every pass, and the other tickets go on.

| Scope | Effect | Cleared by |
| --- | --- | --- |
| One ticket | Stops that ticket’s agent and its reviewers; the factory keeps the claim | Human, or the ticket owner |
| One repo | Stops all agents on the repo and pauses its intake | Human |
| Everything | Stops all agents, pollers and reconcilers; disables lingering units | Human |

Stop sequence:

1. Set the halted flag.
2. Stop the pollers and the reconciler, so nothing new starts.
3. Ask running agents to checkpoint (write the handoff file), with a short grace period.
4. Terminate the agents, then disable their services and linger units.
5. Keep the ticket claims, so that resuming goes on where the work stopped.

The flag, the supervisor units and the service files must sit outside agents’ write access. No agent can clear the flag or edit its own unit.

### Joining and steering a live session

- Run each long-lived agent in a terminal multiplexer session, so a human can attach and watch or edit. The session adapter uses tmux when it is installed and falls back to GNU screen, which is already on the box (attach with screen -x). Attach as the agent’s own unix user, and use the inbox queue, not screen’s input injection, for prompts from other agents.
- Give each agent an inbox queue for injected prompts. This is safer than typing into the terminal, and it is auditable.
- Log every human injection and override in the ticket trace, with user and timestamp, so reviewers can tell human decisions from agent decisions.

### Status for other agents

Publish a read-only state record per ticket: stage, last heartbeat, next step, linked PRs. Other agents read it and never write it.

## Sandbox roadmap

Define a workspace-provider interface now and ship weak isolation behind it, so a true sandbox drops in later without touching the pipeline. The interface needs four calls: create a workspace for a ticket, run a command in it, snapshot it, destroy it.

| Phase | Isolation | What it gives |
| --- | --- | --- |
| Interim | One git worktree per ticket; one unix user per agent; systemd hardening (NoNewPrivileges, ProtectSystem, PrivateTmp, network allowlist) | Separate files and processes per ticket; network limited to the endpoint, Jira and GitLab |
| Interim | Credentials injected per task by a broker, never left in the environment | A leaked environment holds no standing tokens |
| Target | Per-task rootless container or microVM built from a versioned template, no standing network, destroyed at teardown | Reproducible, disposable workspaces; a compromised task cannot reach the next one |

A vendor write-up on defense development describes this target shape: development on a self-hosted platform inside an air-gapped network, with [every environment defined as a Terraform template](https://coder.com/blog/ai-agent-security-sovereignty-defense). Treat that as a reference for the template idea, not a product pick.

## Knowledge records

Keep three kinds of record in version control, because agents cannot ask anyone why something is the way it is. Each repo holds its own; cross-repo records live in the factory.

| Record | Holds | Binding on agents |
| --- | --- | --- |
| ADR | A technical decision the team made: context, decision, consequences, alternatives rejected | Accepted: yes. Proposed: context only. Superseded: history only |
| GLOSSARY.md | The canonical domain words, acronyms and system names, one definition each, plus synonyms that must not be used | Yes, for names in code, tickets and specs |
| Customer decision log | A requirement, waiver, clarification or accepted risk decided outside the team | Yes, until its owner supersedes it |

### Rules for agents

- Each ADR carries a status field. If a task conflicts with an accepted ADR, the agent stops and raises it instead of working around it.
- Agents can follow a decision rigidly even after it is obsolete, so superseded ADRs name their successor and AGENTS.md points to ADRs instead of restating them.
- State each rule once, in the record that owns it, and cross-reference it elsewhere.
- Write an ADR when a future developer could undo a choice without knowing why it was made.

### Customer decisions

Track them separately from ADRs. An ADR is a choice the team owns; a customer decision is a choice someone else owns, and agents must not treat it as a preference. Each entry holds:

- what was decided, by whom, and on what date;
- a pointer to the source (email, meeting record) instead of a paste;
- an owner and a review date;
- links to the tickets, specs and tests that depend on it.

On the classified side, store a short summary at the right marking plus the pointer, and keep the full source where it already lives. These entries also give requirements traceability from customer decision to spec, code and test.

### Where a fact goes

Write a fact down only if the code cannot say it. Pick the strongest home that fits:

| Kind of fact | Home | Why |
| --- | --- | --- |
| Behavior a machine can check | Test, type or lint rule | Fails when it goes wrong, so it cannot rot silently |
| Why a choice was made, and what was rejected | ADR | The code shows what was chosen, never what was ruled out |
| Vocabulary | One GLOSSARY.md per repo | Agents then use the team’s words instead of guessing jargon |
| A decision someone outside the team owns | Customer decision log | Agents must not treat it as a preference |
| What one ticket is meant to do | The ticket and its spec, closed with the ticket | Useful until merged; stale afterward |
| Anything else | Not written | Nothing checks it, and agents trust it eagerly |

GLOSSARY.md holds the ubiquitous language too. Matt Pocock’s [public skills repo](https://mattpocock-skills.apposters.com/) builds a vocabulary file through its grill-with-docs skill so agents decode project jargon, and reports that a shared vocabulary also cuts verbosity. Keep acronyms and the avoid-these-synonyms list as sections of that file.

### What agents should not write

Stale documentation misleads agents more than missing documentation does. Agents read it eagerly and trust it, and [in one test agents often noticed two docs disagreeing and still followed the wrong one first](https://developer.microsoft.com/blog/do-inconsistent-docs-hurt-ai-coding-agents/). Pocock’s stated worry is that [stale documentation misleading future agents](https://finance.biggo.com/news/e7209c094224b09c) outweighs the value of keeping historical specs.

- **Code comments that restate behavior.** Nothing fails when a comment is wrong. An agent that sees a [comment and code that disagree](https://dev.to/newellpaul/comments-considered-harmful-3oc2) may pick the comment and rewrite the code to match. Enforce this in code, not in a prompt: a check on the added lines of every diff rejects any comment except tool directives, license headers, and a short why-comment that links an ADR or ticket. The same check blocks comments that explain a deletion, such as a note saying what was removed or why; that history belongs in the commit message and PR description. The check runs in the agent workspace and again in CI, and agents cannot edit it or its configuration.
- **How-tos and walkthroughs in the repo.** If a how-to is worth having, generate it from the code on demand, or keep it where the harness denies agents read access (an enforced path ignore, not a request in a prompt).
- **Per-ticket specs and PRDs after the ticket closes.** Keep the intent in the ticket, and keep the durable form of the acceptance criteria in tests.
- **Auto-generated summaries of the codebase.** They duplicate what the code already says and drift from it.

Any prose that does stay agent-readable carries an owner and a last-verified date, and CI checks that the code elements it names still exist. A [recent study](https://arxiv.org/html/2606.09090) found stale code references in agent instruction files in 23.0% of 356 repositories.

### More records worth having

- **Constraints and invariants** the code does not show: accreditation boundaries, interface timing, platform quirks, and why each rule exists. Write them like ADRs.
- **Ownership map.** Who owns each service, who approves what, and who to ask. No agent can infer this from code.
- **External interface agreements.** The schema lives in code, but who may change it, and with whose approval, does not.
- **A short statement of engineering values**, such as how the team judges module design and test strategy. Pocock describes agents as memoryless collaborators that need [explicit values](https://finance.biggo.com/podcast/c9cefb3cd9ae513d). Keep it to a page.
- **Lessons promoted into checks.** When an incident or review teaches something, add a test or lint rule instead of a paragraph of advice.

### Where records live

A repo’s profile and records live in the repo, in `.software-factory/`, so they change in the same MR as the code and everyone who works there has them. A branch-only repo’s (a subcontractor’s) stay in the software factory, in `repo_profiles/<name>/`, and nothing of the factory’s is written in that repo. The repo’s own is read first, then the factory’s. An MR can’t loosen its own checks: the gates read the rules from the target branch. Cross-repo decisions live in the software factory, in their own profiles: one shared profile for decisions that apply to every repo, and one group profile per set of repos that share decisions. If the factory later runs fully on AI, the cross-repo profiles move to a dedicated decisions repo, because those decisions belong to no single repo. That is the planned move to a more complex structure; the profile layout below is chosen to make it a copy.

| Scope | Home | Holds |
| --- | --- | --- |
| One repo | That repo’s `.software-factory/` (branch-only: `repo_profiles/<name>/` in the factory) | GLOSSARY.md, repo ADRs, constraints, the environment manifest |
| More than one repo | Shared profile for all repos, or a group profile named for the repos it covers | Cross-repo ADRs, customer decisions, external interface agreements, ownership map |

Rules that keep the two tiers consistent:

- Each decision has a stable ID and an `applies-to` list of repos. Profiles link to decisions by ID and never copy their text.
- A repo record may refine a cross-repo decision but never contradict it. A lint check flags conflicts.
- Generate each profile’s list of applicable decisions from the `applies-to` fields, so nobody maintains it by hand.
- Use the same file names and relative paths for records in both places, so a move is a copy.
- Agents can propose changes to the cross-repo profiles through a merge request. Only humans accept them.
- When a cross-repo decision changes, the factory files a ticket in each repo it applies to.
- Each profile records the repo commit it was last verified against, and the verify step checks that code paths named in the profile still exist.

## What else to track

The field’s common finding is that each new agent session starts with [no memory of what came before](https://anthropic.com/engineering/effective-harnesses-for-long-running-agents), so continuity has to live in artifacts. Track these per ticket unless noted.

| Item | Purpose | Notes |
| --- | --- | --- |
| Handoff file | Goal, current state, next step, evidence so far | Structured, not free text; a [recent study](https://arxiv.org/html/2606.02875) measures how costly it is for a successor agent to resume interrupted work |
| External effects log | Comments posted, branches pushed, PRs opened | Lets a resumed agent avoid repeating a side effect |
| Acceptance list | Each criterion with pass or fail | Starts all failing; flips only on verified evidence |
| Failed approaches | What was tried and rejected, and why | Stops new sessions repeating dead ends |
| Attempt records | Agent, branch, model, skill versions, start, outcome | Keeps attempts separate from the ticket |
| Verification evidence | Commands run, test output, code paths exercised | Stored with the PR |
| Cost per ticket | Tokens and time by stage | Needed for the contributed-token model |
| Stage metrics | First-try pass rate, rework count, time in each stage | No eval harness needed; the trace-grading job can compute them |
| Environment manifest | Offline mirrors, tool versions, how to build and test with no internet | Per repo; saves every agent rediscovering it |
| Human overrides | Who approved, injected, killed or reopened what | Audit trail |

### Trace storage

Start with append-only files on the box, written by the harness and never by the agent. Move to a shared queryable store later, when more than one box writes traces.

| Layer | Holds | Where | Keep |
| --- | --- | --- | --- |
| Event log | Commands, tool calls, exit codes and diffs per attempt, as JSON lines | One directory per ticket, on a dedicated path outside agent workspaces | Until the ticket closes plus the retention period; compress at close |
| Model transcript | The full conversation | Same directory, with tighter access | A shorter period; it is the largest and most sensitive layer |
| Ticket summary | Outcome, evidence links, attempt count | A comment on the ticket and the MR | With the ticket |

- The agent cannot edit or delete its own trace.
- Traces hold code and command output, so give them the same classification marking and access controls as the repos.
- Keep a small index (ticket, attempt, outcome, cost, stage) so the grading job queries it instead of scanning files.
- Do not store full traces in GitLab or Jira. Link to them from the summary comment.

## Deferred items

Two items are parked on purpose. Each has a trigger for picking it back up.

| Item | What it covers | Revisit when |
| --- | --- | --- |
| Intake injection defense | Treat email and ticket text as data; authenticate senders; scope tokens per task; split the agent that reads untrusted text from the agent that can push | Before email intake goes live |
| Skill supply chain | Review, sign and version shared skills; pin versions per repo; catalog every skill and tool an agent can reach | Before skills are shared across the team |

## Sources

Read from search excerpts as of 2026-12-20, not from full pages.

- [Effective harnesses for long-running agents](https://anthropic.com/engineering/effective-harnesses-for-long-running-agents), Anthropic Engineering
- [Handoff Debt: the rediscovery cost when coding agents take over interrupted tasks](https://arxiv.org/html/2606.02875), arXiv
- [Coding agents love decision records](https://oreilly.com/radar/coding-agents-love-decision-records/), O’Reilly Radar
- [Agents love decisions](https://duncandavidson.com/agents-love-decisions), Duncan Davidson
- [OpenAI Symphony summary](https://gyliu513.github.io/jekyll/update/2026/05/07/openai-symphony.html), reconciliation of running agents against ticket state
- [Super-agent domain model](https://deepseekv4pro.com/guides/deepseek-superagent-domain-model), ticket state kept separate from session state
- [Six agentic development rules that survived 2026](https://jduncan.io/blog/2026-11-11-six-agentic-development-rules-that-survived-2026/), guardrails in code and scoped checks
- [Why sovereignty in defense no longer means air-gapped infrastructure](https://coder.com/blog/ai-agent-security-sovereignty-defense), Coder

* [Skills for Real Engineers](https://mattpocock-skills.apposters.com/), a third-party summary of Matt Pocock’s skills
* [Matt Pocock: why AI coding’s smart zone is only 100K tokens](https://finance.biggo.com/news/e7209c094224b09c), BigGo Finance
* [AI skills with Matt Pocock](https://finance.biggo.com/podcast/c9cefb3cd9ae513d), BigGo Finance summary of The Pragmatic Engineer episode
* [Do inconsistent docs hurt AI coding agents?](https://developer.microsoft.com/blog/do-inconsistent-docs-hurt-ai-coding-agents/), Microsoft
* [Comments considered harmful](https://dev.to/newellpaul/comments-considered-harmful-3oc2), Paul Newell
* [Context rot in AI-assisted software development](https://arxiv.org/html/2606.09090), arXiv
