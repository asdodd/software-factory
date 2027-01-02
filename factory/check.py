"""What is not set up right: the settings, the tokens, and the connections to the ticket and code tools.

    python3 -B -m factory.check --config factory.toml

It changes nothing: the files it tries the guard on are in a temporary folder that it removes. The board runs it
when it starts and every few minutes, and lists what it finds.
"""

import argparse
import json
import os
import re
import shlex
import shutil
import stat
import subprocess
import sys
import tempfile
import tomllib
import zipfile
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from factory import git_access, model_access, needed, plugins, services, sign_in, went_back
from factory.agent import DEFAULT_AGENT
from factory.config import load_config
from factory.remote import NO_REVIEWERS, Issue
from factory.review_posts import MARK
from factory.tracker import Scope, ServiceError
from factory.version import KIT

EXAMPLE = Path(__file__).parent / "factory.example.toml"
AGENTS = "Agents"
IMAGES = (".png", ".jpg", ".jpeg", ".tif", ".tiff", ".gif", ".bmp")
GUARD_SECONDS = 5
MARKED_SECONDS = 30
MARKED_AT_ONCE = 8
MARKED = f"{MARK} and confidential"
WITHHELD = -2
MANAGED = Path("/Library/Application Support/ClaudeCode" if sys.platform == "darwin" else "/etc/claude-code")
BLOCKED = 2
NO_TESSERACT = "tesseract isn't installed, so the guard can't check screenshots"


def issue(text: str, fix: str, *stops: str) -> Issue:
    return Issue(text=text, fix=fix, stops=list(dict.fromkeys(stops)))


def signed_out(state_dir: str | Path, computer: str) -> list[Issue]:
    """What a run of the agent's program found, so the board needs no command that looks at the account."""
    program = sign_in.read(state_dir).get("program")
    if not program:
        return []
    access = model_access.accesses().get(program)
    how = (access and access.sign_in) or f"sign in to {program} in a terminal"
    wait = sign_in.RETRY_SECONDS // 60
    return [
        issue(
            f"The agent's program, {program}, is signed out",
            f"On {computer}, {how}. Tickets then go on by themselves within {wait} minutes.",
            AGENTS,
        )
    ]


def _placeholders(name: str, value: object) -> Iterator[str]:
    if isinstance(value, dict):
        for key, inner in value.items():
            yield from [name] if key.startswith("<") else _placeholders(f"{name}.{key}", inner)
    elif isinstance(value, list):
        for inner in value:
            yield from _placeholders(name, inner)
    elif isinstance(value, str) and value.startswith("<") and value.endswith(">"):
        yield name


def _branch_only(cfg: dict) -> Iterator[Issue]:
    try:
        listed = services.branch_only_set(cfg)
    except TypeError as e:
        yield issue("The branch-only repos can't be read", f'{e}, such as branch_only = ["payroll"].')
        return
    known = services.projects(cfg)
    if empty := ", ".join(name for name in listed if "/" in name and not services.stands_for(name, known)):
        yield issue(
            f"branch_only names a group with no repo in [code.projects]: {empty}",
            "Correct the group in [code] branch_only, or add its repos to [code.projects].",
        )
    if unknown := ", ".join(name for name in listed if "/" not in name and not services.stands_for(name, known)):
        yield issue(
            f"branch_only names a repo that isn't in [code.projects]: {unknown}",
            "Correct the name in [code] branch_only, or add the repo to [code.projects].",
        )


def _targets(cfg: dict) -> Iterator[Issue]:
    try:
        unknown = ", ".join(name for name in services.targets(cfg) if name not in services.projects(cfg))
    except TypeError as e:
        yield issue("The target branches can't be read", f'{e}, such as portal = "develop".')
        return
    if unknown:
        yield issue(
            f"[code.targets] names a repo that isn't in [code.projects]: {unknown}",
            "Correct the name in [code.targets], or add the repo to [code.projects].",
        )


