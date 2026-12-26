#!/bin/bash
# Run a synthetic langhuan-kb demo without private data.
set -euo pipefail

REPO="$(cd "$(dirname "$0")/.." && pwd)"
if [ -n "${KB_PYTHON:-}" ]; then
  PY="$KB_PYTHON"
elif [ -x "$REPO/.venv/bin/python" ]; then
  PY="$REPO/.venv/bin/python"
else
  PY="${PYTHON:-python3}"
fi
ROOT="$(mktemp -d "${TMPDIR:-/tmp}/langhuan-demo.XXXXXX")"
trap 'rm -rf "$ROOT"' EXIT

cp -R "$REPO/examples/mini_kb/." "$ROOT/"
printf '%s\n' '{"version":1,"paths":["raw_text/private.txt"]}' > "$ROOT/.kb_denylist.json"
printf '%s\n' '{"files":{},"parse_status":{},"tombstones":{},"fts_generation":"gen-demo","fts_documents":0}' > "$ROOT/.sync_state.json"

KB_ROOT="$ROOT" PYTHONPATH="$REPO/src/kb_service" "$PY" \
  "$REPO/src/kb_service/build_fts_index.py" --bootstrap

echo "--- exact search ---"
KB_ROOT="$ROOT" PYTHONPATH="$REPO/src/kb_service" "$PY" \
  "$REPO/src/kb_service/kb_search.py" \
  --query "纾困贷" --mode exact --scope main --limit 5 --json

echo "--- corpus scope ---"
KB_ROOT="$ROOT" PYTHONPATH="$REPO/src/kb_service" "$PY" \
  "$REPO/src/kb_service/kb_search.py" \
  --query "对话" --mode exact --scope corpus --limit 5 --json
