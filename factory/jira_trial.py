"""Start a throwaway Jira on this computer, try the factory's adapter against it, and remove it again.

    python3 -B -m factory.jira_trial up --licence <file>    (or JIRA_TRIAL_LICENCE with the licence's text)
    python3 -B -m factory.jira_trial check
    python3 -B -m factory.jira_trial down

It runs Jira and the PostgreSQL it needs, and needs Docker with 4 GB of memory, and one of Atlassian's test
licences for Jira Software Data Center:
https://developer.atlassian.com/platform/marketplace/timebomb-licenses-for-testing-server-apps/

Jira listens on 127.0.0.1 only. The token and the passwords are made up for each run and kept in the trial's
folder, which `down` removes. What `up` makes is written down before it is made, so that `down` removes that and
nothing else, also after a start that failed halfway.
"""

import argparse
import base64
import http.client
import http.cookiejar
import json
import os
import re
import secrets
import shutil
import subprocess
import sys
import time
import urllib.parse
import urllib.request
from collections.abc import Callable
from html.parser import HTMLParser
from pathlib import Path

from factory.jira import JiraIssues
from factory.remote import NotFound, Rest
from factory.tracker import READY, ServiceError

KIT = Path(__file__).parent.parent
FOLDER = KIT / "state" / "jira-trial"
IMAGE = "atlassian/jira-software"
VERSION = "10.3.28"
PORT = 2990
HOME = "/var/atlassian/application-data/jira"
DATABASE = "postgres:16"
LABEL = "software-factory.jira-trial"
MEMORY = 4 * 1000**3
PROJECT = "TRIAL"
ADMIN = "trial-admin"
USER = "factory-trial"
TOKEN_ENV = "TRIAL_JIRA_TOKEN"
RECORD = "trial.json"
FILES = ("env", "database.env", "factory.toml", RECORD)
START_SECONDS = 900
STEP_SECONDS = 1200
CLICK_SECONDS = 3600


class Problem(SystemExit):
    """What stops the trial, in one sentence for the person."""