def _settings(cfg: dict, unfilled_in: list[Issue]) -> Iterator[Issue]:
    names = services.names(cfg)
    parts = {**cfg, "agent.models": cfg.get("agent", {}).get("models", {})}
    unfilled = {
        part: list(dict.fromkeys(_placeholders(part, parts.get(part, {}))))
        for part in ("scope", "tickets", "code", "limits", "agent.models")
    }
    if any(unfilled.values()):
        stops = {"tickets": names[0], "code": names[-1], "agent.models": AGENTS}
        yield issue(
            "Some settings still hold a placeholder",
            f"Fill in {', '.join(name for held in unfilled.values() for name in held)}.",
            *(stops[part] for part, held in unfilled.items() if held and part in stops),
        )
    problem = Scope.from_config(cfg["scope"]).problem() if "scope" in cfg else "there is no [scope]"
    if problem and not unfilled_in:
        yield issue("The factory doesn't know which tickets are yours", f"In [scope]: {problem}.")
    yield from _branch_only(cfg)
    yield from _targets(cfg)
    start = cfg.get("launcher", {}).get("start")
    if not start:
        yield issue("Agents can't start", "Set start and stop in [launcher].", AGENTS)
    elif not shutil.which(start[0]):
        yield issue(
            "Agents can't start on this machine",
            f"[launcher] uses {start[0]}, which isn't installed here. Without systemd, use factory.local.",
            AGENTS,
        )
    program = {**DEFAULT_AGENT, **cfg.get("agent", {})}["first"][0]
    if not shutil.which(program):
        yield issue("Agents have no program to run", f"[agent] uses {program}, which isn't installed here.", AGENTS)


def _connections(cfg: dict) -> Iterator[Issue]:
    names = services.names(cfg)
    if services.is_file(cfg):
        try:
            services.make_tracker(cfg).ready(Scope.from_config(cfg.get("scope")))
        except ServiceError as e:
            yield issue(e.short, "", e.service)
        except (KeyError, OSError):
            yield issue("Tickets can't be read", "[tickets] path should name the tickets file.", *names)
        return
    try:
        yield from services.tickets(cfg).problems(cfg.get("scope", {}).get("projects", []))
    except SystemExit as e:
        yield issue("Tickets can't be read", f"{e}.", names[0])
    try:
        yield from services.code(cfg).problems()
    except SystemExit as e:
        yield issue("Code can't be read", f"{e}.", names[-1])


def _guard_command() -> str | None:
    """The guard's command as the agent settings name it, if it runs before both ways of reading a file."""
    try:
        settings = json.loads((KIT / ".claude" / "settings.json").read_text())
        for entry in settings["hooks"]["PreToolUse"]:
            matcher = entry.get("matcher", "")
            if matcher not in ("", "*") and not all(re.fullmatch(matcher, tool) for tool in ("Read", "Bash")):
                continue
            for hook in entry["hooks"]:
                if hook["type"] == "command" and f"{MARK}-guard.py" in hook["command"]:
                    return str(hook["command"])
    except (OSError, ValueError, LookupError, AttributeError, TypeError, re.error):
        pass
    return None


def _reads(file: Path) -> list[tuple[str, dict[str, str]]]:
    """The two ways an agent reads a file, as its tool calls name them."""
    return [("Read", {"file_path": str(file)}), ("Bash", {"command": f"cat {shlex.quote(str(file))}"})]


def _pdf(path: Path, title: str, lines: list[str]) -> None:
    text = " ".join(f"({line}) Tj T*" for line in lines)
    page = f"BT /F1 12 Tf 14 TL 72 760 Td {text} ET"
    objects = [
        "<< /Type /Catalog /Pages 2 0 R >>",
        "<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        (
            "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >>"
            " >> >>"
        ),
        f"<< /Length {len(page)} >>\nstream\n{page}\nendstream",
        "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
        f"<< /Title ({title}) >>",
    ]
    out, starts = "%PDF-1.4\n", []
    for number, body in enumerate(objects, 1):
        starts.append(len(out))
        out += f"{number} 0 obj\n{body}\nendobj\n"
    table = "".join(f"{start:010} 00000 n \n" for start in starts)
    size = len(objects) + 1
    out += f"xref\n0 {size}\n0000000000 65535 f \n{table}"
    out += f"trailer\n<< /Size {size} /Root 1 0 R /Info 6 0 R >>\nstartxref\n{out.index('xref')}\n%%EOF\n"
    path.write_bytes(out.encode("ascii"))


