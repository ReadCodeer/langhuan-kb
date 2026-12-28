#!/usr/bin/env python3
"""Knowledge Base Search Tool

Agent/CLI access contract:
  - scope=main: work KB (excludes kb_corpus)
  - scope=corpus: GPT/personal corpus only
  - scope=all: both
  - --grep: exact/Chinese grep
  - --json: stable machine-readable output

Examples:
  python3 query.py --grep "担保费 倒轧" --json --scope main
  python3 query.py --grep "纾困贷" --scope all --limit 10
  python3 query.py "Flowable" --scope main
  python3 query.py --stats --json
"""
import argparse
import json
import os
import sqlite3
from pathlib import Path
import sys

KB_DIR = os.path.abspath(os.path.expanduser(os.environ.get("KB_ROOT") or os.environ.get("HERMES_KB_ROOT") or "~/knowledge"))
CORPUS_DIR = os.path.join(KB_DIR, "kb_corpus")
DB_PATH = os.path.join(KB_DIR, "fts_index.db")
try:
    from . import kb_visibility
except ImportError:
    try:
        import kb_visibility
    except Exception:
        kb_visibility = None

_VISIBILITY_SNAPSHOT = None


def _visible(path, source_type="text"):
    global _VISIBILITY_SNAPSHOT
    if kb_visibility is None:
        return False
    if _VISIBILITY_SNAPSHOT is None:
        _VISIBILITY_SNAPSHOT = kb_visibility.snapshot()
    scope = "corpus" if str(source_type).startswith("corpus") else "main"
    return kb_visibility.visible(path, scope, snapshot=_VISIBILITY_SNAPSHOT)

source_names = {
    "text": "📄 文本",
    "pdf": "📕 PDF",
    "word": "📝 Word",
    "structured": "🧩 结构化投影",
}


def get_display_name(stype):
    if stype.startswith("classified:"):
        return f"📚 {stype.split(':', 1)[1]}"
    if stype.startswith("corpus:"):
        return "🗂️ 语料"
    return source_names.get(stype, stype)


def _has_chinese(text):
    return any("\u4e00" <= c <= "\u9fff" for c in text)


def _frontmatter(path):
    """Read title/asof/stability/domain without requiring PyYAML."""
    out = {}
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as fh:
            head = fh.read(4096)
        if not head.startswith("---"):
            return out
        block = head.split("---", 2)[1]
        for line in block.splitlines():
            if ":" not in line:
                continue
            key, value = line.split(":", 1)
            key = key.strip()
            if key in ("title", "domain", "asof", "stability", "source_path"):
                value = value.strip()
                if value.startswith(('"', "'")):
                    value = value.strip('"').strip("'")
                else:
                    value = value.split("#", 1)[0].strip()
                out[key] = value
    except OSError:
        pass
    return out


def _scope_sql(scope):
    if scope == "corpus":
        return " AND d.source_type LIKE 'corpus%'"
    if scope == "main":
        return " AND d.source_type NOT LIKE 'corpus%'"
    return ""


def _source_result(path, source_type, line=0, snippet="", mode="grep",
                   match_count=0, matched_terms=0, total_terms=0):
    meta = _frontmatter(path)
    filename = os.path.basename(path)
    extra = {}
    if source_type == "structured" and meta.get("source_path"):
        filename = os.path.basename(meta["source_path"])
        extra["source_path"] = meta["source_path"]
    return {
        "path": path,
        "filename": filename,
        "source_type": source_type,
        "line": line or None,
        "snippet": (snippet or "")[:500],
        "asof": meta.get("asof"),
        "stability": meta.get("stability"),
        "domain": meta.get("domain"),
        "mode": mode,
        "match_count": match_count,
        "matched_terms": matched_terms,
        "total_terms": total_terms,
        **extra,
    }


try:
    from . import kb_policy
except ImportError:
    try:
        import kb_policy
    except Exception:
        kb_policy = None


def _main_dirs():
    dirs = [
        ("text", os.path.join(KB_DIR, "raw_text")),
        ("pdf", os.path.join(KB_DIR, "raw_pdf")),
        ("word", os.path.join(KB_DIR, "raw_word")),
    ]
    structured = os.path.join(KB_DIR, "structured_text")
    if os.path.isdir(structured):
        dirs.append(("structured", structured))
    if kb_policy is None:
        raise RuntimeError("CLASSIFICATION_POLICY_UNAVAILABLE")
    try:
        allowed = kb_policy.classification_dirs(KB_DIR)
    except Exception as exc:
        raise RuntimeError(f"CLASSIFICATION_POLICY_INVALID: {exc}") from exc
    for d in sorted(os.listdir(KB_DIR)):
        full = os.path.join(KB_DIR, d)
        if (os.path.isdir(full)
                and d not in ("raw_text", "raw_pdf", "raw_word", "references", "kb_corpus")
                and not d.startswith(".")
                and d in allowed):
            dirs.append((f"classified:{d}", full))
    return dirs


