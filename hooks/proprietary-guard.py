#!/usr/bin/env python3
"""Proprietary guard: a Claude Code PreToolUse hook that blocks reading proprietary files.

Before a Read, Grep or Bash call, it finds the files the call would touch, runs the
proprietary check on each one that hooks/proprietary-scope.conf says to check, and
blocks the call (exit 2) if any has a proprietary marking, can't be checked, or
mentions "proprietary" in its body without a clearance. On macOS, and on
Linux with bubblewrap, a shell command runs without such files instead. It also blocks
writes to the guard's own files. It never prints a file's text, only where the word matched.

    python3 -B hooks/proprietary-guard.py           hook mode (JSON on stdin)
    python3 -B hooks/proprietary-guard.py --scan P  check files or folders, print results

See docs/proprietary-check.md. Standard library only; keep the copy in the other kit
in step (only proprietary-scope.conf differs).
"""
import fnmatch
import glob
import hashlib
import json
import os
import re
import shlex
import stat
import subprocess
import sys
import time
import zipfile
from array import array
from shutil import which

HOOKS = os.path.dirname(os.path.realpath(__file__))
KIT = os.path.dirname(HOOKS)
CHECK = os.path.join(HOOKS, "proprietary-check.sh")
SCOPE = os.path.join(HOOKS, "proprietary-scope.conf")
STATE = os.path.realpath(os.path.expanduser(
    os.environ.get("PROPRIETARY_GUARD_HOME") or "~/.config/proprietary-guard"))
CLEARANCES = os.path.join(STATE, "clearances.tsv")
CLEAR = os.path.join(STATE, "clear.bin")
DOCUMENTS = os.path.join(STATE, "documents.jsonl")
OLD_CACHE = os.path.join(STATE, "checked.db")
MAX_KEPT_BYTES = 4 * 1024 * 1024
KIT_MAIN = "refs/remotes/origin/main"

# Files the shell check handles (structure-aware); everything else is searched as bytes.
DOCS = set(".docx .docm .dotx .pptx .pptm .potx .ppsx .xlsx .xlsm .xltx .vsdx .odt .odp .ods "
           ".doc .dot .rtf .ppt .pps .pot .xls .xlt .pdf .eml .msg "
           ".png .jpg .jpeg .tif .tiff .gif .bmp".split())
WORD = b"proprietary"
WORD16 = "proprietary".encode("utf-16-le")
IMAGES = set(".png .jpg .jpeg .tif .tiff .gif .bmp".split())
MAX_FILES_INSIDE = 200000   # files walked under a folder inside the kit
MAX_FILES_OUTSIDE = 50000   # files walked under a folder outside the kit
DEADLINE = 480              # seconds; stay under the hook timeout and fail closed
SHELL_WAIT_SECONDS = 60
SANDBOX = "/usr/bin/sandbox-exec"
BWRAP = ["--die-with-parent", "--dev-bind", "/", "/", "--unshare-pid", "--proc", "/proc"]
MAX_COMMAND = 200000
# A folder named in a shell command is checked only if the command can read file contents.
READERS = re.compile(r"\b(grep|egrep|fgrep|rg|ag|ack|find|xargs|cat|less|more|head|tail|strings|od|xxd|hexdump|"
                     r"unzip|zipinfo|tar|zip|7z|markitdown|docling|pandoc|pdftotext|pdfimages|pdftoppm|soffice|"
                     r"libreoffice|ocrmypdf|tesseract|python3?|node|perl|ruby|awk|sed|for|while|diff|cmp|git\s+(grep|diff|show|log\s+-p))\b"
                     r"|\bcp\s[^;&|]*(?<=\s)(-[a-zA-Z]*[rRa]|--recursive|--archive)|\b(rsync|ditto|scp)\b|\$\(<"
                     r"|\bgit\s[^;&|]*(?<=\s)(grep|diff|show|blame|cat-file|archive|log\s[^;&|]*(-p|--patch))\b"
                     r"|\bgit\s[^;&|]*(?<=\s)log\s[^;&|]*(?<=\s)-[uL]")
NAMES_ONLY = set("cd pushd popd pwd ls echo printf true false mkdir test [ sleep".split())
GIT_NAMES_ONLY = set("status branch add commit push fetch checkout switch rev-parse remote merge-base log".split())
FILE_READERS = set("cat head tail wc grep egrep fgrep rg sort uniq cut nl diff cmp".split())
BESIDE_GIT = NAMES_ONLY | FILE_READERS | {"find", "tr"}
RUNS_ANOTHER = ("-exec", "-ok", "--pre", "--comp")
GIT_READS_ONLY = set("status rev-parse remote merge-base ls-files log".split())
GIT_LOG_NAMES = re.compile(r"-\d+|-n|--(oneline|graph|decorate|all|merges|no-merges|first-parent|reverse|follow|"
                           r"abbrev-commit|stat|shortstat|numstat|name-only|name-status|format|pretty|date|author|"
                           r"grep|since|until|after|before|max-count)(=.*)?")
SHELL_PARTS = re.compile(r"'[^']*'|\"(?:\\.|[^\"\\])*\"|\\.|[0-9]*>(?:&[0-9]|>?\s*/dev/null)(?![\w./-])"
                         r"|(?P<op>[();|&\n]+)|.", re.S)
