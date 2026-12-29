"""Keys pasted for an environment: what is taken, where they are kept, and that no value gets out."""

import json
import os
import stat
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.parse
import urllib.request
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path
from unittest import mock

from factory import board_input, env_keys, environment_edit, environments, tab_environment_settings, tab_environments
from factory.board_tab import Source

SECRET = "s3cretSECRETsecret/value+1"
TOKEN = "tokenTOKENtoken-value-2"
PASTE = f"export AWS_ACCESS_KEY_ID=AKIAEXAMPLE\nexport AWS_SECRET_ACCESS_KEY='{SECRET}'\nAWS_SESSION_TOKEN={TOKEN}\n"
FAKE = """import json, os, sys
words = sys.argv[1:]
with open(os.path.join(os.path.dirname(__file__), "asked"), "a") as log:
    seen = {"words": words, "key": os.environ.get("AWS_ACCESS_KEY_ID"), "profile": os.environ.get("AWS_PROFILE")}
    log.write(json.dumps(seen) + "\\n")
token = os.environ.get("AWS_SESSION_TOKEN", "")
if "old" in token:
    sys.exit("An error occurred (ExpiredToken) for " + token)
why = "said " + os.environ.get("AWS_SECRET_ACCESS_KEY", "")
print(json.dumps({"MetricAlarms": [{"AlarmName": "a", "StateValue": "OK", "StateReason": why}]}))
"""


TURNED_AWAY = (
    "curl: (22) The requested URL returned error: 401",
    "HTTP/1.1 401 Unauthorized",
    "HTTP/2 401",
    'FATAL:  password authentication failed for user "portal"',
    "remote: Invalid username or password.",
    "remote: Invalid username or token. Password authentication is not supported for Git operations.",
    "error: the token has expired",
    "An error occurred (ExpiredToken): The security token included in the request is expired",
    "An error occurred (InvalidClientTokenId): The security token included in the request is invalid.",
    "An error occurred (InvalidAccessKeyId): The AWS Access Key Id you provided does not exist in our records.",
    "ExpiredTokenException",
    "npm error Unable to authenticate, your authentication token seems to be invalid.",
    "npm notice Access token expired or revoked. Please try logging in again.",
    "npm ERR! 401 Unauthorized - GET https://registry.npmjs.org/portal",
    '{"error": "invalid_token", "error_description": "The access token expired"}',
    '{"message": "Bad credentials", "status": "401"}',
    '{"error": "invalid_api_key"}',
    '{"code": "token_revoked"}',
    '{"ok": false, "error": "invalid_auth"}',
    "The token is no longer valid",
    "invalid auth",
    "invalid auth.",
    "bad auth : authentication failed",
    "invalid auth: check the portal settings",
    '{"token": "expired"}',
    "401 token expired",
    "HTTP 401",
    "401: unauthorized",
    "401 = unauthorized",
    "Unauthorized (401)",
    "The token expired.",
    "Token: expired",
    "AccessKey expired",
    "SecretAccessKey expired",
    "apikey is expired",
    "UserTokenExpired",
    "expired: access key",
    "Invalid: token",
    "token: invalid",
    "API key is invalid",
    "API key not valid",
    "credentials are invalid",
    "the token was rejected",
    "token_was_rejected",
    "token: rejected",
    "API key has been rejected",
    "authentication failed: the token was refused",
    "Authentication failed. Check your API_KEY.",
)
SOMETHING_ELSE = (
    "curl: (22) The requested URL returned error: 403",
    "403 Forbidden",
    "HTTP 403 Forbidden: access denied",
    'Error from server (Forbidden): pods is forbidden: User "portal" cannot list resource "pods"',
    "An error occurred (AccessDenied): this user may not call DescribeDBInstances",
    "Unable to connect to the server: x509: certificate has expired or is not yet valid",
    "SSH key rotation: the certificate expired",
    "The certificate expired. 401 rows.",
    "fatal: Authentication failed for 'https://github.com/team/portal.git/'",
    "error: You must be logged in to the server (Unauthorized)",
    "You are unauthorized to view this page",
    "authentication failed",
    "the request was rejected",
    "Token rejected: IP not on allowlist",
    "monkey expired",
    "MONKEY expired",
    "the turkey has expired",
    "monkey authentication failed",
    "3 unexpired tokens",
    "expired keynote",
    "sinbad key",
    "invalid auth_type",
    "invalid AuthType",
    "bad auth header format",
    "invalid auth-type setting",
    "bad auth/header",
    "invalid auth.type",
    "1401 unauthorized",
)


