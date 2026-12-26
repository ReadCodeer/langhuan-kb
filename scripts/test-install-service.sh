#!/usr/bin/env bash
# Hermetic smoke test for the macOS-only LaunchAgent installer.
set -euo pipefail

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
TMP="$(mktemp -d "${TMPDIR:-/tmp}/langhuan-installer-smoke.XXXXXX")"
trap 'rm -rf "$TMP"' EXIT
mkdir -p "$TMP/bin" "$TMP/kb" "$TMP/source"
PYTHON_BIN="${KB_PYTHON:-$(command -v python3)}"

printf '#!/bin/sh\necho Darwin\n' > "$TMP/bin/uname"
printf '#!/bin/sh\nexit 0\n' > "$TMP/bin/launchctl"
chmod +x "$TMP/bin/uname" "$TMP/bin/launchctl"

HOME="$TMP" PATH="$TMP/bin:$PATH" \
KB_ROOT="$TMP/kb" KB_SOURCE="$TMP/source" KB_PYTHON="$PYTHON_BIN" \
bash "$REPO/scripts/install-service.sh" --no-zvec >/dev/null

test -f "$TMP/Library/LaunchAgents/ai.langhuan.kb.plist"
test ! -f "$TMP/Library/LaunchAgents/ai.langhuan.kb.zvec.plist"

HOME="$TMP" PATH="$TMP/bin:$PATH" \
KB_ROOT="$TMP/kb" KB_SOURCE="$TMP/source" KB_PYTHON="$PYTHON_BIN" \
KB_ZG_BINARY=/usr/bin/true \
bash "$REPO/scripts/install-service.sh" --with-zvec >/dev/null

test -f "$TMP/Library/LaunchAgents/ai.langhuan.kb.zvec.plist"
grep -q 'KB_ZG_BINARY' "$TMP/Library/LaunchAgents/ai.langhuan.kb.zvec.plist"

printf '#!/bin/sh\necho Linux\n' > "$TMP/bin/uname"
set +e
HOME="$TMP" PATH="$TMP/bin:$PATH" \
KB_ROOT="$TMP/kb" KB_SOURCE="$TMP/source" KB_PYTHON="$PYTHON_BIN" \
bash "$REPO/scripts/install-service.sh" --dry-run >/tmp/langhuan-installer-smoke.out 2>&1
rc=$?
set -e
test "$rc" -eq 2
grep -q 'macOS-only' /tmp/langhuan-installer-smoke.out

echo "INSTALL-SERVICE-SMOKE OK"
