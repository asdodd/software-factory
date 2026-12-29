"""Every repo of one group into factory.toml, against stand-ins for the code tools."""

import base64
import io
import json
import os
import tempfile
import tomllib
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

from factory import repo_import, services
from factory.remote import submodules
from tests.test_trackers import FakeService

MODULES = """[submodule "lib"]
\tpath = lib
\turl = ../lib.git
[submodule "maps"]
\tpath = maps
\turl = git@HOST:orbit/maps.git
[submodule "zlib"]
\tpath = zlib
\turl = https://elsewhere.example/madler/zlib
"""


class ImportTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "factory.toml"
        env = mock.patch.dict(os.environ, {"TOKEN": "t"})
        env.start()
        self.addCleanup(env.stop)
        os.environ.pop("FACTORY_RUN", None)

    def tool(self, kind, routes, more="", tickets='kind = "jira"'):
        service = FakeService({("GET", path): answer for path, answer in routes.items()}, "Authorization")
        self.addCleanup(service.close)
        self.path.write_text(
            f'[tickets]\n{tickets}\n[scope]\nuser = "me"\nprojects = ["P"]\nrepos = ["portal"]\n'
            f'[code]\nkind = "{kind}"\nurl = "{service.url}"\ntoken_env = "TOKEN"\n{more}\n'
            '[code.projects]\nportal = "web/portal"  # ours\n'
        )
        return service

    def cfg(self):
        return tomllib.loads(self.path.read_text())

    def names(self, where):
        return [(row["name"], row["path"], row["use"]) for row in repo_import.found(self.cfg(), where)]

    def group(self, *paths, **more):
        def answer(m, q, b):
            self.assertEqual(q["include_subgroups"], "true")
            return [{"path_with_namespace": path, "archived": path.endswith("old")} for path in paths]

        return self.tool("gitlab", {"/api/v4/groups/web/projects": answer}, **more)

    def test_a_persons_own_repos_when_no_group_has_that_name(self):
        self.tool("gitlab", {"/api/v4/users/ann/projects": lambda m, q, b: [{"path_with_namespace": "ann/portal"}]})
        self.assertEqual([path for _, path, _ in self.names("ann")], ["ann/portal"])

    def test_a_group_with_groups_below_it_and_more_than_one_page(self):
        many = [f"web/r{n:03}" for n in range(130)]
        self.group("web/portal", "web/a/api", "web/b/api", "web/old", *many)
        found = self.names("web")
        self.assertEqual(len(found), 134)
        self.assertEqual(
            [one for one in found if one[1] not in many],
            [
                ("api", "web/a/api", "use"),
                ("b-api", "web/b/api", "use"),
                ("old", "web/old", "skip"),
                ("portal", "web/portal", "use"),
            ],
        )

    def test_a_repo_with_submodules(self):
        modules = MODULES.replace("HOST", "127.0.0.1")
        expected = [("lib", "web/lib", "use"), ("maps", "orbit/maps", "use"), ("shop", "web/shop", "use")]
        base = "/api/v4/projects/web/shop"
        self.tool(
            "gitlab",
            {
                base: lambda m, q, b: {"path_with_namespace": "web/shop"},
                base + "/repository/files/.gitmodules/raw": lambda m, q, b: modules,
            },
        )
        self.assertEqual(sorted(self.names("web/shop")), expected)
        held = {"content": base64.b64encode(modules.encode()).decode()}
        self.tool(
            "github",
            {
                "/repos/web/shop": lambda m, q, b: {"full_name": "web/shop"},
                "/repos/web/shop/contents/.gitmodules": lambda m, q, b: held,
            },
        )
        self.assertEqual(sorted(self.names("web/shop")), expected)
        base = "/rest/api/latest/projects/web/repos/shop"
        self.tool(
            "bitbucket",
            {
                base: lambda m, q, b: {"project": {"key": "web"}, "slug": "shop"},
                base + "/raw/.gitmodules": lambda m, q, b: modules,
            },
        )
        self.assertEqual(sorted(self.names("web/shop")), expected)

    def test_a_bitbucket_cloud_link_is_read_without_an_address_in_the_settings(self):
        link = "https://bitbucket.org/web/shop.git"
        self.assertEqual(repo_import.place(link, repo_import._home({"code": {"kind": "bitbucket-cloud"}})), "web/shop")

    def test_a_repo_without_submodules_is_only_itself(self):
        self.tool("github", {"/repos/web/shop": lambda m, q, b: {"full_name": "web/shop"}})
        self.assertEqual(self.names("web/shop"), [("shop", "web/shop", "use")])

    def test_an_organization_a_person_and_yourself(self):
        def repos(name):
            return lambda m, q, b: [{"full_name": name}]

        self.tool(
            "github",
            {
                "/orgs/org/repos": repos("org/a"),
                "/user": lambda m, q, b: {"login": "Me"},
                "/user/repos": repos("Me/private"),
                "/users/you/repos": repos("you/open"),
            },
        )
        for where, path in (("org", "org/a"), ("me", "Me/private"), ("you", "you/open")):
            self.assertEqual([one[1] for one in self.names(where)], [path])

    def test_what_is_not_there_is_said(self):
        self.tool("gitlab", {})
        with self.assertRaisesRegex(SystemExit, "There is no web/nope, or your token can't see it"):
            self.names("web/nope")

    def test_links(self):
        for where, path in (
            ("https://code.example/web/apps", "web/apps"),
            ("https://code.example/groups/web/apps/-/children", "web/apps"),
            ("https://code.example/orgs/web/repositories", "web/repositories"),
            ("https://code.example/projects/WEB/repos/shop/browse", "WEB/shop"),
            (" web/apps.git/ ", "web/apps"),
            ("web/apps.git", "web/apps"),
        ):
            with self.subTest(where):
                self.assertEqual(repo_import.place(where, "code.example"), path)
        for where in ("https://other.example/web", "web/../x", "web/x y", "", "--all"):
            with self.subTest(where), self.assertRaises(SystemExit):
                repo_import.place(where, "code.example")

    def test_a_submodule_may_be_given_in_several_ways(self):
        for url, path in (
            ("ssh://git@code.example:7999/scm/web/lib.git", "web/lib"),
            ("https://code.example/web/sub/lib", "web/sub/lib"),
            ("../../orbit/maps", "orbit/maps"),
            ("../../../../etc/x", None),
            ("/srv/git/lib.git", None),
        ):
            with self.subTest(url):
                found = submodules(f'[submodule "x"]\n  url = {url}\n', "web/shop", "code.example")
                self.assertEqual(found, [(path, False)] if path else [])

    def add(self, *rows):
        listed = [dict(zip(("name", "path", "use"), row, strict=True)) for row in rows]
        return repo_import.command(str(self.path), json.dumps({"repos": listed}))

    def test_the_picked_ones_go_in_the_file_and_the_rest_of_it_stays(self):
        self.group()
        said = self.add(("api", "web/api", "use"), ("maps", "orbit/maps", "branch"), ("old", "web/old", "skip"))
        self.assertEqual(said, "The factory now works in 3 repos, 2 of them new. Branch only: maps.")
        cfg = self.cfg()
        self.assertEqual(cfg["code"]["projects"], {"portal": "web/portal", "api": "web/api", "maps": "orbit/maps"})
        self.assertEqual((cfg["scope"]["repos"], cfg["scope"]["projects"]), (["portal", "api", "maps"], ["P"]))
        self.assertEqual(services.branch_only(cfg), ["maps"])
        self.assertIn("# ours", self.path.read_text())
        said = self.add(("maps", "orbit/maps", "use"), ("portal", "web/portal", "skip"))
        self.assertIn("Left out from now on: portal.", said)
        self.assertEqual((services.branch_only(self.cfg()), self.cfg()["scope"]["repos"]), ([], ["api", "maps"]))

    def test_a_group_that_is_branch_only_holds_every_repo_in_it(self):
        self.group("web/portal", "web/apps/api", "web/apps/maps", "web/appstore")
        self.path.write_text(self.path.read_text().replace("[code]\n", '[code]\nbranch_only = ["web/apps/"]\n', 1))
        uses = {name: use for name, _, use in self.names("web")}
        self.assertEqual(uses, {"portal": "use", "api": "branch", "maps": "branch", "appstore": "use"})
        self.add(("api", "web/apps/api", "branch"), ("appstore", "web/appstore", "use"))
        self.assertEqual(self.cfg()["code"]["branch_only"], ["web/apps/"])
        self.assertEqual(services.branch_only(self.cfg()), ["api"])
        with self.assertRaisesRegex(SystemExit, "maps is in web/apps/, which is branch only"):
            self.add(("maps", "web/apps/maps", "use"))

    def test_where_each_repo_holds_its_tickets_it_becomes_a_project_too(self):
        self.group("web/a.b", tickets='kind = "gitlab"')
        [(name, path, use)] = self.names("web")
        self.assertEqual(name, "a-b")
        self.add((name, path, use))
        self.assertEqual(self.cfg()["scope"]["projects"], ["P", "a-b"])

    def test_what_can_not_be_right_changes_nothing(self):
        self.group()
        before = self.path.read_text()
        for rows in (
            [("portal", "evil/portal", "use")],
            [("a", "web/a", "use"), ("a", "web/b", "use")],
            [("a b", "web/a", "use")],
            [("a", "web/a?x=1", "use")],
            [("a", "web/a", "merge")],
            [("portal", "web/portal", "skip")],
        ):
            with self.subTest(rows), self.assertRaises(SystemExit):
                self.add(*rows)
        self.assertEqual(self.path.read_text(), before)

    def test_from_the_terminal(self):
        self.group("web/portal", "web/api", "web/maps", "web/old")
        with redirect_stdout(io.StringIO()) as said:
            repo_import.main(["web", "--branch-only", "maps", "--skip", "old,1"], str(self.path))
        self.assertIn("   3  old  (web/old)  archived, left out", said.getvalue())
        self.assertEqual(self.cfg()["scope"]["repos"], ["portal", "maps"])
        self.assertEqual(services.branch_only(self.cfg()), ["maps"])
        with redirect_stdout(io.StringIO()), self.assertRaisesRegex(SystemExit, "nowhere isn't in the list"):
            repo_import.main(["web", "--branch-only", "nowhere"], str(self.path))
