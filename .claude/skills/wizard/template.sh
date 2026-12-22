#!/usr/bin/env bash
set -euo pipefail

TITLE="Example wizard"
TOTAL_STAGES=1
ENV_FILE="${ENV_FILE:-.env}"

STAGE=0
SUMMARY=()

say() { printf '%s\n' "$*"; }
step() { printf '  - %s\n' "$*"; }
fail() { printf 'error: %s\n' "$*" >&2; exit 1; }

stage() {
  STAGE=$((STAGE + 1))
  if [ -t 1 ]; then clear; fi
  printf '%s\nStage %d of %d: %s\n\n' "$TITLE" "$STAGE" "$TOTAL_STAGES" "$1"
}

pause() { read -r -p "${1:-Press Enter when done. }" _; }

confirm() {
  local answer
  read -r -p "$1 [y/N] " answer
  case "$answer" in [yY]|[yY][eE][sS]) return 0 ;; *) return 1 ;; esac
}

open_url() {
  say "Open: $1"
  if grep -qi microsoft /proc/version 2>/dev/null && command -v wslview >/dev/null; then
    wslview "$1" >/dev/null 2>&1 || true
  elif command -v open >/dev/null && [ "$(uname)" = Darwin ]; then
    open "$1" || true
  elif command -v xdg-open >/dev/null; then
    xdg-open "$1" >/dev/null 2>&1 || true
  fi
}

ask() {
  local value=""
  while [ -z "$value" ]; do read -r -p "$2: " value; done
  printf -v "$1" '%s' "$value"
}

ask_secret() {
  local value=""
  while [ -z "$value" ]; do
    read -r -s -p "$2 (hidden): " value
    printf '\n'
  done
  printf -v "$1" '%s' "$value"
}

write_env() {
  local name="$1" value="$2" temp quote="'\\''"
  [[ "$name" =~ ^[A-Za-z_][A-Za-z0-9_]*$ ]] || fail "not a variable name: $name"
  case "$value" in *$'\n'*) fail "$name holds a line break" ;; esac
  temp="$(mktemp "$ENV_FILE.XXXXXX")"
  if [ -f "$ENV_FILE" ]; then grep -v "^$name=" "$ENV_FILE" >"$temp" || true; fi
  value=${value//\'/$quote}
  printf "%s='%s'\n" "$name" "$value" >>"$temp"
  chmod 600 "$temp"
  mv "$temp" "$ENV_FILE"
  SUMMARY+=("$name written to $ENV_FILE")
}

set_secret() {
  command -v gh >/dev/null || fail "gh is not installed"
  printf '%s' "$2" | gh secret set "$1"
  SUMMARY+=("$1 set as a GitHub secret")
}

set_var() {
  command -v gh >/dev/null || fail "gh is not installed"
  gh variable set "$1" --body "$2"
  SUMMARY+=("$1 set as a GitHub variable")
}

finish() {
  [ "$STAGE" -eq "$TOTAL_STAGES" ] || fail "ran $STAGE stages but TOTAL_STAGES is $TOTAL_STAGES"
  printf '\nDone.\n'
  if [ "${#SUMMARY[@]}" -gt 0 ]; then printf '  %s\n' "${SUMMARY[@]}"; fi
}

: STAGES

stage "Example: create an API key"
open_url "https://example.com/keys"
step "Click 'New key' and copy the value it shows."
ask_secret API_KEY "Paste the key"
write_env API_KEY "$API_KEY"

finish
