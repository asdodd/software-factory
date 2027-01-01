#!/usr/bin/env bash
# Proprietary check for one file: prints MARKING, BODY, UNCHECKED or CLEAR lines naming
# where "proprietary" matched, never the text. Usage: hooks/proprietary-check.sh FILE
# Used by hooks/proprietary-guard.py; see docs/proprietary-check.md.
f="$1"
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
    else echo "UNCHECKED: tesseract unavailable (install it to check this image)"; fi ;;
  *.txt|*.md|*.csv|*.tsv|*.html|*.htm|*.xml|*.json|*.yaml|*.yml) hit "$f" && echo "BODY: text file" ;;
  *) echo "UNCHECKED: no check for this file type" ;;
esac; } >> "$t/out"
if [ -s "$t/out" ]; then sort -u "$t/out"; else echo "CLEAR"; fi
rm -rf "$t"
