#!/usr/bin/env python3
"""zvec-grep daemon 解卡看门狗。

背景：daemon 冷启后首次查询可能整支卡住——MCP 侧 300s 超时，`/healthz` 仍返回 200，
主线程 idle 在 uv__io_poll；MCP 客户端不会自己解卡，只能重启 daemon。

关键教训（2026-11-06 实测）：
  `zg query --fts` 走的是 CLI 自己的进程，daemon 被 SIGSTOP 后它照样 1.6s 返回 → 不能用来探活。
  唯一有效探针 = 直接打 daemon 的 MCP 端点：POST http://127.0.0.1:7999/mcp
  （initialize 取 mcp-session-id → tools/call 带 fts，纯词法不吃 embedding）。

策略：
  1. HTTP 探针超过 PROBE_TIMEOUT 秒无响应 → 判卡死
  2. `launchctl kickstart -k` 重启 daemon，复探
  3. 恢复 → 日间打一行简报（有输出即投递）；仍失败 → 🔴 红条
  4. 健康时零输出（cron 视为 silent）；22:00-08:00 仅写本地日志，不向 cron stdout 投递

退出码：0 = 健康或已自愈；1 = 重启后仍不通（红）
"""
import json
import os
import pathlib
import subprocess
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime

MCP_URL = "http://127.0.0.1:7999/mcp"
ROOT = os.path.expanduser(os.environ.get("KB_ROOT", "~/knowledge"))
LABEL = f"gui/{os.getuid()}/ai.langhuan.kb.zvec"
LOG = os.path.join(ROOT, "logs", "zvec_watch.log")
STATE = os.path.join(ROOT, ".zvec_watch_state.json")
PROBE_TIMEOUT = 10          # 正常 0.03~3s；>10s 视为卡死
RECOVER_WAIT = 25           # kickstart 后等待就绪上限
ALERT_DEDUPE_SEC = 1800     # 同一故障 30 分钟内只投一次（重启照样做）
QUIET_START_HOUR = 22       # 22:00-08:00 只写本地日志，不向 cron stdout/微信投递
QUIET_END_HOUR = 8


def _is_night_quiet(now=None):
    h = (now or datetime.now()).hour
    return h >= QUIET_START_HOUR or h < QUIET_END_HOUR


def _emit(text):
    if not _is_night_quiet():
        print(text)


def log(msg):
    line = f"{datetime.now():%Y-%m-%d %H:%M:%S} {msg}"
    os.makedirs(os.path.dirname(LOG), exist_ok=True)
    with open(LOG, "a", encoding="utf-8") as f:
        f.write(line + "\n")


def _post(payload, timeout, session_id=None):
    headers = {"Content-Type": "application/json",
               "Accept": "application/json, text/event-stream"}
    if session_id:
        headers["Mcp-Session-Id"] = session_id
    req = urllib.request.Request(MCP_URL, data=json.dumps(payload).encode(), headers=headers)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        body = resp.read().decode("utf-8", "replace")
        return body, dict(resp.headers)


def _sse_json(body):
    for line in body.splitlines():
        if line.startswith("data:"):
            try:
                return json.loads(line[5:].strip())
            except Exception:  # noqa: BLE001
                return {}
    try:
        return json.loads(body)
    except Exception:  # noqa: BLE001
        return {}


def probe():
    """返回 (ok, 秒数, 备注)。走 daemon 的 MCP 端点，纯词法。"""
    t0 = time.time()
    try:
        body, hdrs = _post({"jsonrpc": "2.0", "id": 1, "method": "initialize",
                            "params": {"protocolVersion": "2024-11-05", "capabilities": {},
                                       "clientInfo": {"name": "watchdog", "version": "0"}}},
                           timeout=PROBE_TIMEOUT)
        sid = hdrs.get("mcp-session-id") or hdrs.get("Mcp-Session-Id")
        if not sid:
            return False, time.time() - t0, "未拿到 session id"
        body2, _ = _post({"jsonrpc": "2.0", "id": 2, "method": "tools/call",
                          "params": {"name": "zvec_grep_search",
                                     "arguments": {"root": ROOT, "fts": "watchdog", "limit": 1}}},
                         timeout=PROBE_TIMEOUT, session_id=sid)
        data = _sse_json(body2)
        text = json.dumps(data, ensure_ascii=False)
        ok = "freshness" in text or "result" in data
        return ok, time.time() - t0, text[:120]
    except subprocess.TimeoutExpired:  # 兼容旧路径
        return False, time.time() - t0, f"超时 >{PROBE_TIMEOUT}s"
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        return False, time.time() - t0, f"超时/不可达 {type(exc).__name__}"
    except Exception as exc:  # noqa: BLE001
        return False, time.time() - t0, f"异常 {type(exc).__name__}: {exc}"


def daemon_pid():
    try:
        r = subprocess.run(["launchctl", "print", LABEL], capture_output=True, text=True, timeout=15)
    except Exception:  # noqa: BLE001
        return ""
    for line in (r.stdout or "").splitlines():
        s = line.strip()
        if s.startswith("pid ="):
            return s.split("=", 1)[1].strip()
    return ""