def _marked_files(folder: Path) -> dict[Path, str]:
    """One made-up file for each place the guard reads a marking from, with what that place is called."""
    marked = MARKED
    plain = "Made up to try the guard"
    found = {}
    for name, part, what in (
        ("layout.pptx", "ppt/slideLayouts/a.xml", "a slide layout"),
        ("master.pptx", "ppt/slideMasters/a.xml", "a slide master"),
        ("notes.pptx", "ppt/notesMasters/a.xml", "a notes master"),
        ("handout.pptx", "ppt/handoutMasters/a.xml", "a handout master"),
        ("header.docx", "word/header1.xml", "a document's header"),
        ("footer.docx", "word/footer1.xml", "a document's footer"),
        ("properties.docx", "docProps/core.xml", "document properties"),
        ("custom.docx", "customXml/item1.xml", "a document's custom data"),
        ("styles.odt", "styles.xml", "OpenDocument styles"),
        ("meta.odt", "meta.xml", "OpenDocument properties"),
        ("print.xlsx", "xl/worksheets/sheet1.xml", "a spreadsheet's print header"),
    ):
        inner = f"<oddHeader>{marked}</oddHeader>" if part.startswith("xl/") else f"<t>{marked}</t>"
        with zipfile.ZipFile(folder / name, "w") as z:
            z.writestr(part, inner)
        found[folder / name] = what
    _pdf(folder / "properties.pdf", marked, [plain])
    found[folder / "properties.pdf"] = "PDF properties"
    _pdf(folder / "page.pdf", plain, [marked, *[plain] * 9])
    found[folder / "page.pdf"] = "the top of a PDF's page"
    for name, what in (("mail.eml", "an email's header"), ("mail.msg", "an Outlook email's subject")):
        (folder / name).write_text(f"Subject: {marked}\n\n{plain}.\n")
        found[folder / name] = what
    return found


def _refused(said: str) -> set[str]:
    """The names of the files the guard's answer lists as marked, or as ones it couldn't check."""
    names, refused = set(), False
    for line in said.splitlines():
        if not line.startswith(" "):
            refused = line.startswith(("MARKING (", "UNCHECKED ("))
        elif refused:
            names.add(Path(line.strip().split(" [")[0]).name)
    return names


def _withheld(answer: str, args: dict[str, str], seconds: int) -> str:
    """What the guard said when it changed a shell command to leave files out, or "" if one of them still shows."""
    try:
        said = json.loads(answer)["hookSpecificOutput"]
        command, why = said["updatedInput"]["command"], str(said["additionalContext"])
    except (ValueError, KeyError, TypeError):
        return ""
    if command == args.get("command"):
        return ""
    try:
        shown = subprocess.run(command, shell=True, cwd=KIT, capture_output=True, timeout=seconds).stdout
    except (OSError, subprocess.TimeoutExpired):
        return ""
    left_out = [Path(word) for word in shlex.split(args["command"]) if Path(word).name in _refused(why)]
    return "" if any(file.read_bytes() in shown for file in left_out) else why


def _ask_guard(
    command: str, tool: str, args: dict[str, str], state: Path, seconds: int = GUARD_SECONDS
) -> tuple[int, str]:
    """Run the hook as the agent program does before a tool call: its exit code, or WITHHELD, and what it said."""
    call = {"hook_event_name": "PreToolUse", "tool_name": tool, "tool_input": args}
    try:
        done = subprocess.run(
            command,
            shell=True,
            cwd=KIT,
            input=json.dumps({**call, "cwd": str(KIT)}),
            capture_output=True,
            text=True,
            errors="replace",
            timeout=seconds,
            env={**os.environ, "CLAUDE_PROJECT_DIR": str(KIT), f"{MARK.upper()}_GUARD_HOME": str(state)},
        )
    except subprocess.TimeoutExpired:
        return -1, f"no answer in {seconds} seconds"
    except OSError as e:
        return -1, str(e)
    if done.returncode == 0 and (why := _withheld(done.stdout, args, seconds)):
        return WITHHELD, why
    return done.returncode, done.stderr.strip()


