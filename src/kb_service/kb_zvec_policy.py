#!/usr/bin/env python3
"""Run both existing zvec indexes under one validated visibility snapshot."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import time

try:
    from . import kb_transaction as tx
except ImportError:
    import kb_transaction as tx
try:
    from . import kb_visibility as visibility
except ImportError:
    import kb_visibility as visibility

MAIN_GLOBS = (
    '*.md',
    'structured_text/*.md',
    'raw_text/*.txt',
    '!.zvec-grep/**',
    '!flowable-models/**/*.json',
    '!flowable-models/**/*.bpmn',
    '!flowable-models/**/*.dmn',
    '!flowable-models/**/*.xml',
    '!references/*.xml',
    '!kb_corpus/**',
    '!raw_pdf/*',
    '!raw_word/*',
    '!tests/**',
    '!evaluation/**',
    '!candidates/**',
    '!results/**',
    '!gold/**',
    '!blind_sealed/**',
    '!benchmark/**',
    '!logs/**',
    '!TEMP/**',
    '!**/.sync_state.json',
)
CORPUS_GLOBS = ("*.md", "!*.json")
ZG = os.environ.get("KB_ZG_BINARY", "/opt/homebrew/bin/zg")
EMBEDDING = os.environ.get("KB_ZVEC_EMBEDDING", "local/qwen3-embedding-0.6b")
EMBEDDING_CONCURRENCY = os.environ.get("KB_ZVEC_EMBEDDING_CONCURRENCY", "1")
Z_STATE = ".zvec_state.json"
COMMON = ("--embedding", EMBEDDING,
          "--model-cache", os.environ.get("KB_MODEL_CACHE", str(Path.home() / ".zvec-grep/models")),
          "--embedding-concurrency", EMBEDDING_CONCURRENCY)


def literal_glob(path):
    """Encode literals for the installed zg glob engine, including root-only names."""
    if any(ch in path for ch in ("\\", "\r", "\n")):
        raise tx.TransactionError("UNREPRESENTABLE_ZVEC_EXCLUSION")
    escape = {"*": "[*]", "?": "[?]", "[": "[[]", "{": "[{]", "}": "[}]", ",": "[,]"}
    pattern = "".join(escape.get(ch, f"[{ch}]" if ch.isspace() else ch) for ch in path)
    return pattern


def extra_main_globs(root):
    """Load optional installation-specific main globs from the data root."""
    policy_file = root / ".zvec_policy.json"
    if not os.path.lexists(policy_file):
        return ()
    with tx.secure_open(root, policy_file.name) as stream:
        data = json.load(stream)
    if not isinstance(data, dict) or not isinstance(data.get("main_exclusions"), list):
        raise tx.TransactionError("INVALID_ZVEC_POLICY")
    result = []
    for item in data["main_exclusions"]:
        if not isinstance(item, str) or not item or "\x00" in item:
            raise tx.TransactionError("INVALID_ZVEC_POLICY")
        result.append(item)
    return tuple(result)


def get_policy(root):
    state = visibility.read_state()
    paths = visibility.exclusions(state)
    # A projected file is just another representation of the mapped source.
    projection_file = root / "structured_projection_manifest.json"
    if os.path.lexists(projection_file):
        with tx.secure_open(root, projection_file.name) as stream:
            projections = json.load(stream)
        if not isinstance(projections, list):
            raise tx.TransactionError("INVALID_PROJECTION_MANIFEST")
        for record in projections:
            projection = visibility._relative(record["projection"])
            source = visibility._relative(record["source_path"])
            if visibility.matches_exclusion(source, paths):
                paths.add(projection)
    main, corpus = set(), set()
    for path in paths:
        if path == "kb_corpus":
            corpus.add("!**")
            continue
        if path.startswith("kb_corpus/"):
            rules, rel = corpus, path.removeprefix("kb_corpus/")
        else:
            rules, rel = main, path
        pattern = literal_glob(rel)
        # 合并为单条 brace glob（文件/目录本身 + 其下全部），避免超过 zg 工具 128 条 globs 上限
        exact = pattern + "{,/}" if "/" not in rel else pattern
        rules.add("!" + exact + "{,/**}")
    policy = {
        "main_exclusions": sorted(main), "corpus_exclusions": sorted(corpus),
        "main_extra_globs": list(extra_main_globs(root)),
        "generation_id": state["fts_generation"],
    }
    policy["policy_version"] = tx.digest(json.dumps(policy, sort_keys=True).encode())
    return policy


def combine_exclusions(patterns, *, max_chars=1000, max_items=48):
    """Collapse many negative rg globs into a few brace globs.

    zg accepts at most 128 glob entries and 1024 characters per entry.  Keep the
    logical exclusion list stable for policy_version hashing, but chunk it into
    bounded brace alternations when invoking zg.
    """
    if not patterns:
        return []
    if len(patterns) == 1:
        return list(patterns)
    groups = []
    current = []
    for pattern in sorted(patterns):
        if not pattern.startswith("!"):
            raise tx.TransactionError("INVALID_ZVEC_EXCLUSION")
        body = pattern[1:]
        candidate = "!{" + ",".join([*current, body]) + "}"
        if current and (len(current) >= max_items or len(candidate) > max_chars):
            groups.append("!{" + ",".join(current) + "}")
            current = [body]
        else:
            current.append(body)
    if current:
        groups.append("!{" + ",".join(current) + "}")
    if any(len(group) > 1024 for group in groups):
        raise tx.TransactionError("ZVEC_EXCLUSION_TOO_LONG")
    return groups


def _run(root, scope, globs):
    corpus = scope == "corpus"
    cmd = [ZG, "index", ".", "--no-ignore", "--mode", "auto" if corpus else "server",
           *COMMON, "--debug"]
    for glob in globs:
        cmd.extend(("-g", glob))
    filename = "zg_kbcorpus_cron.log" if corpus else "zg_index_cron.log"
    # Keep the existing log entry points without following a substituted symlink.
    log_dir = Path(os.environ.get("KB_ZVEC_LOG_DIR") or "/tmp")
    log_dir.mkdir(parents=True, exist_ok=True)
    flags = os.O_RDWR | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW | os.O_NONBLOCK
    with os.fdopen(os.open(log_dir / filename, flags, 0o600), "w+") as log:
        code = subprocess.run(cmd, cwd=root, stdout=log, stderr=subprocess.STDOUT).returncode
        status = subprocess.run([ZG, "status"], cwd=root, capture_output=True, text=True)
        for line in (status.stdout + status.stderr).splitlines():
            if any(word in line for word in ("Coverage", "files", "Entities", "Queue")) and "onnxruntime" not in line:
                print(line, file=log)
        log.seek(0)
        print(f"--- {scope} ---")
        print("\n".join(log.read().splitlines()[-4:]))
    return code


DAEMON_LOG = Path(os.environ.get("KB_ZVEC_DAEMON_LOG") or (
    Path(os.environ.get("ZVEC_GREP_HOME") or (Path.home() / ".zvec-grep"))
    / "daemon" / "logs" / "server.log"))
DAEMON_LOG_LIMIT = 50 * 1024 * 1024
DAEMON_LOG_KEEP = 5 * 1024 * 1024


def _rotate_daemon_log():
    """超 50 MB 原地保留尾 5 MB。

    承接自 2026-10-23 版 zvec_grep_index_daily.sh 的日志轮转；该脚本 2026-12-04
    改写为 delegating wrapper 时漏掉了这段，daemon 日志会只增不减。
    只读模式下不调用；轮转失败不阻断索引。
    """
    try:
        if not DAEMON_LOG.is_file() or DAEMON_LOG.stat().st_size <= DAEMON_LOG_LIMIT:
            return
        with DAEMON_LOG.open("rb") as fh:
            fh.seek(-DAEMON_LOG_KEEP, os.SEEK_END)
            tail = fh.read()
        with DAEMON_LOG.open("wb") as fh:
            fh.write(tail)
    except OSError:
        pass


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--bootstrap", action="store_true",
                        help="restore-only: initialize corpus root before indexing")
    args = parser.parse_args()
    root = visibility.KB
    try:
        # The exclusive lock prevents also running two maintenance jobs at once.
        with tx.locked(root, write=not args.check):
            if not args.check:
                # Invalidate a prior ready stamp before any policy/index work.
                # If policy parsing, either child, or this process fails, queries
                # must not accept the previous stamp as a successful maintenance.
                try:
                    (root / Z_STATE).unlink()
                except FileNotFoundError:
                    pass
                tx.write_json(root / Z_STATE, {
                    "status": "rebuilding",
                    "updated_at": time.time(),
                })
            policy = get_policy(root)
            corpus = root / "kb_corpus"
            if corpus.is_symlink() or (corpus / ".zvec-grep").is_symlink():
                raise tx.TransactionError("UNSAFE_CORPUS_ROOT")
            if args.check:
                print(json.dumps(policy, ensure_ascii=False))
                return 0
            if args.bootstrap and corpus.is_dir() and not (corpus / ".zvec-grep").exists():
                (corpus / ".zvec-grep").mkdir(mode=0o700)
            _rotate_daemon_log()
            print("policy_version=" + policy["policy_version"])
            print("generation_id=" + policy["generation_id"])
            tx.write_json(root / Z_STATE, {
                "status": "rebuilding",
                "generation_id": policy["generation_id"],
                "policy_version": policy["policy_version"],
                "updated_at": time.time(),
            })
            main_exclusions = combine_exclusions(policy["main_exclusions"])
            main_rc = _run(root, "main", (*MAIN_GLOBS, *policy["main_extra_globs"], *main_exclusions))
            kb_rc = 0
            if (corpus / ".zvec-grep").is_dir():
                corpus_exclusions = combine_exclusions(policy["corpus_exclusions"])
                kb_rc = _run(corpus, "corpus", (*CORPUS_GLOBS, *corpus_exclusions))
            else:
                print("kb_corpus: 未发现 .zvec-grep，跳过（未初始化）")
            print(f"main_rc={main_rc} kb_rc={kb_rc}")
            if main_rc == 0 and kb_rc == 0:
                tx.write_json(root / Z_STATE, {
                    "status": "ready",
                    "generation_id": policy["generation_id"],
                    "policy_version": policy["policy_version"],
                    "updated_at": time.time(),
                })
            return int(bool(main_rc or kb_rc))
    except (OSError, ValueError, TypeError, KeyError, RuntimeError) as exc:
        print(f"ZVEC_POLICY_UNAVAILABLE: {type(exc).__name__}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