def docker(*args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
    done = subprocess.run(["docker", *args], capture_output=True, text=True)
    if check and done.returncode:
        said = (done.stderr.strip().splitlines() or ["no reason given"])[-1]
        raise Problem(f"Docker couldn't {args[0]}: {said}")
    return done


def licence_text(file: str) -> str:
    try:
        text = Path(file).expanduser().read_text() if file else os.environ.get("JIRA_TRIAL_LICENCE", "")
    except (OSError, UnicodeDecodeError):
        raise Problem(f"The licence is missing: {file} can't be read.") from None
    text = "".join(text.split())
    if not text:
        raise Problem("The licence is missing: give --licence <file>, or set JIRA_TRIAL_LICENCE to its text.")
    return text


def docker_ready(memory: int = MEMORY) -> None:
    if not shutil.which("docker"):
        raise Problem("Docker isn't running: there is no docker command on this computer.")
    said = docker("info", "--format", "{{.MemTotal}}", check=False)
    if said.returncode or not said.stdout.strip().isdigit() or not int(said.stdout):
        raise Problem("Docker isn't running: start it and run this again.")
    if int(said.stdout) < memory:
        raise Problem(f"Docker has {int(said.stdout) / 1000**3:.1f} GB of memory and Jira needs 4 GB: give it more.")


def write_secret(path: Path, text: str) -> None:
    path.touch(mode=0o600, exist_ok=True)
    path.chmod(0o600)
    path.write_text(text)


def read_env(folder: Path) -> dict[str, str]:
    lines = (folder / "env").read_text().splitlines()
    return dict(line.split("=", 1) for line in lines if "=" in line)


def read_record(folder: Path) -> dict | None:
    try:
        return json.loads((folder / RECORD).read_text())
    except FileNotFoundError:
        return None


def _labelled(kind: str, name: str) -> str | None:
    """The run that made this container, volume or network, "" for one that no run made, and None where there is
    none."""
    where = ".Config.Labels" if kind == "container" else ".Labels"
    said = docker(kind, "inspect", "--format", f'{{{{index {where} "{LABEL}"}}}}', name, check=False)
    if said.returncode:
        if "no such" in said.stderr.lower() or "not found" in said.stderr.lower():
            return None
        raise Problem(f"Docker couldn't look at the {kind} {name}: {said.stderr.strip()}")
    return said.stdout.strip().replace("<no value>", "")


def down(folder: Path = FOLDER) -> None:
    record = read_record(folder)
    if record is None:
        print("There is no trial Jira to remove.")
        return
    for what, kind, remove in (
        ("container", "container", ("rm", "--force", "--volumes")),
        ("database", "container", ("rm", "--force", "--volumes")),
        ("volume", "volume", ("volume", "rm")),
        ("network", "network", ("network", "rm")),
    ):
        name = record[what]
        run = _labelled(kind, name)
        if run == record["run"]:
            docker(*remove, name)
            print(f"Removed the {kind} {name}.")
        elif run is not None:
            print(f"Left the {kind} {name}: this trial didn't make it.")
    for name in FILES:
        (folder / name).unlink(missing_ok=True)
    if folder.is_dir() and not any(folder.iterdir()):
        folder.rmdir()
    print("The trial Jira is gone.")


class _Forms(HTMLParser):
    """The forms of a page: where each posts to, and the fields it sends as they stand."""

    def __init__(self) -> None:
        super().__init__()
        self.forms: list[tuple[str, dict[str, str]]] = []
        self.buttons: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        given = {name: value or "" for name, value in attrs}
        if tag == "form":
            self.forms.append((given.get("action", ""), {}))
        elif tag == "input" and self.forms and (given.get("name") or given.get("type") == "submit"):
            kind = given.get("type", "text")
            if kind == "submit" and given.get("value"):
                self.buttons.append(given["value"])
            if (
                given.get("name")
                and kind not in ("submit", "button")
                and (kind not in ("radio", "checkbox") or "checked" in given)
            ):
                self.forms[-1][1][given["name"]] = given.get("value", "")


class Browser:
    """Enough of a browser to go through Jira's setup pages."""

    def __init__(self, url: str):
        self.url = url
        self.cookies = http.cookiejar.CookieJar()
        self.open = urllib.request.build_opener(
            urllib.request.ProxyHandler({}), urllib.request.HTTPCookieProcessor(self.cookies)
        )

    def fetch(self, path: str, fields: dict[str, str] | None = None) -> tuple[str, str]:
        """(where it ended up, the page)"""
        data = None if fields is None else urllib.parse.urlencode(fields).encode()
        request = urllib.request.Request(urllib.parse.urljoin(self.url + "/", path.lstrip("/")), data)
        request.add_header("X-Atlassian-Token", "no-check")
        with self.open.open(request, timeout=STEP_SECONDS) as answer:
            return answer.geturl(), answer.read().decode(errors="replace")

    def token(self) -> str:
        return next((c.value or "" for c in self.cookies if c.name == "atlassian.xsrf.token"), "")


def state(url: str) -> str:
    """What Jira says of itself: STARTING, FIRST_RUN, RUNNING and so on, and "" while it doesn't answer."""
    try:
        return json.loads(Browser(url).fetch("/status")[1])["state"]
    except (OSError, ValueError, KeyError, http.client.HTTPException):
        return ""


def wait_for(found: Callable[[], bool], seconds: float, why: str, every: float = 5) -> None:
    until = time.monotonic() + seconds
    while not found():
        if time.monotonic() > until:
            raise Problem(why)
        time.sleep(every)


def setup_fields(step: str, url: str, licence: str, password: str) -> dict[str, str] | None:
    """What to fill in on a setup page, or None for one this script doesn't know."""
    return {
        "SetupMode": {"setupOption": "classic"},
        "SetupApplicationProperties": {"title": "Trial", "mode": "private", "baseURL": url},
        "SetupLicense": {"setupLicenseKey": licence},
        "SetupAdminAccount": {
            "fullname": "Trial Admin",
            "email": f"{ADMIN}@example.invalid",
            "username": ADMIN,
            "password": password,
            "confirm": password,
        },
        "SetupMailNotifications": {"noemail": "true"},
    }.get(step)


CLICKS = {
    "SetupMode": 'choose "I\'ll set it up myself" and click Next',
    "SetupApplicationProperties": 'keep what is filled in, choose "Private", and click Next',
    "SetupLicense": "paste the test licence into the licence box and click Next",
    "SetupAdminAccount": (
        f"make the administrator {ADMIN}, with the password in {{env}} (ADMIN_PASSWORD), and click Next"
    ),
    "SetupMailNotifications": 'choose "Later" and click Finish',
}


def unknown_clicks(at: str, page: str) -> str:
    """What to do on a setup page this script has never seen, from what the page shows."""
    title = re.search(r"<title>([^<]*)", page)
    parser = _Forms()
    parser.feed(page)
    buttons = " or ".join(f'"{button}"' for button in parser.buttons) or "the button that goes on"
    return f'fill in the page "{title[1].strip() if title else at}" ({at}) and click {buttons}'


def set_up(url: str, licence: str, password: str, env: Path) -> None:
    """Goes through the setup pages. At a page it can't get past, it says what to click and waits."""
    browser = Browser(url)
    tried: set[str] = set()
    asked = ""
    shown_page: tuple[str, str] | None = None
    until = time.monotonic() + STEP_SECONDS + CLICK_SECONDS
    while state(url) != "RUNNING":
        if time.monotonic() > until:
            raise Problem(f"Jira's setup didn't finish: look at {url}.")
        try:
            at, page = shown_page or browser.fetch("/")
            shown_page = None
            step, action, shown = setup_form(at, page)
            fields = setup_fields(step, url, licence, password)
            if fields is not None and step not in tried:
                tried.add(step)
                print(f"Setting up: {step}", flush=True)
                sent = {**shown, **fields, "atl_token": browser.token()}
                answered = browser.fetch(f"/secure/{action}", sent)
                after = setup_form(*answered)[0]
                if step == after == "SetupLicense":
                    raise Problem("Jira rejected the licence: take the current Jira Software Data Center test one.")
                if after != step:
                    shown_page = answered
                continue
        except (OSError, http.client.HTTPException):
            time.sleep(5)
            continue
        if step != asked:
            asked = step
            click = CLICKS[step].format(env=env) if step in CLICKS else unknown_clicks(at, page)
            print(f"By hand: open {url}, {click}. This goes on by itself afterwards.", flush=True)
        time.sleep(5)


def setup_form(url: str, page: str) -> tuple[str, str, dict[str, str]]:
    """(the step a setup page is at, where its form posts to, what the form sends). The form says which step it is:
    Jira can show the next one at the address of the last.
    """
    parser = _Forms()
    parser.feed(page)
    found = next(((a.rsplit("/", 1)[-1], f) for a, f in parser.forms if "Setup" in a), None)
    action, shown = found or (url.rsplit("/", 1)[-1], {})
    return re.sub(r"(!\w+)?\.jspa.*$", "", action), action, shown


def signed_in(url: str, name: str, password: str) -> Rest:
    """Jira's REST with a name and password, for what the adapter never does."""
    env = f"TRIAL_JIRA_BASIC_{name.upper().replace('-', '_')}"
    os.environ[env] = base64.b64encode(f"{name}:{password}".encode()).decode()
    return Rest(url, env, prefix="Basic ", name=JiraIssues.name, also={"X-Atlassian-Token": "no-check"})


def fill(url: str, password: str, user_password: str) -> str:
    """Makes the project, the user, their token and the tickets, and gives the token."""
    admin = signed_in(url, ADMIN, password)
    admin.call(
        "POST",
        "/rest/api/2/project",
        {
            "key": PROJECT,
            "name": "Trial",
            "projectTypeKey": "software",
            "projectTemplateKey": "com.pyxis.greenhopper.jira:gh-kanban-template",
            "lead": ADMIN,
        },
    )
    admin.call(
        "POST",
        "/rest/api/2/user",
        {
            "name": USER,
            "password": user_password,
            "emailAddress": f"{USER}@example.invalid",
            "displayName": "Factory Trial",
            "applicationKeys": ["jira-software"],
        },
    )
    token = signed_in(url, USER, user_password).call(
        "POST", "/rest/pat/latest/tokens", {"name": "trial", "expirationDuration": 1}
    )["rawToken"]

    def ticket(title: str, priority: str, labels: list[str]) -> str:
        fields = {
            "project": {"key": PROJECT},
            "summary": title,
            "description": f"Made up for a trial of the adapter. {title}.\n\nRepo: any",
            "issuetype": {"name": "Task"},
            "priority": {"name": priority},
            "labels": labels,
        }
        return admin.call("POST", "/rest/api/2/issue", {"fields": fields})["key"]

    first = ticket("Say hello", "High", [READY])
    second = ticket("Say goodbye", "Low", [READY])
    ticket("Not ready yet", "Medium", [])
    finished = ticket("Already done", "Medium", [READY])
    admin.call(
        "POST",
        "/rest/api/2/issueLink",
        {"type": {"name": "Blocks"}, "inwardIssue": {"key": first}, "outwardIssue": {"key": second}},
    )
    path = f"/rest/api/2/issue/{finished}/transitions"
    done = next(t for t in admin.call("GET", path)["transitions"] if t["to"]["statusCategory"]["key"] == "done")
    admin.call("POST", path, {"transition": {"id": done["id"]}})
    return token


def seed(url: str, password: str, user_password: str) -> str:
    try:
        return fill(url, password, user_password)
    except (ServiceError, NotFound) as e:
        raise Problem(f"Jira refused to be filled: {e}") from None


def database_env(host: str, password: str) -> str:
    """What the database and Jira are both started with, so that Jira's setup never asks for a database."""
    return (
        f"POSTGRES_USER=jira\nPOSTGRES_DB=jira\nPOSTGRES_PASSWORD={password}\n"
        "POSTGRES_INITDB_ARGS=--encoding=UNICODE --lc-collate=C --lc-ctype=C\n"
        f"ATL_DB_TYPE=postgres72\nATL_DB_DRIVER=org.postgresql.Driver\nATL_JDBC_URL=jdbc:postgresql://{host}/jira\n"
        f"ATL_JDBC_USER=jira\nATL_JDBC_PASSWORD={password}\n"
    )


def origin() -> str:
    """The kit's own repo on GitHub, as owner/name, and "" where it isn't one."""
    said = subprocess.run(["git", "-C", str(KIT), "remote", "get-url", "origin"], capture_output=True, text=True)
    found = re.search(r"github\.com[:/]([\w.-]+/[\w.-]+?)(?:\.git)?/?$", said.stdout.strip())
    return found[1] if found else ""


def settings(folder: Path, url: str, repo: str) -> str:
    """For a test factory. Its repo is branch_only, so that made-up tickets never open an MR."""
    name = repo.rsplit("/", 1)[-1]
    repos = f'["{name}"]' if repo else "[]"
    code = f"""
[code]
kind = "github"
branch_only = {repos}

[code.projects]
{name} = "{repo}"
"""
    return f"""[supervisor]
state_dir = "{folder / "factory-state"}"
control_dir = "{folder / "factory-control"}"

[scope]
user = "{USER}"
projects = ["{PROJECT}"]
repos = {repos}

[tickets]
kind = "jira"
url = "{url}"
token_env = "{TOKEN_ENV}"
{code if repo else ""}"""


def up(folder: Path, version: str, port: int, licence_file: str) -> None:
    docker_ready()
    licence = licence_text(licence_file)
    if read_record(folder) is not None:
        raise Problem("A trial Jira is already there: remove it first with `down`.")
    run = secrets.token_hex(4)
    name = f"software-factory-jira-{run}"
    url = f"http://127.0.0.1:{port}"
    admin_password, user_password = secrets.token_urlsafe(18), secrets.token_urlsafe(18)
    folder.mkdir(parents=True, exist_ok=True, mode=0o700)
    record = {"run": run, "container": name, "database": f"{name}-db", "volume": name, "network": name, "url": url}
    write_secret(folder / RECORD, json.dumps(record))
    write_secret(folder / "env", f"ADMIN_PASSWORD={admin_password}\nUSER_PASSWORD={user_password}\n")
    write_secret(folder / "database.env", database_env(f"{name}-db", secrets.token_urlsafe(18)))
    label = ("--label", f"{LABEL}={run}")
    settings_for = ("--env-file", str(folder / "database.env"), "--network", name)
    docker("network", "create", *label, name)
    docker("volume", "create", *label, name)
    print(f"Starting {IMAGE}:{version} on {url}. The first start takes some minutes.", flush=True)
    docker("run", "--detach", "--name", f"{name}-db", *label, *settings_for, DATABASE)
    docker(
        "run", "--detach", "--name", name, *label, *settings_for,
        "--publish", f"127.0.0.1:{port}:8080", "--volume", f"{name}:{HOME}",
        "--env", "JVM_MINIMUM_MEMORY=1024m", "--env", "JVM_MAXIMUM_MEMORY=2048m",
        f"{IMAGE}:{version}",
    )  # fmt: skip
    wait_for(lambda: state(url) in ("FIRST_RUN", "RUNNING"), START_SECONDS, f"Jira didn't answer on {url}.")
    set_up(url, licence, admin_password, folder / "env")
    print("Making the project, the user and the tickets.", flush=True)
    token = seed(url, admin_password, user_password)
    with (folder / "env").open("a") as env:
        env.write(f"{TOKEN_ENV}={token}\n")
    write_secret(folder / "factory.toml", settings(folder, url, origin()))
    print(f"Jira answers on {url}. Test settings: {folder / 'factory.toml'}. Tokens: {folder / 'env'}.")


def trials(jira: JiraIssues) -> list[tuple[str, Callable[[], None]]]:
    """Every call of the adapter, each with what must come back."""
    made: list[str] = []

    def expect(found: object, wanted: object) -> None:
        if found != wanted:
            raise AssertionError(f"expected {wanted!r}, got {found!r}")

    def settings_check() -> None:
        expect([issue["text"] for issue in jira.problems([PROJECT])], [])

    def users() -> None:
        expect((jira.has_user(USER), jira.has_user("nobody-here")), (True, False))

    def ready() -> None:
        found = {t.title: t for t in jira.ready()}
        expect(sorted(found), ["Say goodbye", "Say hello"])
        expect(found["Say hello"].priority, "High")
        expect(found["Say hello"].rank < found["Say goodbye"].rank, True)

    def blockers() -> None:
        found = {t.title: t for t in jira.ready()}
        expect(jira.blockers(found["Say goodbye"]), [found["Say hello"].key])
        expect(jira.blockers(found["Say hello"]), [])

    def create() -> None:
        made.append(jira.create(PROJECT, "Made by the adapter", "A new ticket.\n\nRepo: any"))
        ticket = jira.get(made[0])
        expect((ticket.title, ticket.closed), ("Made by the adapter", False))

    def link() -> None:
        first = next(t.key for t in jira.ready() if t.title == "Say hello")
        jira.link(made[0], first)
        expect(jira.blockers(jira.get(made[0])), [first])

    def labels() -> None:
        jira.add_label(made[0], "ai-claimed")
        expect("ai-claimed" in jira.get(made[0]).labels, True)
        jira.remove_label(made[0], "ai-claimed")
        expect("ai-claimed" in jira.get(made[0]).labels, False)

    def assign() -> None:
        jira.assign(made[0], USER)
        expect(jira.get(made[0]).assignee, USER)

    def comment() -> None:
        jira.comment(made[0], "[factory] a comment\nwith two lines")

    def comments() -> None:
        found = jira.comments(made[0])[-1]
        expect((found["author"], found["text"].splitlines()), (USER, ["[factory] a comment", "with two lines"]))
        expect(abs(found["at"] - time.time()) < 600, True)

    def updated() -> None:
        expect(sorted(jira.updated([made[0], f"{PROJECT}-9999"])), [made[0]])

    calls = (settings_check, users, ready, blockers, create, link, labels, assign, comment, comments, updated)
    return [(call.__name__.replace("_", " "), call) for call in calls]


def check(folder: Path = FOLDER) -> int:
    record = read_record(folder)
    if record is None:
        raise Problem("There is no trial Jira: start one with `up`.")
    os.environ[TOKEN_ENV] = read_env(folder).get(TOKEN_ENV, "")
    if not os.environ[TOKEN_ENV]:
        raise Problem("The trial Jira's setup didn't finish: run `down`, then `up` again.")
    jira = JiraIssues(Rest(record["url"], TOKEN_ENV, name=JiraIssues.name), [])
    failed = 0
    for name, call in trials(jira):
        try:
            call()
        except (ServiceError, AssertionError, LookupError, StopIteration, ValueError) as e:
            failed += 1
            print(f"FAIL  {name}: {e}")
        else:
            print(f"pass  {name}")
    print(f"{failed} failed" if failed else "Every call passed.")
    return 1 if failed else 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="A throwaway Jira to try the adapter against.")
    parser.add_argument("--folder", type=Path, default=FOLDER, help="where the trial's files go")
    sub = parser.add_subparsers(dest="what", required=True)
    start = sub.add_parser("up", help="start Jira, set it up and fill it")
    start.add_argument("--licence", default="", help="a file with the test licence")
    start.add_argument("--version", default=VERSION, help=f"the image's tag (default {VERSION})")
    start.add_argument("--port", type=int, default=PORT, help=f"its port on 127.0.0.1 (default {PORT})")
    sub.add_parser("check", help="try every call of the adapter")
    sub.add_parser("down", help="remove all of it")
    args = parser.parse_args(argv)
    folder = args.folder.resolve()
    if args.what == "up":
        up(folder, args.version, args.port, args.licence)
    elif args.what == "down":
        docker_ready(memory=0)
        down(folder)
    else:
        return check(folder)
    return 0


if __name__ == "__main__":
    sys.exit(main())
