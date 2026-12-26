#!/usr/bin/env python3
"""Single-process supervisor for the langhuan zvec daemon.

It owns `zg server run` as a child process. The LaunchAgent keeps this
supervisor alive; the supervisor restarts its child on /healthz failure or on
the slower MCP-level probe that catches a "healthz 200 but query thread
stuck" failure mode.
"""
import argparse
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import time
import urllib.error
import urllib.request

try:
    from . import zvec_grep_watch as watch
except ImportError:
    import zvec_grep_watch as watch

ROOT = Path(os.path.expanduser(os.environ.get("KB_ROOT") or "~/knowledge"))
LOG = ROOT / "logs" / "zvec_supervisor.log"
ZG = os.environ.get("KB_ZG_BINARY", "/opt/homebrew/bin/zg")
LISTEN = os.environ.get("ZVEC_GREP_LISTEN", "127.0.0.1:7999")
BASE_URL = f"http://{LISTEN}"
HEALTH_URL = BASE_URL + "/healthz"
HEALTH_INTERVAL = float(os.environ.get("ZVEC_HEALTH_INTERVAL", "30"))
MCP_INTERVAL = float(os.environ.get("ZVEC_MCP_INTERVAL", "7200"))
READY_TIMEOUT = float(os.environ.get("ZVEC_READY_TIMEOUT", "45"))
RETRY_DELAY = float(os.environ.get("ZVEC_RETRY_DELAY", "5"))

_stopping = False


def log(message):
    line = f"{time.strftime('%Y-%m-%d %H:%M:%S')} {message}"
    try:
        LOG.parent.mkdir(parents=True, exist_ok=True)
        with LOG.open("a", encoding="utf-8") as stream:
            stream.write(line + "\n")
    except OSError:
        pass
    print(line, flush=True)


def healthz():
    try:
        with urllib.request.urlopen(HEALTH_URL, timeout=3) as response:
            return response.status == 200
    except (urllib.error.URLError, OSError, TimeoutError):
        return False


def child_command():
    return [ZG, "server", "run", "--listen", LISTEN, "--mcp-toolset", "agent"]


def start_child():
    watch.clear_stale_lock()
    watch.clear_stale_root_locks()
    log("starting zvec daemon: " + " ".join(child_command()))
    log_stream = LOG.open("ab")
    try:
        return subprocess.Popen(
            child_command(), stdin=subprocess.DEVNULL, stdout=log_stream,
            stderr=subprocess.STDOUT, cwd=str(ROOT), start_new_session=True,
            env=os.environ.copy(),
        )
    finally:
        log_stream.close()


def stop_child(process):
    if process is None:
        return
    if process.poll() is not None:
        return
    try:
        os.killpg(os.getpgid(process.pid), signal.SIGTERM)
    except ProcessLookupError:
        return
    try:
        process.wait(timeout=5)
    except subprocess.TimeoutExpired:
        try:
            os.killpg(os.getpgid(process.pid), signal.SIGKILL)
        except ProcessLookupError:
            pass
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            log(f"child {process.pid} did not exit after SIGKILL")


def wait_ready(process):
    deadline = time.time() + READY_TIMEOUT
    while time.time() < deadline and not _stopping:
        if process.poll() is not None:
            return False
        if healthz():
            return True
        time.sleep(0.5)
    return False


def restart(process, reason):
    log(f"restarting zvec daemon: {reason}")
    stop_child(process)
    new = start_child()
    if not wait_ready(new):
        log("replacement daemon did not become ready")
        stop_child(new)
        return None
    log(f"zvec daemon ready pid={new.pid}")
    return new


def handle_signal(signum, _frame):
    global _stopping
    _stopping = True
    log(f"received signal {signum}; stopping")


def check_only():
    healthy = healthz()
    ok, elapsed, note = watch.probe()
    print(json.dumps({
        "healthz": healthy,
        "mcp_probe": ok,
        "mcp_elapsed": round(elapsed, 3),
        "detail": note,
    }, ensure_ascii=False))
    return 0 if healthy and ok else 1


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true",
                        help="probe the current daemon and exit")
    args = parser.parse_args()
    if args.check:
        return check_only()

    if not os.access(ZG, os.X_OK):
        log(f"zvec binary is not executable: {ZG}")
        return 2
    signal.signal(signal.SIGTERM, handle_signal)
    signal.signal(signal.SIGINT, handle_signal)

    # Keep probe() aligned with the supervisor's listen address and data root.
    watch.ROOT = str(ROOT)
    watch.MCP_URL = BASE_URL + "/mcp"
    log(f"supervisor starting root={ROOT} listen={LISTEN} zg={ZG}")

    child = None
    last_probe = 0.0
    while not _stopping:
        if child is None or child.poll() is not None:
            if child is not None:
                log(f"zvec daemon exited rc={child.returncode}")
            child = start_child()
            if not wait_ready(child):
                log("zvec daemon did not become ready")
                stop_child(child)
                child = None
                time.sleep(RETRY_DELAY)
                continue
            log(f"zvec daemon ready pid={child.pid}")
            last_probe = 0.0

        if not healthz():
            child = restart(child, "healthz failed")
            last_probe = 0.0
            if child is None:
                time.sleep(RETRY_DELAY)
            continue

        now = time.time()
        if now - last_probe >= MCP_INTERVAL:
            ok, elapsed, note = watch.probe()
            if not ok:
                child = restart(child, f"mcp probe failed ({elapsed:.1f}s): {note}")
                last_probe = 0.0
                if child is None:
                    time.sleep(RETRY_DELAY)
                continue
            last_probe = now

        time.sleep(HEALTH_INTERVAL)

    if child is not None:
        log("supervisor stopping child")
        stop_child(child)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