def _corpus_dirs():
    return [("corpus", CORPUS_DIR)]


def _is_header_only_placeholder(content):
    """Match build_fts_index._has_pdf_word_text: skip '来源:'-only placeholders."""
    text = content.lstrip("\ufeff")
    lines = text.splitlines()
    if lines and lines[0].startswith("来源:"):
        lines = lines[1:]
    return not "\n".join(lines).strip()


def _grep_search(query, limit=15, source=None, scope="all"):
    """Return structured grep results; exact substring semantics."""
    source_dirs = []
    if scope in ("main", "all"):
        source_dirs.extend(_main_dirs())
    if scope in ("corpus", "all"):
        source_dirs.extend(_corpus_dirs())

    if source:
        source_dirs = [
            (k, v) for k, v in source_dirs
            if k == source or k == f"classified:{source}" or k == "corpus"
        ]

    query = query.strip()
    use_or = "|" in query
    or_keywords = [kw.strip() for kw in query.split("|") if kw.strip()] if use_or else []
    and_keywords = [] if use_or else [kw.strip().lower() for kw in query.split() if kw.strip()]
    results = []

    def consider(path, source_type):
        if not _visible(path, source_type):
            return
        try:
            with open(path, "r", encoding="utf-8", errors="replace") as fh:
                content = fh.read()
        except OSError:
            return
        if source_type in ("pdf", "word") and _is_header_only_placeholder(content):
            return
        lines = content.splitlines()
        content_lower = content.lower()
        keywords = or_keywords if use_or else and_keywords
        match_count = sum(content_lower.count(kw.lower()) for kw in keywords)
        matched_terms = sum(1 for kw in keywords if kw.lower() in content_lower)
        if use_or and match_count == 0:
            return
        if use_or:
            first = (0, "")
            for li, line in enumerate(lines[:500], 1):
                if any(kw.lower() in line.lower() for kw in or_keywords):
                    first = (li, line.strip()[:300])
                    break
            results.append(_source_result(
                path, source_type, first[0], first[1],
                match_count=match_count, matched_terms=matched_terms,
                total_terms=len(keywords)))
        else:
            if not all(kw in content_lower for kw in and_keywords):
                filename_lower = os.path.basename(path).lower()
                if not all(kw in filename_lower for kw in and_keywords):
                    return
                fn_matches = sum(filename_lower.count(kw) for kw in and_keywords)
                results.append(_source_result(
                    path, source_type, 1, os.path.basename(path),
                    match_count=fn_matches,
                    matched_terms=sum(1 for kw in and_keywords if kw in filename_lower),
                    total_terms=len(and_keywords)))
                return
            best = (0, "", 0)
            for li, line in enumerate(lines[:1000], 1):
                low = line.lower()
                count = sum(1 for kw in and_keywords if kw in low)
                if count > best[2]:
                    best = (li, line.strip()[:300], count)
            results.append(_source_result(
                path, source_type, best[0], best[1],
                match_count=match_count, matched_terms=matched_terms,
                total_terms=len(keywords)))

    for src_type, src_dir in source_dirs:
        if not os.path.isdir(src_dir):
            continue
        if src_type == "corpus":
            for root, dirs, files in os.walk(src_dir):
                dirs[:] = [d for d in dirs if not d.startswith(".")]
                for f in sorted(files):
                    if not (f.endswith(".txt") or f.endswith(".md")):
                        continue
                    rel = os.path.relpath(os.path.join(root, f), CORPUS_DIR)
                    ctype = "corpus:personal" if rel.split(os.sep)[0] == "personal" else "corpus"
                    consider(os.path.join(root, f), ctype)
        else:
            for f in sorted(os.listdir(src_dir)):
                if f.endswith(".txt") or f.endswith(".md"):
                    consider(os.path.join(src_dir, f), src_type)
        if len(results) >= limit * 4:
            # Do not stop after raw_text: structured category dirs come later.
            # A raw SQL hit must not hide a direct structured document.
            continue

    def sort_key(r):
        structured = 0 if (r["source_type"].startswith("classified:")
                           or r["source_type"] == "structured") else (
            1 if r["source_type"].startswith("corpus") else 2
        )
        return (structured, -(r.get("match_count") or 0), r["filename"])

    results.sort(key=sort_key)
    return results[:limit]


