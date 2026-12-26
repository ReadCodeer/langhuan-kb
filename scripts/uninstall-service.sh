#!/usr/bin/env bash
# Remove the optional Langhuan KB macOS LaunchAgents. Data is not deleted.
set -euo pipefail

if [ "$(uname -s)" != "Darwin" ]; then
  echo "langhuan-kb service uninstall is macOS-only; unsupported OS: $(uname -s)" >&2
  exit 2
fi

DRY_RUN=0
while [ $# -gt 0 ]; do
  case "$1" in
    --dry-run) DRY_RUN=1 ;;
    -h|--help)
      echo "Usage: scripts/uninstall-service.sh [--dry-run]"
      echo "Removes ai.langhuan.kb / ai.langhuan.kb.zvec service registration only."
      exit 0
      ;;
    *) echo "unknown option: $1" >&2; exit 2 ;;
  esac
  shift
done

run() {
  if [ "$DRY_RUN" = "1" ]; then
    printf '[dry-run]'
    printf ' %q' "$@"
    printf '\n'
  else
    "$@"
  fi
}

uid="$(id -u)"
la="$HOME/Library/LaunchAgents"
for label in ai.langhuan.kb ai.langhuan.kb.zvec; do
  run launchctl bootout "gui/$uid/$label" 2>/dev/null || true
  if [ "$DRY_RUN" = "1" ]; then
    echo "[dry-run] rm -f $la/$label.plist"
  else
    rm -f "$la/$label.plist"
  fi
done
