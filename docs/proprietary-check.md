# Proprietary check

We don't read proprietary information.
Before any file from outside this kit is opened, rendered, summarized or copied, run the check below on it.
The check prints only labels (`MARKING`, `BODY`, `UNCHECKED`, `CLEAR`) and the names of the parts, pages or paths that matched, never the text, so running it doesn't read the file.
It is the same check as proposal-factory's `docs/proprietary-check.md`; keep the two in step.

## What it applies to

**Checked**: every file that comes from outside this kit:
- the cloned repos under `repos/` (and the branches checked out in `worktrees/`);
- a ticket's text and attachments in `tickets/<KEY>/` (`TICKET.md` and anything saved beside it);
- emails and files handed over for `intake`, and anything else the person gives you.

**Not checked** (the word "proprietary" appearing in these means nothing):
- this kit's own files: everything tracked in this repo, including `AGENTS.md`, `docs/`, `.claude/skills/`, `repo_profiles/` and `licenses/`;
- files the kit writes: `state/`, and the agent's own files in `tickets/<KEY>/` (`STATE.md`, `QUESTIONS.md`, plans, designs, review notes);
- build output in `builds/`, which is made from repo files that already passed.

## One file

Set `f` to the file, then run the block as it is.
It needs `unzip`, `awk`, `sed`, Poppler (`pdftotext`, `pdfinfo`), LibreOffice (`soffice`) for legacy formats, `ocrmypdf` for scanned PDFs, `tesseract` for images and `markitdown` for `.msg`; a missing tool shows as `UNCHECKED`.
It works in bash 3.2 (macOS) and later.
Legacy binary formats are converted to OOXML in scratch space first; because a conversion can drop text, the raw file is also searched, and a hit there that the conversion lost shows as `BODY`.

```bash
f='path/to/incoming/file'
t=$(mktemp -d); : > "$t/out"
hit() { grep -qi proprietary "$1" || tr -d '\n' < "$1" | sed 's/<[^>]*>//g' | grep -qi proprietary; }
pages() { awk 'BEGIN{RS="\f"} {k=0; n=split($0,L,"\n"); for(i=1;i<=n;i++) if(L[i]~/[^[:space:]]/) G[++k]=tolower(L[i]);
  m=0; b=0; for(i=1;i<=k;i++) if(G[i]~/proprietary/){ if(k>8 && (i<=3||i>k-3)) m=1; else b=1 }
  if(m) print "MARKING: page " NR " (top or bottom lines)"; else if(b) print "BODY: page " NR; delete G}' "$1"; }
zipdoc() {
  unzip -Z1 "$1" > "$t/list" 2>/dev/null || { echo "UNCHECKED: $2 is not a readable zip (encrypted or damaged)"; return; }
  grep -E '\.xml$' "$t/list" | grep -v '^\[' | while read -r p; do
    unzip -p "$1" "$p" > "$t/part" 2>/dev/null
    case "$p" in
      ppt/slideMasters/*|ppt/slideLayouts/*|ppt/notesMasters/*|ppt/handoutMasters/*|word/header*|word/footer*|docProps/*|customXml/*|styles.xml|meta.xml)
        hit "$t/part" && echo "MARKING: ${2:+$2 }$p" ;;
      xl/worksheets/*)
        if grep -Eio '<(odd|even|first)(Header|Footer)>[^<]*' "$t/part" | grep -qi proprietary; then echo "MARKING: ${2:+$2 }$p (print header/footer)"
        elif hit "$t/part"; then echo "BODY: ${2:+$2 }$p"; fi ;;
      *) hit "$t/part" && echo "BODY: ${2:+$2 }$p" ;;
    esac
  done
  grep -E '/embeddings/' "$t/list" | while read -r p; do
    case "$p" in
      *.docx|*.xlsx|*.pptx|*.docm|*.xlsm|*.pptm) mkdir -p "$t/e"; unzip -p "$1" "$p" > "$t/e/x"; zipdoc "$t/e/x" "$2>$p" ;;
      *) echo "UNCHECKED: $2 embedded object $p" ;;
    esac
  done
}
lc=$(printf %s "$f" | tr 'A-Z' 'a-z')
{ case "$lc" in
  *.docx|*.docm|*.dotx|*.pptx|*.pptm|*.potx|*.ppsx|*.xlsx|*.xlsm|*.xltx|*.vsdx|*.odt|*.odp|*.ods) zipdoc "$f" "" ;;
  *.doc|*.dot|*.rtf|*.ppt|*.pps|*.pot|*.xls|*.xlt)
    case "$lc" in *.pp?|*.pot) to=pptx ;; *.xl?) to=xlsx ;; *) to=docx ;; esac
    soffice --headless --convert-to "$to" --outdir "$t/c" "$f" >/dev/null 2>&1
    c=$(ls "$t/c"/*."$to" 2>/dev/null | head -1)
    if [ -n "$c" ]; then zipdoc "$c" ""; else echo "UNCHECKED: soffice could not convert it"; fi
    { strings "$f"; strings -el "$f"; } 2>/dev/null | grep -qi proprietary && echo "BODY: found in the raw file; location unknown" ;;
  *.pdf)
    { pdfinfo "$f"; pdfinfo -meta "$f"; } > "$t/meta" 2>&1; hit "$t/meta" && echo "MARKING: PDF metadata"
    pdftotext -layout "$f" "$t/p.txt" 2>/dev/null || echo "UNCHECKED: pdftotext failed (encrypted?)"
    if [ -s "$t/p.txt" ] && grep -q '[[:alnum:]]' "$t/p.txt"; then pages "$t/p.txt"
    elif ocrmypdf --sidecar "$t/ocr.txt" "$f" "$t/ocr.pdf" >/dev/null 2>&1; then pages "$t/ocr.txt"
    else echo "UNCHECKED: no text layer and OCR unavailable"; fi ;;
  *.eml)
    sed '/^[[:space:]]*$/q' "$f" | grep -Ei '^(subject|sensitivity|msip_labels|x-[a-z-]*classification)' | grep -qi proprietary && echo "MARKING: email header"
    grep -qi proprietary "$f" && echo "BODY: email (body or attachment); save attachments and check each" ;;
  *.msg)
    if markitdown "$f" > "$t/m.md" 2>/dev/null; then
      grep -Ei '^[*# ]*subject' "$t/m.md" | grep -qi proprietary && echo "MARKING: email subject"
      grep -qi proprietary "$t/m.md" && echo "BODY: email; save attachments and check each"
    else echo "UNCHECKED: markitdown unavailable"; fi ;;
  *.png|*.jpg|*.jpeg|*.tif|*.tiff|*.gif|*.bmp)
    if tesseract "$f" "$t/ocr" >/dev/null 2>&1; then hit "$t/ocr.txt" && echo "BODY: text in image"
    else echo "UNCHECKED: tesseract unavailable"; fi ;;
  *.txt|*.md|*.csv|*.tsv|*.html|*.htm|*.xml|*.json|*.yaml|*.yml) hit "$f" && echo "BODY: text file" ;;
  *) echo "UNCHECKED: no check for this file type" ;;
esac; } >> "$t/out"
if [ -s "$t/out" ]; then sort -u "$t/out"; else echo "CLEAR"; fi
rm -rf "$t"
```

