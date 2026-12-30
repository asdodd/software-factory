# Ticket tool

How this team uses the tool its tickets are in, so that an agent reads a ticket right and writes one that fits.

## Collect

`python3 -B -m factory.tool survey tickets > tickets/learn-<YYYY-MM-DD>/tickets.txt` counts, for the latest 100 tickets
of each project, the labels with the tool's own words on each, the fields that are filled in, people, headings and
links. For Jira it also gives the ids of custom fields, the states of each type and what a new ticket needs. Then read
the issue templates in the repos, and five whole tickets: two that went well, two that came back with questions, and one
still open.

If it says the tool has no survey, or the settings don't know the tool, see [adapter](adapter.md).

## Answer

- **Where tickets live:** the tool, its projects or repos, which project is for what, and where else work is asked for,
  such as a board, a form or a chat.
- **Labels:** for each one in use, what it means and what it changes for an agent. The tool's description says so, or the
  tickets that have it do. Which ones do people set, and which does a bot or a pipeline react to? Never set those.
- **Fields:** where the acceptance criteria are, and the steps to reproduce, the repo or component, and the size. A custom
  field that holds text an agent needs goes in `[tickets] text_fields` by its id, for Jira.
- **States:** what each one means, and which mean that somebody is working on it, waits or is done.
- **Links and levels:** epics, sub-tasks, and how the team says that one ticket waits for another.
- **A good ticket here:** its headings and length, and how people write its title.
- **People:** who sorts new tickets, and who is asked about which part. Roles, not names, unless a person says to.

A meaning that you only infer from use is `open`, however plain it looks: ask.

## Record

`TICKETS.md`, in the folder that `repo-profile`, "Where records live" gives for these repos: `repo_profiles/shared/` when
one tool serves them all. Its headings are Where, Labels, Fields, States, Links, Writing a Ticket. Labels and fields are
tables with the columns Name, Means, What an agent does with it. Leave out what nobody uses.

The factory names this file to each agent that starts. Steps that many tickets repeat, such as filling in a release
form, become a repo skill.
