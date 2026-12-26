#!/bin/bash
# Langhuan KB nightly service entry point.
# Runs the single writer (sync) followed by maintenance.
# This is intentionally independent of Hermes cron; only sync.py writes.
set -u

SERVICE_DIR="${KB_SERVICE_DIR:-$(cd "$(dirname "$0")/../src/kb_service" && pwd)}"
export KB_ROOT="${KB_ROOT:-$HOME/knowledge}"
export KB_SERVICE_DIR="$SERVICE_DIR"
if [ -z "${KB_PYTHON:-}" ] && [ -x "$SERVICE_DIR/../../.venv/bin/python" ]; then
  export KB_PYTHON="$SERVICE_DIR/../../.venv/bin/python"
fi

rc=0
"$SERVICE_DIR/kb_sync_daily.sh" || rc=$?
"$SERVICE_DIR/knowledge_maintenance.sh" || rc=$?

if [ "$rc" -eq 0 ]; then
  echo "[langhuan-kb] nightly COMPLETE"
else
  echo "[langhuan-kb] nightly FAILED rc=$rc" >&2
fi
exit "$rc"
