#!/usr/bin/env bash
# Install/start Langhuan KB scheduling for the local user (macOS only).
# This project targets macOS/iCloud; Linux systemd is intentionally unsupported.
set -euo pipefail

if [ "$(uname -s)" != "Darwin" ]; then
  echo "langhuan-kb service installation is macOS-only; unsupported OS: $(uname -s)" >&2
  exit 2
fi

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
KB_ROOT="${KB_ROOT:-$HOME/knowledge}"
KB_SOURCE="${KB_SOURCE:-$HOME/knowledge-source}"
KB_ZG_BINARY="${KB_ZG_BINARY:-/opt/homebrew/bin/zg}"
if [ -z "${KB_PYTHON:-}" ]; then
  if [ -x "$REPO/.venv/bin/python" ]; then
    KB_PYTHON="$REPO/.venv/bin/python"
  else
    KB_PYTHON="$(command -v python3 || true)"
  fi
fi

ZINSTALL="auto"
DRY_RUN=0
INIT="0"
while [ $# -gt 0 ]; do
  case "$1" in
    --with-zvec) ZINSTALL="yes" ;;
    --no-zvec) ZINSTALL="no" ;;
    --dry-run) DRY_RUN=1 ;;
    --init) INIT="1" ;;
    -h|--help)
      cat <<'EOF'
Usage: scripts/install-service.sh [options]

Options:
  --with-zvec   require and install the optional zvec supervisor
  --no-zvec     install only the nightly sync/maintenance service
  --init        initialize an empty KB_ROOT with sync.py --init first
  --dry-run     print planned actions without changing the system

Environment: KB_ROOT, KB_SOURCE, KB_PYTHON, KB_ZG_BINARY.
macOS LaunchAgent only. Run from a normal Terminal, not from inside the
Hermes gateway.
EOF
      exit 0
      ;;
    *) echo "unknown option: $1" >&2; exit 2 ;;
  esac
  shift
done

if [ ! -x "$KB_PYTHON" ]; then
  echo "KB_PYTHON must point to an executable Python: $KB_PYTHON" >&2
  exit 2
fi
if [ ! -d "$KB_SOURCE" ]; then
  echo "KB_SOURCE does not exist: $KB_SOURCE" >&2
  exit 2
fi
if [ ! -d "$KB_ROOT" ] && [ "$INIT" != "1" ]; then
  echo "KB_ROOT does not exist: $KB_ROOT (run sync.py --init or pass --init)" >&2
  exit 2
fi

run() {
  if [ "$DRY_RUN" = "1" ]; then
    printf '[dry-run]'
    printf ' %q' "$@"
    printf '\n'
  else
    "$@"
  fi
}

render_plist() {
  local src="$1" dst="$2"
  if [ "$DRY_RUN" = "1" ]; then
    echo "[dry-run] render $dst from $src"
    return
  fi
  "$KB_PYTHON" - "$src" "$dst" "$REPO" "$KB_ROOT" "$KB_SOURCE" "$KB_PYTHON" "$KB_ZG_BINARY" <<'PY'
import sys
from pathlib import Path
src, dst, repo, root, source, python, zg = sys.argv[1:]
text = Path(src).read_text(encoding="utf-8")
replacements = [
    ("/Users/you/Projects/personal-github/langhuan-kb/.venv/bin/python", python),
    ("/Users/you/Projects/personal-github/langhuan-kb", repo),
    ("/Users/you/knowledge-source", source),
    ("/Users/you/knowledge", root),
    ("/opt/homebrew/bin/zg", zg),
]
for old, new in replacements:
    text = text.replace(old, new)
Path(dst).parent.mkdir(parents=True, exist_ok=True)
Path(dst).write_text(text, encoding="utf-8")
PY
}

la="$HOME/Library/LaunchAgents"
uid="$(id -u)"
run mkdir -p "$la"
if [ "$INIT" = "1" ] && [ ! -f "$KB_ROOT/.sync_state.json" ]; then
  run env KB_ROOT="$KB_ROOT" KB_SOURCE="$KB_SOURCE" "$KB_PYTHON" "$REPO/src/kb_service/sync.py" --init
fi
run launchctl bootout "gui/$uid/ai.langhuan.kb" 2>/dev/null || true
render_plist "$REPO/scripts/ai.langhuan.kb.plist.example" "$la/ai.langhuan.kb.plist"
run launchctl bootstrap "gui/$uid" "$la/ai.langhuan.kb.plist"
run launchctl kickstart -p "gui/$uid/ai.langhuan.kb"

if [ "$ZINSTALL" = "yes" ] || { [ "$ZINSTALL" = "auto" ] && [ -x "$KB_ZG_BINARY" ]; }; then
  if [ ! -x "$KB_ZG_BINARY" ]; then
    echo "zvec requested but KB_ZG_BINARY is not executable: $KB_ZG_BINARY" >&2
    exit 2
  fi
  run launchctl bootout "gui/$uid/ai.langhuan.kb.zvec" 2>/dev/null || true
  render_plist "$REPO/scripts/ai.langhuan.kb.zvec.plist.example" "$la/ai.langhuan.kb.zvec.plist"
  run launchctl bootstrap "gui/$uid" "$la/ai.langhuan.kb.zvec.plist"
  run launchctl kickstart -p "gui/$uid/ai.langhuan.kb.zvec"
else
  echo "zvec supervisor skipped (use --with-zvec to require it)"
fi
