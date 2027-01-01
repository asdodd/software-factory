import contextlib
import io
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from factory import import_rules

PROGRAM = Path(import_rules.__file__)
PYTHON_RULES = """
[[rule]]
from = "app/ui"
deny = ["app/db", "requests"]
allow = ["app/db/types.py"]
why = "Go through app/services."

[[independent]]
between = "app/features/*"
why = "Move shared code to app/shared."
"""
CPP_RULES = """
[[rule]]
from = "libs/core/**"
only = ["libs/base"]
deny = ["boost"]
why = "core stands on base alone."
"""


class ImportRulesTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.repo = Path(self.temp.name).resolve()
        self.git("init", "-q", "-b", "main")
        self.git("config", "user.email", "t@example.com")
        self.git("config", "user.name", "t")

    def git(self, *args):
        subprocess.run(["git", "-C", str(self.repo), *args], check=True, capture_output=True)

    def write(self, files):
        for name, text in files.items():
            path = self.repo / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text)

    def commit(self, files):
        self.write(files)
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "files")

    def run_check(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = import_rules.main([str(self.repo), *args])
        return code, out.getvalue() + err.getvalue()

    def app(self, **extra):
        self.commit({
            ".software-factory/imports.toml": PYTHON_RULES,
            "app/__init__.py": "",
            "app/db/__init__.py": "",
            "app/db/models.py": "User = 1\n",
            "app/db/types.py": "Id = int\n",
            "app/features/a/one.py": "",
            "app/features/b/two.py": "",
            "app/ui/page.py": "",
            **extra,
        })

    def test_python_imports_are_followed_however_they_are_written(self):
        written = (
            "import app.db.models",
            "from app.db import models",
            "from app import db",
            "from ..db import models",
            "from ..db.models import User",
            "def late():\n    from app.db.models import User",
            "import requests.sessions",
        )
        self.app()
        for line in written:
            with self.subTest(line):
                self.write({"app/ui/page.py": line + "\n"})
                code, said = self.run_check("--all")
                self.assertEqual(code, 1, said)
                self.assertIn("app/ui/page.py:", said)
                self.assertIn("Go through app/services.", said)

    def test_python_imports_that_the_rules_let_through(self):
        self.app()
        self.write({"app/ui/page.py": "from app.db.types import Id\nfrom . import other\nimport requestsfoo\n"})
        self.assertEqual(self.run_check("--all"), (0, "imports: ok\n"))

    def test_independent_folders_may_not_import_each_other(self):
        self.app()
        self.write({"app/features/a/one.py": "from ..b import two\n", "app/features/b/two.py": "from . import x\n"})
        code, said = self.run_check("--all")
        self.assertEqual(code, 1)
        self.assertIn("app/features/a/one.py:1: imports app/features/b/two.py", said)
        self.assertNotIn("app/features/b/two.py:1", said)

    def test_cpp_includes_follow_only_and_deny(self):
        self.commit({
            ".software-factory/imports.toml": CPP_RULES,
            "libs/base/include/base/log.h": "",
            "libs/gui/include/gui/window.h": "",
            "libs/core/detail.h": "",
            "libs/core/core.cpp": (
                '// #include "gui/window.h"\n'
                '/*\n#include "gui/window.h"\n*/\n'
                '#include <vector>\n#include "detail.h"\n#include "base/log.h"\n'
                '#include <boost/asio.hpp>\n  #  include "gui/window.h"\n'
            ),
        })
        roots = 'roots = ["libs/*/include"]\n'
        self.write({".software-factory/imports.toml": roots + CPP_RULES})
        code, said = self.run_check("--all")
        self.assertEqual(code, 1)
        self.assertEqual(
            [line.split(", which")[0] for line in said.splitlines()],
            [
                "libs/core/core.cpp:8: imports boost/asio.hpp",
                "libs/core/core.cpp:9: imports libs/gui/include/gui/window.h",
            ],
        )

    def test_only_what_the_branch_adds_fails(self):
        self.app(**{"app/ui/page.py": "from app.db import models\n"})
        self.git("checkout", "-q", "-b", "work")
        self.assertEqual(self.run_check("--base", "main")[0], 0)
        self.git("mv", "app/ui/page.py", "app/ui/moved.py")
        self.assertEqual(self.run_check("--base", "main")[0], 0)
        self.write({"app/ui/moved.py": "from app.db import models\nimport requests\n"})
        code, said = self.run_check("--base", "main")
        self.assertEqual(code, 1)
        self.assertEqual(said.count("app/ui/moved.py"), 1, said)
        self.assertIn("app/ui/moved.py:2: imports requests", said)

    def test_a_branch_cannot_loosen_its_own_check(self):
        self.app()
        self.git("checkout", "-q", "-b", "work")
        self.write({"app/ui/page.py": "import requests\n"})
        for rules in ('[[rule]]\nfrom = "app/ui"\ndeny = []\nwhy = "none"\n', None):
            with self.subTest(rules):
                if rules is None:
                    (self.repo / ".software-factory/imports.toml").unlink()
                else:
                    self.write({".software-factory/imports.toml": rules})
                code, said = self.run_check("--base", "main")
                self.assertEqual(code, 1, said)
                self.assertIn("imports requests", said)

    def test_rules_with_a_mistake_are_refused_rather_than_ignored(self):
        self.app()
        for text, said in (
            ('[[rule]]\nfrom = "app"\ndenny = ["x"]\nwhy = "w"\n', "unknown key `denny`"),
            ('[[rule]]\nfrom = "app"\ndeny = "x"\nwhy = "w"\n', "must be a list"),
            ('[[rule]]\nfrom = "app"\ndeny = ["x"]\n', "`why` is missing"),
            ('[[rules]]\nfrom = "app"\n', "unknown key `rules`"),
            ("[[rule]\n", "imports.toml"),
        ):
            with self.subTest(text):
                self.write({".software-factory/imports.toml": text})
                code, out = self.run_check("--all")
                self.assertEqual(code, 2)
                self.assertIn(said, out)

    def test_a_rule_that_matches_nothing_is_said(self):
        self.app()
        self.write({".software-factory/imports.toml": '[[rule]]\nfrom = "gone"\ndeny = ["x"]\nwhy = "w"\n'})
        self.assertIn("no file matches `gone`", self.run_check("--all")[1])

    def test_the_file_runs_on_its_own_and_draws_the_graph(self):
        self.app(**{"app/ui/page.py": "from app.db import models\nimport requests\n"})
        run = subprocess.run(
            [sys.executable, "-I", str(PROGRAM), str(self.repo), "--graph"], capture_output=True, text=True, cwd="/"
        )
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertIn("app/ui -> app/db: 1", run.stdout)
        self.assertIn("app/ui -> requests", run.stdout)


if __name__ == "__main__":
    unittest.main()