def _query_meta(path, query):
    """Return line/snippet/count metadata for a trigram hit."""
    keywords = [kw.strip().lower() for kw in query.split() if kw.strip()]
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as fh:
            content = fh.read()
    except OSError:
        return 0, "", 0, 0, len(keywords)
    content_lower = content.lower()
    match_count = sum(content_lower.count(kw) for kw in keywords)
    matched_terms = sum(1 for kw in keywords if kw in content_lower)
    best = (0, "", 0)
    for li, line in enumerate(content.splitlines()[:1000], 1):
        low = line.lower()
        count = sum(1 for kw in keywords if kw in low)
        if count > best[2]:
            best = (li, line.strip()[:300], count)
    return best[0], best[1], match_count, matched_terms, len(keywords)


def _trigram_search(query, limit=15, source=None, scope="all"):
    """Optional FTS5 trigram exact search; returns None when unavailable."""
    if kb_visibility is None or not os.path.exists(DB_PATH):
        return None
    query = query.strip()
    if len(query) < 3 or "|" in query or any(ch.isspace() for ch in query):
        return None
    conn = kb_visibility.tx.connect(Path(DB_PATH))
    conn.row_factory = sqlite3.Row
    try:
        exists = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='documents_trigram'"
        ).fetchone()
        if not exists:
            return None
        sql = """
        SELECT d.id, d.source_type, d.filename, d.file_path,
               snippet(documents_trigram, 1, '<<', '>>', '...', 32) AS snippet_text
        FROM documents_trigram f
        JOIN documents d ON d.id = f.rowid
        WHERE documents_trigram MATCH ?
        """
        params = ['"' + query.replace('"', '""') + '"']
        sql += _scope_sql(scope)
        if source:
            sql += " AND d.source_type = ?"
            params.append(source)
        sql += " ORDER BY rank LIMIT ?"
        params.append(limit)
        rows = conn.execute(sql, params).fetchall()
    except sqlite3.Error:
        return None
    finally:
        conn.close()
    results = []
    for row in rows:
        if not _visible(row["file_path"], row["source_type"]):
            continue
        line, snippet, match_count, matched_terms, total_terms = _query_meta(
            row["file_path"], query)
        results.append(_source_result(
            row["file_path"], row["source_type"], line,
            snippet or row["snippet_text"] or "", mode="trigram",
            match_count=match_count, matched_terms=matched_terms,
            total_terms=total_terms,
        ))
    return results


def _fts_search(query, limit=15, source=None, scope="all"):
    if not os.path.exists(DB_PATH):
        return []
    conn = kb_visibility.tx.connect(Path(DB_PATH))
    conn.row_factory = sqlite3.Row
    c = conn.cursor()
    try:
        sql = """
        SELECT d.id, d.source_type, d.filename, d.file_path,
               snippet(documents_fts, 1, '<<', '>>', '...', 32) AS snippet_text
        FROM documents_fts f
        JOIN documents d ON d.id = f.rowid
        WHERE documents_fts MATCH ?
        """
        params = [query]
        sql += _scope_sql(scope)
        if source:
            sql += " AND d.source_type = ?"
            params.append(source)
        sql += " LIMIT ?"
        params.append(limit)
        rows = c.execute(sql, params).fetchall()
    except sqlite3.Error:
        rows = []
    finally:
        conn.close()
    return [
        _source_result(
            row["file_path"], row["source_type"],
            snippet=row["snippet_text"] or "", mode="fts",
        )
        for row in rows
        if _visible(row["file_path"], row["source_type"])
    ]


def _file_name_search(query, limit=15, source=None, scope="all"):
    if not os.path.exists(DB_PATH):
        return []
    conn = kb_visibility.tx.connect(Path(DB_PATH))
    conn.row_factory = sqlite3.Row
    c = conn.cursor()
    try:
        sql = "SELECT source_type, filename, file_path FROM documents WHERE filename LIKE ?"
        params: list = [f"%{query}%"]
        sql += _scope_sql(scope)
        if source:
            sql += " AND source_type = ?"
            params.append(source)
        sql += " LIMIT ?"
        params.append(limit)
        rows = c.execute(sql, params).fetchall()
    except sqlite3.Error:
        rows = []
    finally:
        conn.close()
    return [
        _source_result(row["file_path"], row["source_type"], mode="filename")
        for row in rows
        if _visible(row["file_path"], row["source_type"])
    ]


