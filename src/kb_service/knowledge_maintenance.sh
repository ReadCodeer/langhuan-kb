#!/usr/bin/env bash
# knowledge_maintenance.sh — 夜间知识库维护编排
# 顺序：KB 防毒扫描 -> zvec-grep 增量索引。（2026-12-24 skill-lens 退役，技能召回索引步骤已删）
# 由 ai.langhuan.kb LaunchAgent 调用；旧的 Hermes Cron 入口已暂停。
set -u
SERVICE_DIR="${KB_SERVICE_DIR:-$(cd "$(dirname "$0")" && pwd)}"
KB_ROOT="${KB_ROOT:-$HOME/knowledge}"
export KB_ROOT
if [ -z "${KB_PYTHON:-}" ] && [ -x "$SERVICE_DIR/../../.venv/bin/python" ]; then
  KB_PYTHON="$SERVICE_DIR/../../.venv/bin/python"
  export KB_PYTHON
fi
LOCK="$KB_ROOT/.knowledge_maintenance.lock"
mkdir -p "$(dirname "$LOCK")"
if ! mkdir "$LOCK" 2>/dev/null; then
  echo "SKIP: knowledge-maintenance already running"
  exit 0
fi
trap 'rmdir "$LOCK" 2>/dev/null || true' EXIT

overall=0
dry_run="${KNOWLEDGE_MAINTENANCE_DRY_RUN:-0}"
run_step() {
  local label="$1"; shift
  echo "[knowledge-maintenance] START $label"
  if [ "$dry_run" = "1" ]; then
    echo "[knowledge-maintenance] DRY $label: $*"
    return 0
  fi
  if "$@"; then
    echo "[knowledge-maintenance] OK $label"
  else
    local rc=$?
    echo "[knowledge-maintenance] FAIL $label rc=$rc" >&2
    overall=1
  fi
}

run_step kb-poison-scan "${KB_PYTHON:-python3}" "$SERVICE_DIR/kb_poison_scan.py"

zvec_mode="${KB_ZVEC_ENABLED:-auto}"
zg_bin="${KB_ZG_BINARY:-/opt/homebrew/bin/zg}"
case "$zvec_mode" in
  0|false|off|no)
    echo "[knowledge-maintenance] SKIP zvec-grep-index (KB_ZVEC_ENABLED=$zvec_mode)"
    ;;
  auto)
    if [ ! -x "$zg_bin" ] && [ ! -d "$KB_ROOT/.zvec-grep" ]; then
      echo "[knowledge-maintenance] SKIP zvec-grep-index (no zvec installed/initialized)"
    else
      run_step zvec-grep-index "${KB_PYTHON:-python3}" "$SERVICE_DIR/kb_zvec_policy.py"
    fi
    ;;
  *)
    run_step zvec-grep-index "${KB_PYTHON:-python3}" "$SERVICE_DIR/kb_zvec_policy.py"
    ;;
esac

if [ "$overall" -ne 0 ]; then
  echo "[knowledge-maintenance] FAILED: one or more steps failed" >&2
else
  echo "[knowledge-maintenance] COMPLETE"
fi
exit "$overall"