For a folder, run it once per file (`find <folder> -type f`); for a `.zip`, unzip it to scratch space outside every repo first.

## A whole repo

Run this when a repo is cloned (`workspace add`, or `sync` cloning a missing one), before reading anything in it.
Text files are searched in one pass and every hit is `BODY`; document files (Office, PDF, email) each go through the one-file block.

```bash
r=repos/<name>; out=state/proprietary-<name>.txt; mkdir -p state
{ git -C "$r" grep -Iil proprietary | sed 's/^/BODY: /'
  git -C "$r" ls-files | grep -Ei '\.(docx|docm|dotx|pptx|pptm|potx|ppsx|xlsx|xlsm|xltx|vsdx|odt|odp|ods|doc|dot|rtf|ppt|pps|pot|xls|xlt|pdf|eml|msg)$' |
  while read -r p; do echo "== $p"; done; } > "$out"
git -C "$r" rev-parse HEAD >> "$out"
grep -c '^BODY' "$out"; grep -c '^== ' "$out"
```

Then run the one-file block on each document listed with `== ` (`f="$r/<path>"`) and put its result under that line.
Show the person a summary: how many text files mention the word, grouped by top-level folder (`grep '^BODY' "$out" | cut -d/ -f1 | sort | uniq -c`), and each document with its result.

After a `sync`, a `git pull`, or checking out a branch in a worktree, check only what changed since the commit the profile records:
`git -C "$r" diff --name-only --diff-filter=AMR <checked-commit> HEAD`, then `grep -Iil proprietary` on the text files among them and the one-file block on the documents.

Images in a repo (icons, screenshots) aren't checked in the whole-repo pass: run the one-file block on an image before you open it.

## What the result means

| Result | Meaning | Do |
|---|---|---|
| `MARKING` | "Proprietary" is in a slide master or layout, a header or footer (watermarks live there), document properties or a sensitivity label, the top or bottom three lines of a PDF page longer than eight lines, or an email's subject or label. | **Don't read it.** No opening, extracting, rendering, copying into a repo, summarizing or quoting. Tell the person the file name and where the marking is. Record it as declined (below). Don't copy it anywhere. |
| `BODY` only | The word is in the content (often harmless, e.g. an RFP telling offerors how to mark proprietary data). | Don't read it yet. Tell the person which parts or pages matched and ask whether it is a proprietary marking. A marking: decline as above. Ordinary text: go ahead, and record the clearance (below). |
| `UNCHECKED` | Part of the file couldn't be checked (encrypted, damaged, unknown type, tool missing, embedded object). | Don't read it. Tell the person what couldn't be checked; install the tool or get a readable copy, then check again. |
| `CLEAR` | No match. | Go ahead. |

The person can't waive a `MARKING` in chat.
If they believe the file is cleared for use, they supply a copy that no longer carries the marking, and that copy is checked like any other.

## Recording decisions

Decisions about a repo are shared with the team in its profile, `repo_profiles/<name>/PROFILE.md`, section "Proprietary check":
- the commit last checked;
- **declined** paths (`MARKING`): never open, render or edit them; treat them as protected paths too;
- **cleared** body mentions: who cleared them, when, and what they cover (one path, a folder, or "copyright headers in source files").

A clearance covers only what it names.
A new `BODY` hit outside it, found after a sync, goes back to the person.

For a ticket's text or attachments, record declined and cleared files in `tickets/<KEY>/STATE.md`.

The check reads text, not pictures: a marking drawn as an image can slip through.
If you later see a proprietary marking on a rendered page or slide, stop, close it, and treat the file as `MARKING`.
