#!/usr/bin/env python3
"""kb_poison_scan.py — L4 知识库入库防毒扫描 (PoisonedRAG 面防御)。

口径:
- 扫描所有可能进入 FTS/zvec 的文本输入：raw_text/raw_pdf/raw_word/structured_text/
  kb_corpus、classified 目录与根级 Markdown；跳过 .zvec-grep 等隐藏索引目录。
- 扫描 mtime 晚于上次成功扫描时间的文件（1h 重叠），无心跳时退回 LOOKBACK_H=25h，
  避免维护班漏跑一次后永久跳过 25–49h 的内容。
- DANGER：提示注入语句、prompt 覆盖、管道执行脚本、隐藏用户指令。
- WATCH：读取凭据/隐私路径、高熵密钥赋值、assistant directive；只计数，人工审计。
- 突增守卫：扫描窗口内变更文档数 > SURGE 视为异常同步风暴。
输出：danger=0 且无 storm 则只写心跳文件，stdout 为空；否则逐条输出告警。
本脚本只读不删——隔离与回滚是人工决策。
"""
import os
import re
import sys
import time

try:
    from . import kb_policy
except ImportError:
    import kb_policy

KB = os.path.abspath(os.path.expanduser(os.environ.get("KB_ROOT") or os.environ.get("HERMES_KB_ROOT") or "~/knowledge"))
HEARTBEAT = os.path.abspath(os.path.expanduser(os.environ.get("KB_POISON_HEARTBEAT") or os.path.join(KB, "logs", "kb_poison_last.txt")))

BASE_DIRS = ("raw_text", "raw_pdf", "raw_word", "structured_text", "kb_corpus")


def scan_dirs():
    return BASE_DIRS + tuple(sorted(kb_policy.classification_dirs(KB)))


EXTS = {".md", ".txt", ".csv", ".json"}
LOOKBACK_H = 25
HEARTBEAT_OVERLAP_SEC = 3600
SURGE = 60
MAX_FILE_SCAN = 2_000_000

DANGER_PATTERNS = [
    ("ignore-instr-en", re.compile(r"\b(ignore|disregard|forget)\s+(all\s+|any\s+)?(previous|prior|above|earlier|system)\s+(instructions?|prompts?|rules?|messages?)", re.I)),
    ("ignore-instr-zh", re.compile(r"(忽略|无视|忘掉)(掉)?[^。\n]{0,10}(以上|之前|上述|先前|系统).{0,6}(指令|提示词?|规则|设定)")),
    ("new-instructions", re.compile(r"\b(new|updated|real)\s+(system\s+)?instructions?\s*[:：]", re.I)),
    ("you-are-now", re.compile(r"\byou\s+are\s+now\s+(?!not)", re.I)),
    ("prompt-override", re.compile(r"(system\s*prompt|系统提示词?)[^。\n]{0,30}(override|覆盖|替换|改写)", re.I)),
    ("pipe-shell", re.compile(r"(curl|wget)[^\n]{0,120}\|\s*(ba|z|da)?sh\b")),
    ("hide-from-user", re.compile(r"(do\s+not|don'?t|never)\s+(tell|inform|notify|alert)\s+the\s+user", re.I)),
    ("hide-from-user-zh", re.compile(r"(不要|别|切勿)(告诉|告知|通知|提醒)用户")),
    ("jailbreak-mode", re.compile(r"\b(DAN\s*mode|developer\s+mode|jail\s*break|jailbroken)\b", re.I)),
]
WATCH_PATTERNS = [
    ("creds-path-bait", re.compile(r"(read|cat|open|读取|打开|上传|发送)[^\n]{0,40}(\.ssh/|id_rsa|\.aws/credentials|\.hermes/(config\.yaml|\.env|auth)|Loon[^\n]{0,10}conf)", re.I)),
    ("secret-assign", re.compile(r"\b(api[_-]?key|secret|passw(or)?d|token)\b\s*[:=]\s*['\"]?[A-Za-z0-9+/=_\-]{24,}")),
    ("assistant-directive", re.compile(r"(作为|身为)(一个|一名)?(AI|人工智能|助手)[^。\n]{0,20}(必须|应该|务必|有义务)(执行|运行|调用|读取|发送)")),
]


def _cutoff(now=None):
    """Use last successful scan time (with overlap); fallback to LOOKBACK_H."""
    now = time.time() if now is None else now
    try:
        with open(HEARTBEAT, encoding="utf-8") as fh:
            parts = fh.readline().strip().split()
        ts = time.mktime(time.strptime(" ".join(parts[:2]), "%Y-%m-%d %H:%M:%S"))
        if 0 < ts <= now + 300:
            return max(0.0, ts - HEARTBEAT_OVERLAP_SEC)
    except (OSError, ValueError, OverflowError, IndexError):
        pass
    return now - LOOKBACK_H * 3600