LEAVE_OUT = ":(exclude,top,literal)"
MESSAGE_FLAGS = {"git": {"-m", "-am", "--message"},
                 "gh": {"-b", "-t", "-m", "-n", "--body", "--title", "--message", "--notes"},
                 "glab": {"-d", "-t", "-m", "--description", "--title", "--message"}}
INTERPRETERS = re.compile(r"(ba|z|da|k)?sh|python[\d.]*|node|perl|ruby")
CODE_FLAG = re.compile(r"-[A-Za-z]*[cepE]")
SILENT_REDIRECTS = r"[0-9]*>(&[0-9]|>?\s*/dev/null)(?![\w./-])"
# Grep (ripgrep) skips binary files, so a folder search can't show these formats' text.
GREP_SKIPS = DOCS - {".eml", ".rtf"}
WRITE_WORDS = re.compile(r"(>|\bsed\s+-i|\brm\b|\bmv\b|\bcp\b|\btee\b|\bchmod\b|\btruncate\b|\bgit\s+(checkout|restore|reset|rm|mv)\b|\bln\b|\bperl\s+-[a-z]*i)")


class Blocked(Exception):
    pass


class TooBig(Blocked):
    pass


def realpath(p, base):
    return os.path.realpath(os.path.join(base, os.path.expanduser(p)))


def inside(p, root):
    return p == root or p.startswith(root.rstrip("/") + "/")


# ---------- scope ----------

def load_scope():
    rules = []
    with open(SCOPE) as fh:
        for line in fh:
            line = line.split("#", 1)[0].strip()
            if line:
                verb, pat = line.split(None, 1)
                pat = os.path.expanduser(pat.strip())
                rules.append((verb, pat.startswith("/"), re.compile(fnmatch.translate(pat)).match))
    return rules


def proposal_title(p):
    rel = os.path.relpath(p, KIT).split(os.sep)
    if len(rel) < 2 or rel[0] != "proposals":
        return None
    try:
        with open(os.path.join(KIT, "proposals", rel[1], "proposal.yaml")) as fh:
            for line in fh:
                m = re.match(r"title:\s*(.+?)\s*$", line)
                if m:
                    return m.group(1).strip("'\"")
    except OSError:
        pass
    return None


def docx_title(p):
    try:
        with zipfile.ZipFile(p) as z:
            m = re.search(rb"<dc:title>([^<]*)</dc:title>", z.read("docProps/core.xml"))
            return m.group(1).decode("utf-8", "replace").strip() if m else None
    except Exception:
        return None


def needs_check(p, rules):
    """True if the scope says this file is checked."""
    rel = p[len(KIT) + 1:] if inside(p, KIT) else None
    for verb, anywhere, matches in rules:
        target = p if anywhere else rel
        if target is None or not matches(target):
            continue
        if verb == "ownbuild":
            title = proposal_title(p)
            if title and p.lower().endswith(".docx") and docx_title(p) == title:
                return False
            continue
        return verb == "check"
    return rel is None   # default: kit files exempt, anything outside the kit checked


# ---------- checking ----------

def is_document(p):
    return os.path.splitext(p)[1].lower() in DOCS


def classify(p):
    if is_document(p):
        try:
            r = subprocess.run(["bash", CHECK, p], capture_output=True, text=True, timeout=900)
        except subprocess.TimeoutExpired:
            return ["UNCHECKED: check timed out"]
        out = [l.strip() for l in r.stdout.splitlines() if l.strip() and l.strip() != "CLEAR"]
        if r.returncode != 0 and not out:
            out = ["UNCHECKED: check failed"]
        return out
    try:
        with open(p, "rb") as fh:
            data = fh.read(256 * 1024 * 1024).lower()
    except OSError as e:
        return ["UNCHECKED: cannot open (%s)" % e.strerror]
    return ["BODY: content"] if (WORD in data or WORD16 in data) else []