def _guard() -> Iterator[Issue]:
    """Try the guard on made-up files: one without a marking, and one for each kind of marking it reads.

    Silence alone doesn't show that it ran.

    A script that is missing exits 2 like a block, so only the guard's own words count as one.
    """
    command = _guard_command()
    if command is None:
        yield issue(
            "The guard isn't set up for agents",
            "Put back its PreToolUse hook, for Read and Bash: git restore .claude/settings.json in the factory's"
            " folder.",
            AGENTS,
        )
        return
    with tempfile.TemporaryDirectory() as tmp:
        calls = []
        for name, subject in (("plain", "made-up test"), ("marked", MARKED)):
            file = Path(tmp) / f"{name}.eml"
            file.write_text(f"Subject: {subject}\n\nMade up to try the guard.\n")
            calls += [(tool, args, GUARD_SECONDS) for tool, args in _reads(file)]
        kinds = _marked_files(Path(tmp))
        files = list(kinds)
        for first in range(0, len(files), MARKED_AT_ONCE):
            named = " ".join(shlex.quote(str(file)) for file in files[first : first + MARKED_AT_ONCE])
            calls.append(("Bash", {"command": f"cat {named}"}, MARKED_SECONDS))
        state = Path(tmp) / "state"
        with ThreadPoolExecutor(len(calls)) as pool:
            answers = list(pool.map(lambda call: _ask_guard(command, call[0], call[1], state, call[2]), calls))
    blocks = [code == WITHHELD or (code == BLOCKED and said.startswith("Blocked by the")) for code, said in answers]
    broken = [said for (code, said), block in zip(answers, blocks, strict=True) if code != 0 and not block]
    if broken:
        last = (broken[0].splitlines() or ["nothing"])[-1].strip()
        yield issue(
            "The guard can't start",
            f"It said: {last[:200]}. Check that python3 and bash are installed here, and put its files back with "
            "git restore hooks in the factory's folder.",
            AGENTS,
        )
    elif any(blocks[:2]):
        yield issue(
            "The guard blocks every file",
            f"Agents can't work until it is fixed. It said: {' '.join(answers[blocks.index(True)][1].split())[:300]}",
            AGENTS,
        )
    else:
        refused = {
            name for (_, said), block in zip(answers[4:], blocks[4:], strict=True) if block for name in _refused(said)
        }
        missed = [what for file, what in kinds.items() if file.name not in refused]
        if missed or not all(blocks[2:4]):
            named = f"It missed a marking in: {', '.join(missed)}. " if missed else ""
            yield issue(
                "The guard lets marked files through",
                f"{named}Stop the factory (python3 -m factory stop), look at git status in its folder, "
                "and put the guard's files back with git restore hooks.",
                AGENTS,
            )


def _settings_files() -> Iterator[tuple[Path, bool, OSError | None]]:
    """Each settings file the agent's program reads, and whether it is a managed one."""
    own = Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude")
    yield KIT / ".claude" / "settings.json", False, None
    yield KIT / ".claude" / "settings.local.json", False, None
    yield own / "settings.json", False, None
    yield MANAGED / "managed-settings.json", True, None
    dropins = MANAGED / "managed-settings.d"
    try:
        names = sorted(os.listdir(dropins))
    except FileNotFoundError:
        return
    except OSError as e:
        yield dropins, True, e
        return
    for name in names:
        if name.endswith(".json") and not name.startswith("."):
            yield dropins / name, True, None


def _switch(settings: dict, managed: bool) -> str | None:
    """The setting in this file that stops the kit's hooks from running."""
    if settings.get("disableAllHooks") is True:
        return "disableAllHooks"
    if not managed:
        return None
    if settings.get("allowManagedHooksOnly") is True:
        return "allowManagedHooksOnly"
    only = settings.get("strictPluginOnlyCustomization", False)
    if only is not False and (not isinstance(only, list) or "hooks" in only):
        return "strictPluginOnlyCustomization"
    return None


def _hooks_off() -> Iterator[Issue]:
    """Settings files that switch hooks off, so the guard never runs, and ones that can't be read. Only reads."""
    for path, managed, unlisted in _settings_files():
        try:
            if unlisted:
                raise unlisted
            if not stat.S_ISREG(path.stat().st_mode):
                raise OSError("it isn't a file")
            text = path.read_bytes()
            settings = json.loads(text) if text.strip() else {}
            if not isinstance(settings, dict):
                raise ValueError("it doesn't hold a JSON object")
        except FileNotFoundError:
            continue
        except (OSError, ValueError, RecursionError) as e:
            why = e.strerror if isinstance(e, OSError) and e.strerror else str(e)
            yield issue(
                f"A settings file can't be read: {path}",
                f"{why}. It may switch hooks off, which would leave agents without the guard. Make it readable JSON.",
            )
            continue
        key = _switch(settings, managed)
        if key:
            who = "Ask whoever manages this computer to take" if managed else "Take"
            yield issue(
                f"Hooks are switched off in {path}",
                f"{who} {key} out of that file: the guard is a hook, so agents run without it.",
                AGENTS,
            )


