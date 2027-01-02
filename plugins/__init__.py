"""What one project needs and the kit doesn't have. The kit never puts a file here, so an update can't clash with one.

factory.plugins finds a file by the start of its name:

    tickets_<name>.py   TICKETS = {"<kind>": <class>}, a ticket tool (factory.remote.Issues)
    code_<name>.py      CODE = {"<kind>": <class>}, a code tool (factory.remote.CodeHost)
    tab_<name>.py       TAB, a page of the board
    extra_<name>.py     EXTRA, an addition to a page
    probe_<name>.py     PROBES, kinds of environment checks
    model_<name>.py     MODELS = {"<program>": Access}, a way to reach models (factory.model_access)

From factory/, a file here imports only factory.api, which the tests check.

A kind the kit has too, such as "jira", takes the place of the kit's own: make a subclass of it and change only what
differs here. Deleting the file brings the kit's back. .claude/skills/learn-project/guides/adapter.md says when to
write one, and its test goes in tests/test_plugin_<name>.py. Set Up Monitoring With Agent, on Environment Health,
writes probe_ and tab_ files here too (factory/monitoring_setup.py).

A tab_ file with the name of a page of the kit takes its place, and may rewrite all of it, script and dialogs too.
Turning it off in Pick Features, or deleting it, brings the kit's page back. What a plug-in may rely on is held by
tests/test_plugins.py.
"""