class ParseTest(unittest.TestCase):
    def parse(self, text, *more):
        return env_keys.parse(text, {*env_keys.STANDARD, *more})

    def test_export_lines_plain_lines_and_a_credentials_section(self):
        self.assertEqual(self.parse(PASTE)["AWS_SECRET_ACCESS_KEY"], SECRET)
        section = (
            "[test]\naws_access_key_id = AKIA1\naws_secret_access_key=abc\naws_session_token = t==\nregion=eu-west-1"
        )
        self.assertEqual(
            self.parse(section),
            {
                "AWS_ACCESS_KEY_ID": "AKIA1",
                "AWS_SECRET_ACCESS_KEY": "abc",
                "AWS_SESSION_TOKEN": "t==",
                "AWS_REGION": "eu-west-1",
            },
        )

    def test_names_that_change_how_programs_run_are_refused_even_when_a_check_lists_them(self):
        for name in (
            "PATH",
            "LD_PRELOAD",
            "DYLD_INSERT_LIBRARIES",
            "PYTHONPATH",
            "BASH_ENV",
            "AWS_CONFIG_FILE",
            "SSL_CERT_FILE",
            "REQUESTS_CA_BUNDLE",
            "CURL_CA_BUNDLE",
            "CURL_HOME",
            "OPENSSL_CONF",
            "XDG_CONFIG_HOME",
            "LESSOPEN",
            "LESSCLOSE",
        ):
            with self.subTest(name):
                environment = {"checks": [{"kind": "command", "keys": [name]}]}
                self.assertNotIn(name, env_keys.allowed(environment))
                with self.assertRaisesRegex(env_keys.Refused, "changes how programs run"):
                    env_keys.parse(f"export {name}={SECRET}", env_keys.allowed(environment))

    def test_a_command_check_lists_the_other_names_it_needs(self):
        names = env_keys.allowed({"checks": [{"kind": "command", "keys": ["PORTAL_TOKEN"]}]})
        self.assertEqual(env_keys.parse("PORTAL_TOKEN=abc", names), {"PORTAL_TOKEN": "abc"})

    def test_no_error_repeats_what_was_pasted(self):
        for text in (SECRET, f"OTHER={SECRET}", f"AWS_SESSION_TOKEN={SECRET} and more", f"[a]\n[{SECRET}]", ""):
            with self.subTest(text[:12]), self.assertRaises(env_keys.Refused) as found:
                self.parse(text)
            self.assertNotIn(SECRET, str(found.exception))


class KeptTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.dir = Path(folder.name)
        (self.dir / "aws.py").write_text(FAKE)
        self.control = self.dir / "control"
        self.config = self.dir / "factory.toml"
        aws = json.dumps([sys.executable, str(self.dir / "aws.py")])
        text = f'[supervisor]\nstate_dir = "{self.dir / "state"}"\ncontrol_dir = "{self.control}"\n'
        for name in ("Test", "Live"):
            text += f'[[environments.list]]\nname = "{name}"\ndefaults = {{ aws = {aws}, profile = "mine" }}\n'
            text += '[[environments.list.checks]]\nkind = "aws-alarms"\n'
        self.config.write_text(text)
        mock.patch.dict(os.environ, {"FACTORY_RUN": "", "AWS_PROFILE": "own", "AWS_ACCESS_KEY_ID": "OWN"}).start()
        mock.patch.object(environments, "tend").start()
        self.addCleanup(mock.patch.stopall)

    def paste(self, env="Test", text=PASTE):
        return environment_edit.keys(str(self.config), json.dumps({"do": "set", "env": env, "text": text}))

    def asked(self):
        return [json.loads(line) for line in (self.dir / "asked").read_text().splitlines()]

    def everything_written(self):
        kept = self.control / "environment-keys" / "keys.json"
        return "".join(p.read_text(errors="replace") for p in self.dir.rglob("*") if p.is_file() and p != kept)

    def test_the_file_is_only_the_persons_to_read(self):
        self.paste()
        kept = self.control / "environment-keys" / "keys.json"
        self.assertEqual(stat.S_IMODE(kept.stat().st_mode), 0o600)
        self.assertNotIn(SECRET, self.config.read_text())

    def test_each_environment_is_checked_with_its_own_and_no_value_is_saved_in_what_is_found(self):
        self.paste()
        self.paste("Live", PASTE.replace("AKIAEXAMPLE", "AKIALIVE").replace(TOKEN, "old-" + TOKEN))
        found = {one["environment"]: one for one in environments.look(str(self.config))}
        self.assertEqual(sorted(one["key"] for one in self.asked()), ["AKIAEXAMPLE", "AKIALIVE"])
        self.assertEqual({one["profile"] for one in self.asked()}, {None})
        self.assertFalse([one for one in self.asked() if "--profile" in one["words"] or SECRET in str(one["words"])])
        self.assertEqual(found["Test"]["status"], "ok")
        self.assertTrue(found["Live"]["refused"])
        held = env_keys.load(self.control)
        self.assertEqual((held["Test"]["verdict"], held["Live"]["verdict"]), ("accepted", "refused"))
        written = self.everything_written().replace((self.dir / "aws.py").read_text(), "")
        for value in (SECRET, TOKEN, "AKIALIVE"):
            self.assertNotIn(value, written.replace((self.dir / "asked").read_text(), ""))

    def test_a_command_check_gets_them_and_what_it_prints_is_blanked(self):
        program = [sys.executable, "-c", "import os; print('x' * 280, os.environ['PORTAL_TOKEN'])"]
        with self.config.open("a") as config:
            config.write('[[environments.list.checks]]\nkind = "command"\nkeys = ["PORTAL_TOKEN"]\n')
            config.write(f"command = {json.dumps(program)}\n")
        self.paste("Live", f"PORTAL_TOKEN={SECRET}")
        found = environments.look(str(self.config))
        said = next(one["detail"] for one in found if one["kind"] == "command")
        self.assertNotIn(SECRET[:8], said)
        self.assertEqual(os.environ["AWS_ACCESS_KEY_ID"], "OWN")

    def test_the_pages_name_what_is_set_say_they_ran_out_and_never_show_a_value(self):
        self.paste("Test", PASTE.replace(TOKEN, "old-" + TOKEN))
        environments.look(str(self.config))
        source = Source(str(self.config), self.dir / "state", self.control, self.dir)
        page = tab_environment_settings.view(source, 2e9) + tab_environments.view(source, 2e9)
        self.assertIn("AWS_SECRET_ACCESS_KEY", page)
        self.assertIn("The keys of Test ran out", page)
        self.assertIn('data-keys-for="Test"', page)
        for value in (SECRET, TOKEN, "AKIAEXAMPLE"):
            self.assertNotIn(value, page)

    def test_a_command_check_that_is_turned_away_says_the_keys_ran_out(self):
        script = """
import json, os, sys
how = os.environ["PORTAL_TOKEN"]
if how == "exits":
    sys.exit("401 token expired")
if how == "quiet":
    print("HTTP 401")
    print(file=sys.stderr)
    sys.exit(1)
if how == "listed":
    print(json.dumps([{"name": "Portal", "status": "bad", "detail": "The token expired."}]))
elif how == "certificate":
    print(json.dumps([{"name": "Portal", "status": "bad", "detail": "The certificate expired. 401 rows."}]))
elif how == "forbidden":
    sys.exit("HTTP 403 Forbidden: access denied to this page")
elif how == "rotation":
    sys.exit("SSH key rotation: the certificate expired")
else:
    print("fine")
"""
        with self.config.open("a") as config:
            config.write('[[environments.list.checks]]\nkind = "command"\nkeys = ["PORTAL_TOKEN"]\n')
            config.write(f"command = {json.dumps([sys.executable, '-c', script])}\n")
        source = Source(str(self.config), self.dir / "state", self.control, self.dir)
        cases = {
            "exits": "refused",
            "quiet": "refused",
            "listed": "refused",
            "certificate": "",
            "forbidden": "",
            "rotation": "",
            "new": "accepted",
        }
        for token, verdict in cases.items():
            with self.subTest(token):
                self.paste("Live", f"PORTAL_TOKEN={token}")
                environments.look(str(self.config))
                self.assertEqual(env_keys.load(self.control)["Live"].get("verdict", ""), verdict)
                page = tab_environments.view(source, 2e9)
                self.assertEqual('data-keys-for="Live"' in page, verdict == "refused")

    def test_checks_that_were_not_given_the_keys_say_nothing_about_them(self):
        with self.config.open("a") as config:
            config.write('[[environments.list.checks]]\nkind = "command"\nkeys = ["PORTAL_TOKEN"]\ncommand = "false"\n')
        self.paste("Live", "PORTAL_TOKEN=abc")
        environments.look(str(self.config))
        self.assertEqual(env_keys.load(self.control)["Live"].get("verdict", ""), "")

    def test_a_locked_setting_of_the_environments_cannot_be_typed_in(self):
        page = tab_environment_settings._often({"locked": {"settings": ["environments.keep_days"]}})
        self.assertEqual(page.count(" disabled>"), 2)
        self.assertIn("It is locked.", page)

    def test_what_a_command_says_tells_whether_its_keys_ran_out(self):
        for said in TURNED_AWAY:
            with self.subTest(said):
                self.assertTrue(env_keys.TURNED_AWAY.search(said))
        for said in SOMETHING_ELSE:
            with self.subTest(said):
                self.assertFalse(env_keys.TURNED_AWAY.search(said))

    def test_a_403_is_about_permission_so_the_keys_did_not_run_out(self):
        for said in ("HTTP 403", "403 Forbidden", "status: 403", "HTTP 403 Forbidden: access denied"):
            with self.subTest(said):
                self.assertFalse(env_keys.TURNED_AWAY.search(said))

    def test_forget_rename_and_remove(self):
        self.paste()

        def change(**wanted):
            environment_edit.command(str(self.config), json.dumps(wanted))

        change(do="rename", env=0, was="Test", name="Staging")
        self.assertEqual(list(env_keys.load(self.control)), ["Staging"])
        environment_edit.keys(str(self.config), json.dumps({"do": "forget", "env": "Staging"}))
        self.assertEqual(env_keys.load(self.control), {})
        self.paste("Staging")
        change(do="remove", env=0, was="Staging")
        self.assertEqual(env_keys.load(self.control), {})

    def test_the_board_takes_a_paste_itself_and_says_nothing_of_it(self):
        server, link = board_input.make_server(0, str(self.config), lambda nonce: "", lambda asked: None)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)

        def post(text):
            line = "environment-keys " + json.dumps({"do": "set", "env": "Test", "text": text})
            try:
                with urllib.request.urlopen(link, urllib.parse.urlencode({"line": line}).encode()) as reply:
                    return reply.status, reply.read().decode()
            except urllib.error.HTTPError as e:
                return e.code, e.read().decode()

        printed = StringIO()
        with mock.patch.object(board_input, "execute") as program, redirect_stdout(printed), redirect_stderr(printed):
            done, refused = post(PASTE), post(f"PATH={SECRET}")
            with mock.patch.object(env_keys, "save", side_effect=OSError(SECRET)):
                broken = post(PASTE)
        program.assert_not_called()
        self.assertEqual((done[0], refused[0], broken[0]), (200, 400, 400))
        self.assertNotIn(SECRET, done[1] + refused[1] + broken[1] + printed.getvalue())
        self.assertEqual(env_keys.load(self.control)["Test"]["values"]["AWS_SECRET_ACCESS_KEY"], SECRET)


if __name__ == "__main__":
    unittest.main()
