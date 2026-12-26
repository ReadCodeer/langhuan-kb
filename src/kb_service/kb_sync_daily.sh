#!/bin/bash
# 原 03:00 同步任务。继续由 sync.py 负责扫描、事务恢复和 FTS 发布。
set -euo pipefail
SERVICE_DIR="${KB_SERVICE_DIR:-$(cd "$(dirname "$0")" && pwd)}"
kb="${KB_ROOT:-$HOME/knowledge}"
if [ -z "${KB_PYTHON:-}" ] && [ -x "$SERVICE_DIR/../../.venv/bin/python" ]; then
  KB_PYTHON="$SERVICE_DIR/../../.venv/bin/python"
  export KB_PYTHON
fi
py="${KB_PYTHON:-python3}"
export KB_ROOT="$kb"
"$py" -B - "$kb" "$SERVICE_DIR" <<'PY'
import json, subprocess, sys
from pathlib import Path
kb = Path(sys.argv[1])
service = Path(sys.argv[2])
proc = subprocess.run([sys.executable, "-B", str(service / "sync.py")], cwd=str(service), stdout=subprocess.PIPE, text=True)
if proc.returncode:
    print(proc.stdout[-1024:], file=sys.stderr)
    raise SystemExit(proc.returncode)
rows = []
for line in proc.stdout.splitlines():
    try:
        value = json.loads(line)
    except ValueError:
        continue
    if isinstance(value, dict) and "scan_incomplete" in value:
        rows.append(value)
if len(rows) != 1 or rows[0]["scan_incomplete"] or rows[0]["mass_missing"]:
    raise SystemExit("KB_SYNC 未取得完整扫描结果")
result = rows[0]
state = json.loads((kb/".sync_state.json").read_text())
if not state.get("fts_generation"):
    raise SystemExit("KB_SYNC 未取得索引版本")
if not any(result[k] for k in ("new","modified","deleted","parse_failed")):
    print("已是最新，无需同步")
else:
    print("知识库同步完成，新增 {new}，更新 {modified}，来源缺失 {deleted}，待确认删除 {pending_delete}".format(**result))
    print("登记文件",len(state["files"]),"索引版本",state["fts_generation"])
PY
