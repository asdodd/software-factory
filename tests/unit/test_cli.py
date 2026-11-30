from factory.cli.main import main


def test_config_validate_and_show_redact(capsys):
    assert main(["config", "validate"]) == 0
    assert "config OK" in capsys.readouterr().out
    assert main(["config", "show", "--profile", "sim"]) == 0
    assert '"harness": "scripted"' in capsys.readouterr().out


def test_prod_profile_lists_what_to_fill_in(capsys):
    assert main(["config", "validate", "--profile", "prod"]) == 2
    err = capsys.readouterr().err
    assert "workflow.statuses.ready is empty in profile prod" in err
    assert "trace_store.s3.endpoint_url" in err


def test_features_and_agents(capsys):
    assert main(["features", "--agent", "factory-bot"]) == 0
    out = capsys.readouterr().out
    assert "repo_resolution" in out and "spec" in out
    assert main(["agents"]) == 0
    assert "factory-bot  (enabled)  repos=any" in capsys.readouterr().out


def test_unknown_keys_from_cli_are_errors(capsys):
    assert main(["run", "--agent", "factory-bot", "--set", "access_policy.enabled=false"]) == 2
    assert "access_policy: unknown key" in capsys.readouterr().err
