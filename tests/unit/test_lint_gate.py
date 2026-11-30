from pathlib import Path

from factory.config.loader import load
from factory.config.schema import FactoryConfig, GatesConfig, LintGate
from factory.core.gates import lint_commands
from factory.core.workspace import Change

ROOT = Path(__file__).resolve().parents[2]


def test_base_config_runs_ruff_on_every_repo():
    lints = load(ROOT).config.gates.lint
    assert [lint.name for lint in lints] == ["ruff"]
    assert lints[0].argv[:2] == ["ruff", "check"]


def test_lint_runs_on_changed_matching_files_only():
    cfg = FactoryConfig(gates=GatesConfig(lint=[LintGate("ruff", ["*.py"], ["ruff", "check", "{files}"])]))
    found = [Change("src/a.py", "M"), Change("src/b.py", "A"), Change("old.py", "D"),
             Change("README.md", "M"), Change("src/Proprietary_x.py", "M")]
    assert lint_commands(found, cfg) == [("ruff", ["ruff", "check", "src/a.py", "src/b.py"])]


def test_lint_is_skipped_without_matching_files():
    cfg = FactoryConfig(gates=GatesConfig(lint=[LintGate("ruff", ["*.py"], ["ruff", "check", "{files}"])]))
    assert lint_commands([Change("index.js", "M")], cfg) == []