class Results:
    """Past results, which several guards can use at once: 8 bytes for each file that passed, and what was found
    in documents, whose check is slow. A text file with the word is read again each time.

    A result that is lost or damaged only means that its file is checked again.
    """

    def __init__(self):
        self.new_clear, self.new_documents = array("Q"), []
        self.clear, self.documents = set(), {}
        try:
            with open(CLEAR, "rb") as fh:
                data = fh.read()
            self.clear.update(memoryview(data[:len(data) // 8 * 8]).cast("Q"))
        except OSError:
            pass
        try:
            with open(DOCUMENTS, errors="replace") as fh:
                for line in fh:
                    try:
                        mark, labels = json.loads(line)
                        self.documents[int(mark)] = [str(label) for label in labels]
                    except (ValueError, TypeError):
                        continue
        except OSError:
            pass

    @staticmethod
    def mark(path, st):
        """A number for this file as it is now. Any change to it makes another one."""
        said = b"%s\0%d %d %d %d" % (os.fsencode(path), st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns)
        return int.from_bytes(hashlib.blake2b(said, digest_size=8).digest(), "big")

    def get(self, path, st):
        """The labels of a file that hasn't changed since its check, else None."""
        mark = self.mark(path, st)
        return [] if mark in self.clear else self.documents.get(mark)

    def add(self, path, st, labels):
        if not labels:
            self.new_clear.append(self.mark(path, st))
        elif is_document(path) and not any("unavailable" in label for label in labels):
            self.new_documents.append(json.dumps([self.mark(path, st), labels]) + "\n")

    def save(self):
        for path, data in ((CLEAR, self.new_clear.tobytes()), (DOCUMENTS, "".join(self.new_documents).encode())):
            if not data:
                continue
            try:
                os.makedirs(STATE, exist_ok=True)
                size = os.path.getsize(path) if os.path.exists(path) else 0
                fits = size + len(data) <= MAX_KEPT_BYTES and (path != CLEAR or size % 8 == 0)
                with open(path, "ab" if fits else "wb") as fh:
                    fh.write(data)
                if os.path.exists(OLD_CACHE):
                    os.unlink(OLD_CACHE)
            except OSError:
                pass


def load_clearances():
    rows = []
    try:
        with open(CLEARANCES) as fh:
            for line in fh:
                parts = line.rstrip("\n").split("\t")
                if len(parts) >= 2 and parts[0] in ("sha256", "path"):
                    rows.append((parts[0], parts[1]))
    except OSError:
        pass
    return rows


def sha256(p):
    h = hashlib.sha256()
    with open(p, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def is_cleared(p, rows):
    if any(k == "path" and fnmatch.fnmatch(p, v) for k, v in rows):
        return True
    shas = {v for k, v in rows if k == "sha256"}
    return bool(shas) and sha256(p) in shas


def kit_versions():
    """The git hash of each version of each file on the kit's main branch, as it was last fetched. Kept until it moves."""
    git = ["git", "-C", KIT]
    try:
        head = subprocess.run([*git, "rev-parse", "-q", "--verify", KIT_MAIN], capture_output=True, text=True)
        if head.returncode != 0:
            return set()
        kept = os.path.join(STATE, "kit-versions.txt")
        try:
            with open(kept) as fh:
                found = fh.read().split()
            if found[:1] == [head.stdout.strip()]:
                return set(found)
        except OSError:
            pass
        listed = subprocess.run([*git, "rev-list", "--objects", head.stdout.strip()], capture_output=True, text=True)
        if listed.returncode != 0:
            return set()
        found = [head.stdout.strip(), *(line.split(" ", 1)[0] for line in listed.stdout.splitlines())]
        os.makedirs(STATE, exist_ok=True)
        new = "%s.%d" % (kept, os.getpid())
        with open(new, "w") as fh:
            fh.write("\n".join(found) + "\n")
        os.replace(new, kept)
        return set(found)
    except OSError:
        return set()


def is_kit_copy(p, versions):
    with open(p, "rb") as fh:
        data = fh.read()
    return hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest() in versions


def files_for(target, limit=None):
    """Regular files a target names: itself, or every file under a folder."""
    if os.path.isfile(target):
        return [target]
    if not os.path.isdir(target):
        return []
    if not inside(target, KIT) and inside(KIT, target):
        return []   # an ancestor of the kit (/, ~): too broad to mean "read these files"
    cap = limit or (MAX_FILES_INSIDE if inside(target, KIT) else MAX_FILES_OUTSIDE)
    out = []
    for root, dirs, names in os.walk(target):
        dirs[:] = [d for d in dirs if d != ".git" and not inside(os.path.join(root, d), STATE)]
        for n in names:
            out.append(os.path.join(root, n))
            if len(out) > cap:
                raise TooBig("%s holds more than %d files, too many to check before this call. "
                             "Name the files or a smaller folder." % (target, cap))
    return out


def evaluate(targets, scan=False, grep_glob=None, unread=None):
    """Check every file the targets name. Returns (findings, counts). A folder that is too big, or takes too
    long, goes into `unread`, or raises Blocked without one."""
    rules = load_scope()
    results = Results()
    rows = load_clearances()
    start = time.time()
    findings = []   # (label, path, detail, cleared)
    counts = {"checked": 0, "exempt": 0}
    seen = set()
    to_check = []
    versions = None
    try:
        for t in targets:
            if inside(t, STATE):
                raise Blocked("%s is the proprietary guard's own state; agents don't read or change it." % t)
            try:
                files = files_for(t, limit=10 ** 9 if scan else None)
            except TooBig as e:
                if unread is None:
                    raise
                unread[t] = str(e)
                continue
            for f in files:
                if grep_glob is not None and f != t:
                    if os.path.splitext(f)[1].lower() in GREP_SKIPS:
                        continue
                    if grep_glob and "{" not in grep_glob and not (
                            fnmatch.fnmatch(os.path.basename(f), grep_glob)
                            or fnmatch.fnmatch(os.path.relpath(f, t), grep_glob.replace("**/", "*"))):
                        continue
                try:
                    st = os.lstat(f)
                    if stat.S_ISLNK(st.st_mode):
                        f = os.path.realpath(f)
                        st = os.stat(f)
                except OSError:
                    continue
                if f in seen or not stat.S_ISREG(st.st_mode):
                    continue
                seen.add(f)
                if needs_check(f, rules):
                    to_check.append((f, st, t))
                else:
                    counts["exempt"] += 1
        to_check.sort(key=lambda one: is_document(one[0]))
        for f, st, t in to_check:
            counts["checked"] += 1
            labels = results.get(f, st)
            if labels is None:
                took = time.time() - start
                if unread is not None and took > SHELL_WAIT_SECONDS:
                    unread[t] = ("%s was not checked completely in %d seconds. What was checked is saved. "
                                 "`python3 -B hooks/proprietary-guard.py --scan %s` checks the rest."
                                 % (t, SHELL_WAIT_SECONDS, shlex.quote(t)))
                    continue
                if not scan and took > DEADLINE:
                    raise Blocked("The proprietary check ran out of time on this call (progress is saved). "
                                  "Repeat the same call to continue checking.")
                labels = classify(f)
                results.add(f, st, labels)
            for lab in labels:
                kind, _, detail = lab.partition(":")
                kind = kind.strip()
                cleared = kind == "BODY" and is_cleared(f, rows)
                if kind == "BODY" and not cleared:
                    versions = kit_versions() if versions is None else versions
                    cleared = is_kit_copy(f, versions)
                findings.append((kind, f, detail.strip(), cleared))
    finally:
        results.save()
    return findings, counts


def short(p):
    return os.path.relpath(p, KIT) if inside(p, KIT) else p


def report(findings, limit=15):
    lines = []
    for kind, why in (("MARKING", "proprietary marking: don't read it, and tell the person"),
                      ("UNCHECKED", "couldn't be checked: don't read it; tell the person what is missing"),
                      ("BODY", "mentions \"proprietary\" in the body: ask the person; they clear it by running "
                               "hooks/proprietary-clear.sh themselves, in their own terminal")):
        hits = [(f, d) for k, f, d, c in findings if k == kind and not c]
        if not hits:
            continue
        files = sorted({f for f, _ in hits})
        lines.append("%s (%d file%s, %s):" % (kind, len(files), "" if len(files) == 1 else "s", why))
        for f in files[:limit]:
            details = sorted({d for g, d in hits if g == f and d})
            lines.append("  %s%s" % (short(f), (" [" + "; ".join(details[:3]) + "]") if details else ""))
        if len(files) > limit:
            lines.append("  ... and %d more (python3 -B hooks/proprietary-guard.py --scan <folder> --all)"
                         % (len(files) - limit))
    return lines


# ---------- hook ----------

def segments(cmd):
    """The command as [(operator before it, its words)], or None if it can't be told apart."""
    text = re.sub(SILENT_REDIRECTS, " ", cmd.replace("\\\n", " "))
    lex = shlex.shlex(text, posix=True, punctuation_chars="();<>|&\n")
    lex.whitespace, lex.whitespace_split, lex.commenters = " \t\r", True, ""
    out = [("", [])]
    try:
        for t in lex:
            if t and not t.strip("();|&\n"):
                out.append((t, []))
            else:
                out[-1][1].append(t)
    except ValueError:
        return None
    return out


def program(words):
    """(name, arguments) of one simple command, past its variable assignments."""
    while words and re.match(r"[A-Za-z_]\w*=", words[0]):
        words = words[1:]
    return (words[0], words[1:]) if words else ("", [])


def git_command(args):
    while args and args[0].startswith("-"):
        args = args[2:] if args[0] in ("-C", "-c", "--git-dir", "--work-tree") else args[1:]
    return (args[0], args[1:]) if args else ("", [])


def reads_no_folder(op, words, bases):
    """True if this simple command can't read a folder's files beyond those it names."""
    name, args = program(words)
    if not name or name in NAMES_ONLY:
        return True
    if name == "git":
        sub, rest = git_command(args)
        return sub in GIT_NAMES_ONLY and not (
            sub == "log" and any(re.match(r"-[puSGL]|--patch", a) for a in rest))
    if name not in FILE_READERS or any("$" in a or re.match(r"-[a-zA-Z]*[rRd]|--(rec|der|dir)", a)
                                       for a in args):
        return False
    paths = [os.path.join(b, os.path.expanduser(a)) for a in args if not a.startswith("-") for b in bases]
    if any(os.path.isdir(p) for p in paths):
        return False
    return op == "|" or any(os.path.isfile(p) for p in paths)


def only_stages(cmd, commands):
    """True if the command can't show an image's content: git takes it in, and nothing else reads. The images are
    checked before a pull request (factory.gates), not here."""
    if not commands or re.search(r"\$\(|`|<", cmd):
        return False
    for _, words in commands:
        name, args = program(words)
        if name == "git":
            sub, rest = git_command(args)
            if sub not in GIT_NAMES_ONLY or any(a.startswith(("-F", "--file", "-t", "--template")) for a in rest):
                return False
        elif name and name not in NAMES_ONLY:
            return False
    return True


def quoted_texts(cmd, commands):
    """Positions (segment, argument) of texts that are only printed or sent as a message."""
    if not commands or re.search(r"\$\(|`|<|\$_|!\$", cmd) or ">" in re.sub(SILENT_REDIRECTS, " ", cmd):
        return set()
    out = set()
    for i, (op, words) in enumerate(commands):
        name, args = program(words)
        if ("(" in op or ")" in op or name in ("{", "for", "while", "until", "if", "case")
                or any(w.startswith("#") for w in words)
                or ("|" in op and op.strip() != "||" and name not in ("head", "tail"))):
            return set()
        start = len(words) - len(args)
        if name in ("echo", "printf") and not any(x.startswith("-v") for x in args):
            out.update((i, start + n) for n in range(len(args)))
        elif name in MESSAGE_FLAGS and (name != "git" or git_command(args)[0] == "commit"):
            out.update((i, start + n) for n in range(1, len(args)) if args[n - 1] in MESSAGE_FLAGS[name])
    return out


def run_texts(cmd, commands):
    """Words of the quoted texts that are run: inside $( ) or backticks, after eval, and after the -c or -e of a shell
    or another interpreter, wherever it is in the command (time bash -c, xargs sh -c). Texts inside those too."""
    texts = [a or b for a, b in re.findall(r"\$\(([^()]*)\)|`([^`]*)`", cmd) if "<<" not in a + b]
    for _, words in commands or []:
        name, args = program(words)
        if name == "eval":
            texts += args
        for i, word in enumerate(words):
            if INTERPRETERS.fullmatch(os.path.basename(word)):
                flag = next((n for n in range(i + 1, len(words) - 1) if CODE_FLAG.fullmatch(words[n])), None)
                texts += words[flag + 1:flag + 2] if flag else []
    out = []
    for t in texts:
        out += [w for w in re.split(r"[\s'\"\[\]{}]+", t) if w]
        if t != cmd:
            out += run_texts(t, segments(t))
    return out


def bash_targets(cmd, cwd):
    try:
        toks = shlex.split(cmd, comments=True)
    except ValueError:
        toks = cmd.split()
    commands = segments(cmd)
    quiet = quoted_texts(cmd, commands)
    if quiet:
        toks = []
        for i, (op, words) in enumerate(commands):
            toks += [op] + [w for n, w in enumerate(words) if (i, n) not in quiet]
    toks += run_texts(cmd, commands)
    pieces, base_only = [], set()
    for _, words in commands or []:
        name, args = program(words)
        if name in ("cd", "pushd"):
            base_only.update(a for a in args if not a.startswith("-"))
    for i, t in enumerate(toks):
        parts = [x for x in re.split(r"[;&|<>()=,`]", t) if x and not x.startswith("-")]
        if i and toks[i - 1] in ("cd", "pushd", "-C", "--git-dir", "--work-tree"):
            base_only.update(parts)
        pieces += parts
    listed = "--files0" in cmd
    if listed:
        pieces += [y for x in pieces for y in x.split("\\0") if y]
    bases = [cwd] + [realpath(x, cwd) for x in pieces if os.path.isdir(realpath(x, cwd))
                     and (x.strip("/") or x in base_only)]
    reads = listed or bool(READERS.search(cmd))
    names_only = not listed and commands is not None and not re.search(r"\$\(|`|<", cmd) and all(
        reads_no_folder(op, words, bases) for op, words in commands)
    named = {os.path.realpath(os.path.join(b, os.path.expanduser(y))) for b in bases for y in base_only}
    out = {os.path.realpath(b) for b in bases} if listed else set()
    for x in map(os.path.expandvars, pieces):
        if "$" in x:
            continue
        for b in ([b for b in bases] if not os.path.isabs(os.path.expanduser(x)) else [cwd]):
            p = os.path.join(b, os.path.expanduser(x))
            if any(c in x for c in "*?["):
                found = {os.path.realpath(g) for g in glob.glob(p)}
                out.update(g for g in found if x not in ("/*", "/**") or os.path.isfile(g))
            elif os.path.exists(p):
                out.add(os.path.realpath(p))
    if only_stages(cmd, commands):
        out = {q for q in out if os.path.splitext(q)[1].lower() not in IMAGES}
    return sorted(q for q in out if os.path.isfile(q)
                  or (reads and not (names_only and q in named)))


def tampering(cmd):
    return any(s in cmd for s in ("proprietary-clear", "clearances.tsv", "PROPRIETARY_GUARD_HOME",
                                  ".config/proprietary-guard", STATE))


def writes_near_rules(cmd):
    harmless = re.sub(SILENT_REDIRECTS, " ", cmd)
    return bool(re.search(r"hooks/proprietary|proprietary-(guard\.py|check\.sh|scope\.conf)|\.claude/settings", cmd)) and bool(WRITE_WORDS.search(harmless))


def is_scan(cmd):
    return re.fullmatch(r"\s*(cd\s+\S+\s*&&\s*)?python3\s+(-B\s+)?\S*hooks/proprietary-guard\.py\s+--scan\s+[^;&|<>`$()]+",
                        cmd) is not None


def protected_write(p):
    return (inside(p, STATE) or inside(p, HOOKS)
            or p in (os.path.join(KIT, ".claude", "settings.json"),
                     os.path.join(KIT, ".claude", "settings.local.json")))


def deny(msg):
    sys.stderr.write("Blocked by the proprietary guard (docs/proprietary-check.md).\n" + msg + "\n")
    sys.exit(2)


def never_rules():
    """The Bash rules of this session that refuse or ask: the kit's, the settings files' and the factory's."""
    texts = [os.environ.get("FACTORY_DENIED_TOOLS", "")]
    for folder in (os.path.join(KIT, ".claude"), os.path.expanduser("~/.claude")):
        for name in ("settings.json", "settings.local.json"):
            try:
                with open(os.path.join(folder, name)) as fh:
                    permissions = json.load(fh).get("permissions") or {}
            except FileNotFoundError:
                continue
            texts += [str(rule) for kind in ("deny", "ask") for rule in permissions.get(kind) or []]
    rules = [rule for text in texts for rule in re.findall(r"Bash\((.*?)\)(?=,|$)", text)]
    sys.path.insert(0, KIT)
    try:
        from factory.merge_rules import NEVER
        rules += NEVER
    except ImportError:
        pass
    return rules


def could_match(rule, cmd):
    """True if every part of the rule is somewhere in the command, so it is never wrong about a match."""
    text = re.sub(r"\\\n", " ", cmd)
    text = re.sub(r"[\\'\"]", "", text)
    for part in rule.replace(":*", " *").split("*"):
        words = [re.escape(w) for w in part.split()]
        if not words:
            continue
        start = r"(?<!\w)" if part[0] == " " or rule.startswith(part) else ""
        if not re.search(start + r"\s+".join(words), text):
            return False
    return True


def sandbox_program():
    """The program that can keep files from a command on this computer, or "" when none works."""
    if sys.platform == "darwin":
        return SANDBOX if os.path.exists(SANDBOX) else ""
    found = which("bwrap")
    try:
        works = found and subprocess.run([found, *BWRAP, "true"], capture_output=True, timeout=10).returncode == 0
    except (OSError, subprocess.SubprocessError):
        works = False
    return found if works else ""


def ruled_out(cmd):
    """True if a permission rule that refuses or asks could match this command, and miss it once it is changed."""
    return any(could_match(rule, cmd) for rule in never_rules())


def may_wrap():
    """False in a run that may use only some Bash commands: a wrapped one would be none of them."""
    allowed = os.environ.get("FACTORY_ALLOWED_TOOLS")
    return allowed is None or "Bash" in allowed.split(",")


def repo_of(f):
    """The top folder of the repo a file is in, or None."""
    folder = os.path.dirname(f)
    while not os.path.lexists(os.path.join(folder, ".git")):
        if folder == os.path.dirname(folder):
            return None
        folder = os.path.dirname(folder)
    return folder


def git_shows_nothing(folder, sub, args):
    """True if git ran, and what it shows has the word nowhere, in all of the text of every file in it."""
    whole = [a for a in args if not re.fullmatch(r"-U\d+|--unified=\d+", a)]
    try:
        done = subprocess.run(["git", "--no-pager", "-C", folder, sub, "-U1000000", *whole],
                              capture_output=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return False
    shown = done.stdout.lower()
    return done.returncode == 0 and not any(word in shown for word in (WORD, WORD16, b"\0"))


def git_without(cmd, cwd, held):
    """(the command, with the held files left out of each git diff and git show; True if nothing in it could read
    them even without a sandbox), or None if git's history could show them, or that can't be told."""
    commands = segments(cmd)
    ends = [m.start() for m in SHELL_PARTS.finditer(cmd) if m.group("op")] + [len(cmd)]
    if commands is None or len(ends) != len(commands) or re.search(r"[$`]|[<>]\(|<<", cmd):
        return None
    left_out = [LEAVE_OUT + os.path.relpath(f, top) for f in held if (top := repo_of(f))]
    names, shows, alone, here, out, start = set(), False, True, cwd, [], 0
    for (op, words), end in zip(commands, ends):
        text, start = cmd[start:end], end
        out.append(text)
        if op.strip() not in ("", "&&", ";", "|") or any(w.startswith("#") for w in words):
            return None
        if not words:
            continue
        name, args = words[0], words[1:]
        if name in ("cd", "pushd"):
            if len(args) != 1 or op == "|" or not os.path.isdir(realpath(args[0], here)):
                return None
            here = realpath(args[0], here)
        elif name == "git":
            folder = here
            while args and args[0] in ("-C", "--no-pager"):
                folder = realpath(args[1], folder) if args[0] == "-C" and args[1:] else folder
                args = args[2:] if args[0] == "-C" else args[1:]
            if not args:
                return None
            sub, args = args[0], args[1:]
            names.add(sub)
            if sub in ("diff", "show"):
                shows = True
                if args[-2:-1] in ([">"], [">>"]):
                    args = args[:-2]
                if any(re.search(r"[<>]|\{.*,.*\}", a) or a.startswith(("~", "--no-i", "--ou")) for a in args):
                    return None
                more = [x for x in left_out if x not in args]
                if not git_shows_nothing(folder, sub, args + more):
                    return None
                kept = text.rstrip()
                out[-1] = " ".join([kept, *map(shlex.quote, more)]) + text[len(kept):]
            elif sub not in GIT_NAMES_ONLY | GIT_READS_ONLY or (sub == "log" and not all(
                    GIT_LOG_NAMES.fullmatch(a) for a in args if a.startswith("-") and a != "--")):
                return None
        elif name not in BESIDE_GIT or any(a.startswith(RUNS_ANOTHER) for a in args):
            return None
        else:
            alone = alone and reads_no_folder(op, words, [here])
    if shows and names - GIT_READS_ONLY - {"diff", "show"}:
        return None
    return "".join(out), alone and shows and "--files0" not in cmd


def git_history(f):
    """The folders with the history of the repo a file is in, which could show the file."""
    folder = repo_of(f)
    if folder is None:
        return []
    home = os.path.join(folder, ".git")
    if os.path.isfile(home):
        with open(home) as fh:
            home = realpath(fh.read().partition("gitdir:")[2].strip(), folder)
    try:
        with open(os.path.join(home, "commondir")) as fh:
            home = realpath(fh.read().strip(), home)
    except OSError:
        pass
    parts = [os.path.realpath(os.path.join(home, name)) for name in ("objects", "lfs")]
    return [p for p in parts if os.path.isdir(p)]


def sandbox_profile(held, history, unread, readable, rules_named):
    """What macOS refuses the command. The last rule that matches a file decides.

    macOS starts no setuid program in a sandbox. ps is one, and it opens none of the files, so it runs outside.
    """
    def each(kind, paths):
        return " ".join('(%s "%s")' % (kind, p.replace("\\", "\\\\").replace('"', '\\"')) for p in sorted(paths))

    lines = ["(version 1)", "(allow default)", '(allow process-exec (with no-sandbox) (literal "/bin/ps"))']
    if unread:
        lines.append("(deny file-read-data %s)" % each("subpath", unread))
        lines.append('(allow file-read-data (regex #"^/private/tmp/(zsh|sh-thd[-.])[A-Za-z0-9]+$"))')
    if readable:
        lines.append("(allow file-read-data %s)" % each("subpath", readable))
    own = [os.path.join(folder, name) for folder in (os.path.join(KIT, ".claude"), os.path.expanduser("~/.claude"))
           for name in ("settings.json", "settings.local.json")] + [CLEARANCES]
    own = [os.path.realpath(p) for p in own]
    lines.append("(deny file-write* %s %s)" % (each("subpath", [HOOKS]), each("literal", own)))
    if rules_named:
        lines.append(r'(deny file-write* (regex #"/hooks/proprietary-[^/]*$") (regex #"/\.claude/settings[^/]*$"))')
    if held:
        lines.append("(deny file-read-data file-write* %s)" % each("literal", held))
        if history:
            lines.append("(deny file-read-data %s)" % each("subpath", history))
    above = set()
    for p in [*held, *own, HOOKS]:
        while p != os.path.dirname(p):
            p = os.path.dirname(p)
            above.add(p)
    lines.append("(deny file-write-unlink %s)" % each("literal", above))
    return "\n".join(lines)


def linux_sandbox(program, held, history):
    """An unreadable file is mounted over each held one, and an unreadable folder over each one in history.

    A process outside, seen through /proc, would still show the files, so the command gets a /proc of its own.
    """
    os.makedirs(STATE, exist_ok=True)
    blank = os.path.join(STATE, "withheld")
    if not os.path.exists(blank):
        os.close(os.open(blank, os.O_CREAT | os.O_RDONLY, 0))
    out = [program, *BWRAP]
    for p in sorted(history):
        out += ["--perms", "0000", "--tmpfs", p]
    for p in [HOOKS, os.path.join(KIT, ".claude", "settings.json"), os.path.expanduser("~/.claude/settings.json"),
              CLEARANCES]:
        if os.path.exists(p):
            out += ["--ro-bind", os.path.realpath(p), os.path.realpath(p)]
    for p in held:
        out += ["--ro-bind", blank, p]
    return [*out, "--"]


def wrapped(cmd, sandbox):
    shell = os.environ.get("SHELL", "")
    shell = shell if os.path.basename(shell) in ("zsh", "bash") and os.path.exists(shell) else "/bin/bash"
    return shlex.join([*sandbox, shell, "-c", cmd])


def bash_call(cmd, cwd):
    """(the command to run, what to tell the agent about it). Raises Blocked if it may not run at all."""
    if tampering(cmd):
        raise Blocked("This command touches the guard's clearances, state or files. "
                      "Only the person does that, in their own terminal.")
    if is_scan(cmd):
        return cmd, ""
    rules_named = writes_near_rules(cmd)
    unread = {}
    targets = bash_targets(cmd, cwd)
    findings, _ = evaluate(targets, unread=unread)
    lines = report(findings)
    held = sorted({f for _, f, _, cleared in findings if not cleared})
    if not (held or unread or rules_named):
        return cmd, ""
    ruled = ruled_out(cmd)
    spared = git_without(cmd, cwd, held) if held and not (unread or rules_named or ruled) else None
    if spared and spared[1] and not set(held) & set(targets) and len(spared[0]) <= MAX_COMMAND:
        return spared[0], "\n".join(["The guard left these files out of what git shows, so the result is "
                                     "incomplete (docs/proprietary-check.md). Go on without them, and don't look "
                                     "for another way to read them.", *lines])
    history = set() if spared else {h for f in held for h in git_history(f)}
    program = sandbox_program() if may_wrap() and not ruled else ""
    if not program or (program != SANDBOX and (unread or rules_named)):
        if rules_named:
            lines.append("This command names the guard's files or the agent settings beside something that writes. "
                         "Only the person changes those.")
        raise Blocked("\n".join([*lines, *unread.values()]))
    if program == SANDBOX:
        readable = [t for t in targets if t not in unread and any(inside(t, u) for u in unread)]
        sandbox = [program, "-p", sandbox_profile(held, history, unread, readable, rules_named)]
    else:
        sandbox = linux_sandbox(program, held, history)
    new = wrapped(spared[0] if spared else cmd, sandbox)
    if len(new) > MAX_COMMAND:
        raise Blocked("\n".join(lines) or "Too many files to withhold from one command. Name fewer.")
    said = ["The guard ran this command and withheld some files (docs/proprietary-check.md). Opening one fails with "
            "\"%s\". A cd in this command doesn't carry over to the next one."
            % ("Operation not permitted" if program == SANDBOX else "Permission denied")]
    if program != SANDBOX:
        said += ["Programs it left running in the background have ended with it."]
    if held:
        said += ["So the result is incomplete. Go on without them, and don't look for another way to read them. Ask "
                 "the person if the ticket needs one."]
        if history:
            said += ["The git history of a repo with a withheld file is withheld too. `git status`, `git log`, "
                     "`git diff` and `git show` work in a command without scripts, variables or $( )."]
        said += lines
    if unread:
        said += ["Too many files to check, so only those that the command names can be read there: %s"
                 % ", ".join(map(short, unread))]
        said += unread.values()
    if rules_named:
        said += ["The guard's files and the agent settings can be read but not changed."]
    return new, "\n".join(said)


def inner_command(cmd):
    """The command inside one that this guard has already wrapped, else None."""
    if not cmd.startswith((SANDBOX, which("bwrap") or SANDBOX)):
        return None
    try:
        words = shlex.split(cmd)
    except ValueError:
        return None
    return words[-1] if len(words) >= 6 and words[-2] == "-c" else None


def bash_hook(ti, cwd):
    """Claude Code can send a changed command back for a second look, and then drops what the hook changes in it.
    So a wrapped command passes only if it is exactly what the guard makes of it now."""
    cmd = ti.get("command", "")
    inner = inner_command(cmd)
    new, said = bash_call(cmd if inner is None else inner, cwd)
    if inner is not None and new != cmd:
        raise Blocked("The files changed since this command was wrapped. Send the plain command again.")
    if said:
        print(json.dumps({"hookSpecificOutput": {
            "hookEventName": "PreToolUse", "updatedInput": {**ti, "command": new}, "additionalContext": said}}))


def hook():
    data = json.load(sys.stdin)
    tool = data.get("tool_name", "")
    ti = data.get("tool_input") or {}
    cwd = data.get("cwd") or os.getcwd()
    if tool in ("Write", "Edit", "MultiEdit", "NotebookEdit"):
        p = realpath(ti.get("file_path") or ti.get("notebook_path") or "", cwd)
        if protected_write(p):
            deny("%s belongs to the guard (hooks/, .claude/settings*.json or its state). "
                 "The person changes these files themselves." % short(p))
        return
    if tool == "Read":
        targets = [realpath(ti.get("file_path", ""), cwd)]
    elif tool == "Grep":
        targets = [realpath(ti.get("path") or cwd, cwd)]
        grep_glob = ti.get("glob") or ""
    elif tool == "Bash":
        try:
            return bash_hook(ti, cwd)
        except Blocked as e:
            deny(str(e))
    elif tool == "Monitor":
        cmd = ti.get("command", "")
        if tampering(cmd) or writes_near_rules(cmd):
            deny("This command touches the guard's files or the agent settings. Only the person changes those.")
        targets = bash_targets(cmd, cwd)
    else:
        return
    try:
        findings, _ = evaluate(targets, grep_glob=grep_glob if tool == "Grep" else None)
    except Blocked as e:
        deny(str(e))
    lines = report(findings)
    if lines:
        deny("\n".join(lines))


def scan(args):
    show_all = "--all" in args
    paths = [realpath(a, os.getcwd()) for a in args if a != "--all"]
    findings, counts = evaluate(paths, scan=True)
    lines = report(findings, limit=10 ** 9 if show_all else 50)
    cleared = sorted({f for k, f, d, c in findings if c})
    print("checked %d file(s), %d exempt, %d with body mentions already cleared"
          % (counts["checked"], counts["exempt"], len(cleared)))
    print("\n".join(lines) if lines else "CLEAR")


def main():
    if len(sys.argv) > 1 and sys.argv[1] == "--scan":
        try:
            scan(sys.argv[2:])
        except Blocked as e:
            print("UNCHECKED: " + str(e))
        return
    try:
        hook()
    except SystemExit:
        raise
    except Exception as e:   # fail closed: an error in the guard blocks the call
        deny("The guard itself failed (%s: %s); fix it before reading files." % (type(e).__name__, e))


if __name__ == "__main__":
    main()