def _search(query, limit=15, source=None, scope="all", force_grep=False, force_fts=False):
    if force_grep or _has_chinese(query):
        backend = os.environ.get("KB_EXACT_BACKEND", "auto")
        if backend in ("trigram", "auto"):
            rows = _trigram_search(query, limit, source, scope)
            if rows is not None:
                return rows, "trigram"
        return _grep_search(query, limit, source, scope), "grep"
    if not force_fts:
        rows = _file_name_search(query, limit, source, scope)
        if rows:
            return rows, "filename"
    rows = _fts_search(query, limit, source, scope)
    if rows:
        return rows, "fts"
    return _grep_search(query, limit, source, scope), "grep"


def _print_human(payload):
    print(f"🔍 {payload['query']} | scope={payload['scope']} | mode={payload['mode']} | {payload['count']} 条")
    for i, row in enumerate(payload["results"], 1):
        label = get_display_name(row["source_type"])
        print(f"  [{i}] {label} | {row['filename'][:80]}")
        print(f"      📂 {row['path']}")
        if row.get("line"):
            print(f"      L{row['line']}")
        if row.get("snippet"):
            print(f"      ...{row['snippet'][:240]}")
        if row.get("asof") or row.get("stability"):
            print(f"      asof={row.get('asof') or '-'} stability={row.get('stability') or '-'}")


def stats(as_json=False):
    if not os.path.exists(DB_PATH):
        if as_json:
            print(json.dumps({"ok": False, "error": "index_missing"}, ensure_ascii=False))
        else:
            print("索引数据库未找到")
        return
    conn = kb_visibility.tx.connect(Path(DB_PATH))
    c = conn.cursor()
    rows = c.execute("""
        SELECT source_type, COUNT(*) FROM documents GROUP BY source_type ORDER BY COUNT(*) DESC
    """).fetchall()
    total = sum(n for _, n in rows)
    try:
        generation = c.execute("SELECT value FROM kb_meta WHERE key='generation_id'").fetchone()
        generation = generation[0] if generation else None
    except Exception:
        generation = None
    payload = {
        "ok": True,
        "db": DB_PATH,
        "db_bytes": os.path.getsize(DB_PATH),
        "total": total,
        "generation": generation,
        "sources": {stype: n for stype, n in rows},
    }
    conn.close()
    if as_json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return
    print("📊 知识库统计\n")
    labels = {"text": "文本/SQL文件", "pdf": "PDF提取", "word": "Word文档"}
    for stype, n in rows:
        print(f"  {labels.get(stype, stype):15s} : {n:4d} 个文件")
    print(f"  {'合计':15s} : {total:4d} 个文件")
    print(f"  数据库大小: {os.path.getsize(DB_PATH)//1024}KB")


def rebuild():
    import subprocess
    build_script = os.path.join(os.path.dirname(os.path.abspath(__file__)), "build_fts_index.py")
    result = subprocess.run(
        [sys.executable, build_script],
        capture_output=True, text=True,
    )
    print(result.stdout)
    if result.stderr:
        print("错误:", result.stderr)
    return result.returncode


def main():
    parser = argparse.ArgumentParser(description="知识库搜索工具")
    parser.add_argument("query", nargs="?", help="搜索关键词")
    parser.add_argument("--limit", "-l", type=int, default=15)
    parser.add_argument("--source", "-s", choices=["text", "pdf", "word"])
    parser.add_argument("--scope", choices=["main", "corpus", "all"], default="all",
                        help="main=工作库，corpus=语料库，all=两者")
    parser.add_argument("--grep", action="store_true", help="强制 grep")
    parser.add_argument("--fts", action="store_true", help="强制 FTS5")
    parser.add_argument("--json", action="store_true", help="输出 JSON")
    parser.add_argument("--stats", action="store_true")
    parser.add_argument("--rebuild", action="store_true")
    args = parser.parse_args()

    if args.rebuild:
        return rebuild()
    if kb_visibility is None:
        raise SystemExit("VISIBILITY_UNAVAILABLE")
    try:
        return kb_visibility.read_guard(_read_command)(args)
    except RuntimeError as exc:
        print(f"KB_UNAVAILABLE: {exc}", file=sys.stderr)
        return 1


def _read_command(args):
    if args.stats:
        stats(args.json)
        return 0
    if not args.query:
        stats(args.json)
        return 0

    results, mode = _search(
        args.query, args.limit, args.source, args.scope,
        force_grep=args.grep, force_fts=args.fts,
    )
    payload = {
        "query": args.query,
        "scope": args.scope,
        "mode": mode,
        "count": len(results),
        "results": results,
    }
    if args.json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        _print_human(payload)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
