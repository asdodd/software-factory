#!/usr/bin/env bash
# Clear body mentions of "proprietary" so the proprietary guard lets the agent read them.
# Run it yourself, in your own terminal: agents can't run it, and a marking can't be cleared.
#   hooks/proprietary-clear.sh FILE ["note"]          one file, by its SHA-256 (a changed file needs clearing again)
#   hooks/proprietary-clear.sh --path 'GLOB' "note"   every file whose full path matches GLOB ("*" matches "/")
# See docs/proprietary-check.md.
set -euo pipefail
if [ -n "${CLAUDECODE:-}${CODEX_SANDBOX:-}${CODEX_SANDBOX_NETWORK_DISABLED:-}" ]; then
  echo "Run this yourself, in your own terminal, not through an agent." >&2; exit 1
fi
here=$(cd "$(dirname "$0")" && pwd -P)
state=${PROPRIETARY_GUARD_HOME:-$HOME/.config/proprietary-guard}
mkdir -p "$state"; who=$(id -un); day=$(date +%F)
if [ "${1:-}" = --path ]; then
  glob=${2:?usage: --path 'GLOB' \"note\"}; note=${3:?give a note saying what the clearance covers}
  case $glob in /*) ;; *) glob="$(pwd -P)/$glob" ;; esac
  printf 'path\t%s\t%s\t%s\t%s\n' "$glob" "$who" "$day" "$note" >> "$state/clearances.tsv"
  echo "Cleared body mentions in files matching $glob (markings still block)."
  exit 0
fi
f=${1:?usage: hooks/proprietary-clear.sh FILE [\"note\"] | --path 'GLOB' \"note\"}; note=${2:-}
[ -f "$f" ] || { echo "No such file: $f" >&2; exit 1; }
abs="$(cd "$(dirname "$f")" && pwd -P)/$(basename "$f")"
res=$(python3 -B "$here/proprietary-guard.py" --scan "$abs")
echo "$res"
if printf '%s\n' "$res" | grep -qE '^(MARKING|UNCHECKED)'; then
  echo "Not cleared: a marking, or a file that couldn't be checked, can't be cleared." >&2; exit 1
fi
sha=$( (sha256sum "$abs" 2>/dev/null || shasum -a 256 "$abs") | cut -d' ' -f1)
printf 'sha256\t%s\t%s\t%s\t%s\t%s\n' "$sha" "$who" "$day" "$note" "$abs" >> "$state/clearances.tsv"
echo "Cleared $abs."