def warning(one: Issue) -> bool:
    """Whether it is only worth knowing: nothing stops, and nothing is checked more often."""
    known = one["text"] == NO_TESSERACT or one["text"].startswith((NO_REVIEWERS, went_back.TITLE))
    return known or one.get("noted", False)


def _has_images(root: Path) -> bool:
    """Whether a cloned repo or a ticket holds an image, which an agent can't read unchecked."""
    attached = root.glob("tickets/*/attachments/*")
    if any(path.suffix.lower() in IMAGES for path in attached):
        return True
    wanted = [f":(icase)*{suffix}" for suffix in IMAGES]
    return any(
        subprocess.run(["git", "-C", str(repo), "ls-files", "--", *wanted], capture_output=True).stdout
        for repo in root.glob("repos/*")
        if (repo / ".git").exists()
    )


def _tesseract(root: Path) -> Iterator[Issue]:
    if shutil.which("tesseract") or not _has_images(root):
        return
    if sys.platform == "darwin":
        command = "brew install tesseract"
    elif shutil.which("dnf"):
        command = "sudo dnf install tesseract"
    else:
        command = "sudo apt-get install tesseract-ocr"
    yield issue(NO_TESSERACT, f"It is optional. To let agents read those images, install it: {command}.")


CLASHING = {
    "tickets": "ticket tool",
    "code": "code tool",
    "model": "way to reach models",
    "probe": "kind of check",
    "tab": "page",
}


def _plugins() -> Iterator[Issue]:
    if old := plugins.left_behind():
        yield issue(
            f"The folder {plugins.OLD}/ is now {plugins.FOLDER.name}/. Still in the old one: {', '.join(old)}",
            f"Move them to {plugins.FOLDER.name}/. They work until then.",
        )
    for kind, name, files in plugins.clashes():
        yield issue(
            f"More than one plug-in brings the {CLASHING[kind]} {name!r}: {', '.join(files)}",
            f"Only the one in {files[-1]} is used. Delete the others, or give them other names.",
        )
    for name, why in plugins.BROKEN.items():
        yield issue(
            f"The plug-in {name} can't be used, so the factory goes on without it",
            f"{why}. Correct or delete plugins/{name}, and start the factory again.",
        )


def used(path: str | Path) -> list[str]:
    """What the factory has to be connected to."""
    try:
        return [*services.names(load_config(path)), AGENTS]
    except (OSError, ValueError, AttributeError, TypeError):
        return [*services.names({}), AGENTS]


def find(path: str | Path) -> list[Issue]:
    """Every problem, each with its fix. An empty list means the setup works."""
    names = used(path)
    guard = [*_guard(), *_hooks_off(), *_plugins()]
    if Path(path).resolve() == EXAMPLE.resolve():
        return [
            issue(
                "This is the example setup, so no real tickets show",
                "Make factory.toml with python3 -m factory setup, and start the board again.",
                *names,
            ),
            *guard,
        ]
    try:
        cfg = load_config(path)
    except (OSError, tomllib.TOMLDecodeError) as e:
        return [issue("The settings can't be read", f"{path}: {e}", *names), *guard]
    lacking = needed.missing(cfg)
    found: list[Issue] = [*guard, *_tesseract(Path(path).resolve().parent), *lacking]
    parts = [lambda: _settings(cfg, lacking)]
    if not any(one["setting"].startswith(("code.", "tickets.")) for one in lacking):
        parts += [lambda: _connections(cfg), lambda: (one.issue for one in git_access.problems(cfg))]
    for part in parts:
        try:
            found.extend(part())
        except (AttributeError, TypeError):
            found.append(
                issue(
                    "The settings have the wrong shape",
                    "Compare them with factory.example.toml and factory.trackers.example.toml.",
                    *names,
                )
            )
    return list({one["text"]: one for one in found}.values())


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Check the settings and the connections.")
    parser.add_argument("--config", default="factory.toml")
    found = find(parser.parse_args(argv).config)
    for one in found:
        print(f"{one['text']}. {one['fix']}")
    print(f"{len(found)} issue(s)" if found else "Everything is set up.")
    return 1 if any(not warning(one) for one in found) else 0


if __name__ == "__main__":
    sys.exit(main())
