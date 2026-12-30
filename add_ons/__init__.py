"""What one project needs and the kit doesn't have. The kit never puts a file here, so an update can't clash with one.

factory.add_ons finds a file by the start of its name:

    tickets_<name>.py   TICKETS = {"<kind>": <class>}, a ticket tool (factory.remote.Issues)
    code_<name>.py      CODE = {"<kind>": <class>}, a code tool (factory.remote.CodeHost)
    tab_<name>.py       TAB, a page of the board
    extra_<name>.py     EXTRA, an addition to a page
    probe_<name>.py     PROBES, kinds of environment checks

A kind the kit has too, such as "jira", takes the place of the kit's own: make a subclass of it and change only what
differs here. Deleting the file brings the kit's back. .claude/skills/learn-project/guides/adapter.md says when to
write one, and its test goes in tests/test_add_on_<name>.py.
"""
