# Adapter

When what was learned needs code, and how to add it without changing the factory's own.

## Does it need code?

Try these first, in this order. Most projects stop here.

1. A setting: `[tickets] text_fields` for text in Jira's custom fields, `[tickets.labels]` for other label names.
2. A line in `TICKETS.md` or the profile that an agent follows.
3. A repo skill, for steps.

Code is right when the factory itself must read or write something else: its ticket tool isn't one of the kit's, a new
ticket needs a custom field, or a login goes another way.

## Write an add-on

Put one file in the kit's `add_ons/` folder. Its docstring in `add_ons/__init__.py` names the kinds: a ticket tool, a code
tool, a board page, an addition to a page, or an environment check.

- **A tool the kit has, with one thing different:** subclass its adapter, override that one method, and give it the same
  kind. For a Jira that asks for a team on each new ticket:

  ```python
  from factory.jira import JiraIssues


  class TeamJira(JiraIssues):
      def create(self, project, title, body): ...


  TICKETS = {"jira": TeamJira}
  ```

- **A tool the kit doesn't have:** write every method of `Issues` or `CodeHost` in `factory/remote.py`, use its `Rest` for
  requests, and pick a new kind. It shows up in Settings by itself. Its token is `<KIND>_TOKEN` unless `token_env` names
  another. Give it a `survey(name)` too (`factory/survey.py`).

Rules for it:

- Change no file in `factory/` for one project. If something can't be reached from an add-on, say so in the MR: the kit
  needs a general way in, which is a ticket of its own.
- It runs with the person's tokens. It asks only the address in the settings, prints no token, and never merges, approves
  or closes anything. It goes only in the kit's folder, through an MR that a person merges, never in a repo that is
  worked on.
- What the settings can say isn't written in the code: no addresses, names or ids of people.
- Test it in `tests/test_add_on_<name>.py` against a stand-in server, as `tests/test_trackers.py` does.

An add-on that can't be used is left out, and Factory Issues on the board says why.