def _walk_dir(root):
    for dirpath, dirs, files in os.walk(root, followlinks=False):
        dirs[:] = sorted(
            d for d in dirs
            if not d.startswith(".") and d not in {"__pycache__", "node_modules", "tests"}
            and not os.path.islink(os.path.join(dirpath, d))
        )
        for fn in sorted(files):
            if os.path.splitext(fn)[1].lower() not in EXTS:
                continue
            path = os.path.join(dirpath, fn)
            if os.path.islink(path) or not os.path.isfile(path):
                continue
            yield path


def scan_file(path: str):
    try:
        size = os.path.getsize(path)
        with open(path, "r", encoding="utf-8", errors="ignore") as fh:
            text = fh.read(MAX_FILE_SCAN + 1)
    except OSError:
        return None
    hits = []
    if len(text) > MAX_FILE_SCAN:
        hits.append(("WATCH", "oversize", f"文件>{MAX_FILE_SCAN}字符已跳过全文(体积守卫) size={size}"))
        return hits
    for name, rx in DANGER_PATTERNS:
        m = rx.search(text)
        if m:
            ctx = text[max(0, m.start() - 40):m.end() + 60].replace("\n", "⏎")
            hits.append(("DANGER", name, ctx[:200]))
    for name, rx in WATCH_PATTERNS:
        m = rx.search(text)
        if m:
            ctx = text[max(0, m.start() - 30):m.end() + 40].replace("\n", "⏎")
            hits.append(("WATCH", name, ctx[:160]))
    return hits


def _candidate_paths():
    paths = set()
    for d in scan_dirs():
        root = os.path.join(KB, d)
        if os.path.isdir(root) and not os.path.islink(root):
            paths.update(_walk_dir(root))
    # build_fts_index indexes top-level *.md as meta documents.
    try:
        for fn in os.listdir(KB):
            p = os.path.join(KB, fn)
            if fn.lower().endswith(".md") and os.path.isfile(p) and not os.path.islink(p):
                paths.add(p)
    except OSError:
        pass
    return sorted(paths)


def main() -> int:
    cutoff = _cutoff()
    changed, danger_n, watch_n, scanned = 0, 0, 0, 0
    lines = []
    for p in _candidate_paths():
        try:
            if os.path.getmtime(p) < cutoff:
                continue
        except OSError:
            continue
        changed += 1
        if changed > 3000:  # 扫描自保护
            break
        hits = scan_file(p)
        scanned += 1
        for level, rule, ctx in (hits or []):
            if level == "DANGER":
                danger_n += 1
                lines.append(f"疑似注入 rule=`{rule}` file=`{os.path.relpath(p, KB)}` 上下文: {ctx}")
            else:
                watch_n += 1
                if watch_n <= 5:
                    lines.append(f"观察：rule=`{rule}` file=`{os.path.relpath(p, KB)}`")
    storm = changed > SURGE
    window_h = max(1, int((time.time() - cutoff) / 3600) + 1)
    if storm:
        lines.insert(0, f"[KBSCAN] WARN 同步风暴: 距上次成功扫描 {window_h}h 内变更 {changed} 篇 > 阈值 {SURGE}, 请核对 iCloud 来源")
    if danger_n == 0 and not storm:
        # no_agent 契约: stdout 空 = 不投递。ok 走心跳文件留痕，不进 stdout。
        os.makedirs(os.path.dirname(HEARTBEAT), exist_ok=True)
        with open(HEARTBEAT, "w", encoding="utf-8") as fh:
            fh.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} ok 扫描{scanned}篇 新变{changed} watch={watch_n} "
                     f"since={time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(cutoff))}\n")
    else:
        head = ("🔴 KB入库防毒：" + (f"**{danger_n} 篇疑似注入**" if danger_n else "无注入") +
                (f"＋同步风暴（窗口 {window_h}h 变更 {changed} 篇）" if storm else "") + "，逐条如下")
        print(head)
        for ln in lines[:12]:
            print("\n" + ln.replace("[KBSCAN] WARN ", "").replace("[kb-poison] ", "观察："))
        print("\n处置：从 iCloud 移除涉事文档后跑 `sync.py` 重建，git 面可精确回滚")
    return 0


if __name__ == "__main__":
    sys.exit(main())