def clear_stale_lock():
    """锁文件里的 pid 在重启后可能被别的进程复用（本次是 assistantd）。
    仅当该 pid 的命令行既不含 zvec 也不含 zg server 时，视为陈旧锁并移走。
    （2026-12-22：daemon 实际命令是 `node ... /opt/homebrew/bin/zg server run`，
    不含 'zvec' 字样；旧判据会把活锁误判 stale。）"""
    lock = pathlib.Path.home() / ".zvec-grep/daemon/instance.lock"
    try:
        data = json.loads(lock.read_text())
        pid = int(data.get("pid") or 0)
    except Exception:
        return False
    if pid <= 0:
        return False
    try:
        out = subprocess.run(["ps", "-p", str(pid), "-o", "command="],
                             capture_output=True, text=True, timeout=10).stdout or ""
    except Exception:
        return False
    if "zvec" in out.lower() or "zg server" in out.lower():
        return False
    try:
        lock.rename(lock.with_suffix(lock.suffix + ".stale"))
    except Exception:
        return False
    log(f"STALE_LOCK pid={pid} moved aside (cmd={out.strip()[:60]})")
    return True


def clear_stale_root_locks():
    """per-root 写锁（<root>/.zvec-grep/locks/daemon.json）同样会因 PID 复用变成僵尸。
    只在 pid 的命令行不含 zvec 时移走。"""
    root = pathlib.Path(ROOT)
    if not root.is_dir():
        return
    skip = {"node_modules", ".git", "cache", "__pycache__"}
    for dirpath, dirnames, filenames in os.walk(root):
        rel = pathlib.Path(dirpath).relative_to(root)
        if len(rel.parts) > 5:
            dirnames[:] = []
            continue
        dirnames[:] = [d for d in dirnames if d not in skip]
        if "daemon.json" not in filenames or pathlib.Path(dirpath).name != "locks":
            continue
        f = pathlib.Path(dirpath) / "daemon.json"
        try:
            data = json.loads(f.read_text())
            pid = int(data.get("pid") or 0)
        except Exception:
            continue
        if pid <= 0:
            continue
        try:
            out = subprocess.run(["ps", "-p", str(pid), "-o", "command="],
                                 capture_output=True, text=True, timeout=10).stdout or ""
        except Exception:
            continue
        if "zvec" in out.lower() or "zg " in out.lower():
            continue
        try:
            f.rename(f.with_suffix(".json.stale"))
            log(f"STALE_ROOT_LOCK {f} pid={pid} moved aside")
        except Exception:
            pass


def kickstart():
    clear_stale_lock()
    clear_stale_root_locks()
    # kickstart -k 会先杀旧进程再启新进程；旧 daemon 卡死时 SIGTERM 生效慢，
    # launchctl 可能一直等到子进程超时（实测 2026-12-16 17:31：30s 超时，
    # 但服务在超时后 10s 就起来了）。所以超时只记日志，继续走就绪轮询，
    # 由 RECOVER_WAIT 判定生死——避免把“慢启动”误报成“重启无效”。
    try:
        subprocess.run(["launchctl", "kickstart", "-k", LABEL], capture_output=True, timeout=30)
    except subprocess.TimeoutExpired:
        log("KICKSTART slow: launchctl still waiting (old pid exiting), continue polling")
    except OSError as exc:
        log(f"KICKSTART failed: {type(exc).__name__}")
        return False
    deadline = time.time() + RECOVER_WAIT
    while time.time() < deadline:
        time.sleep(2)
        ok, _, _ = probe()
        if ok:
            return True
    return False


def load_state():
    try:
        with open(STATE, encoding="utf-8") as f:
            return json.load(f)
    except Exception:  # noqa: BLE001
        return {}


def save_state(st):
    os.makedirs(os.path.dirname(STATE), exist_ok=True)
    tmp = STATE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(st, f, ensure_ascii=False)
    os.replace(tmp, STATE)


def main():
    ok, dt, note = probe()
    if ok:
        st = load_state()
        if st.get("failing"):
            _emit(f"✅ zvec-grep daemon 已恢复正常（探活 {dt:.2f}s）")
            log(f"RECOVERED probe={dt:.2f}s")
            save_state({"failing": False, "last_ok": datetime.now().isoformat(timespec="seconds")})
        return 0

    pid_before = daemon_pid()
    log(f"STUCK probe={dt:.1f}s pid={pid_before} detail={note}")

    revived = kickstart()
    pid_after = daemon_pid()
    st = load_state()
    now = time.time()
    last_alert = float(st.get("last_alert_ts") or 0)
    quiet = (now - last_alert) < ALERT_DEDUPE_SEC

    if revived:
        log(f"KICKSTARED ok pid {pid_before}→{pid_after}")
        if not quiet:
            _emit(f"🔧 zvec-grep daemon 卡死后已自动重启恢复\n"
                  f"探活首查超 {dt:.0f}s（阈值 {PROBE_TIMEOUT}s），重启后正常\n"
                  f"PID {pid_before or '?'} → {pid_after or '?'}")
            save_state({"failing": False, "last_alert_ts": now,
                        "last_kick_ts": now, "last_ok": datetime.now().isoformat(timespec="seconds")})
        else:
            save_state({"failing": False, "last_alert_ts": last_alert,
                        "last_kick_ts": now, "last_ok": datetime.now().isoformat(timespec="seconds")})
        return 0

    log(f"KICKSTAR FAILED pid_after={pid_after}")
    _emit(f"🔴 zvec-grep daemon 卡死且重启无效\n"
          f"探活超 {dt:.0f}s，kickstart 后 {RECOVER_WAIT}s 内仍未恢复\n"
          f"PID {pid_before or '?'} → {pid_after or '无'}\n"
          f"排查：`launchctl print {LABEL}` / `tail ~/knowledge/logs/zvec_supervisor.log`")
    save_state({"failing": True, "last_alert_ts": now,
                "last_kick_ts": now, "pid_after": pid_after})
    return 1


if __name__ == "__main__":
    sys.exit(main())
