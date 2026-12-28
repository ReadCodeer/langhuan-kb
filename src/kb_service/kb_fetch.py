#!/usr/bin/env python3
"""Stable evidence retrieval for Markdown, PDF and DOCX.

Markdown uses line/chunk locators. PDF/DOCX locators are only available for
registered source files; arbitrary iCloud paths are refused.
"""
import argparse
import contextlib
import hashlib
import json
import os
import re
import sys
from pathlib import Path

KB = Path(os.path.abspath(os.path.expanduser(os.environ.get("KB_ROOT") or os.environ.get("HERMES_KB_ROOT") or "~/knowledge")))
ICLOUD = Path(os.path.abspath(os.path.expanduser(os.environ.get("KB_SOURCE") or os.environ.get("HERMES_KB_SOURCE") or "~/knowledge-source")))
try:
    from . import kb_transaction as tx
except ImportError:
    import kb_transaction as tx
try:
    from . import kb_visibility
except ImportError:
    import kb_visibility
try:
    from . import pdf_docx_locator
except ImportError:
    import pdf_docx_locator

CHUNK_LINES = 80
LOCATOR_BUDGET = 8000


def _sha256_stream(stream):
    file_digest = getattr(hashlib, "file_digest", None)
    if file_digest is not None:
        return file_digest(stream, "sha256").hexdigest()
    digest = hashlib.sha256()
    for chunk in iter(lambda: stream.read(1024 * 1024), b""):
        digest.update(chunk)
    return digest.hexdigest()


def _source_for_request(path, state):
    try:
        raw = kb_visibility._relative(path)
    except (ValueError, tx.TransactionError):
        raise SystemExit("SOURCE_MAPPING_UNAVAILABLE")
    parts = Path(raw).parts
    if len(parts) != 2 or parts[0] not in {"raw_pdf", "raw_word"} or not raw.endswith(".txt"):
        raise SystemExit("SOURCE_MAPPING_UNAVAILABLE")
    expected_suffix = ".pdf" if parts[0] == "raw_pdf" else ".docx"
    records = state.get("parse_status", {})
    candidates = [key for key, record in records.items() if record.get("raw_path") == raw]
    legacy = {key for key in state.get("files", {}) if Path(key).suffix.lower() == expected_suffix
              and key.replace("/", "_").replace(" ", "_") + ".txt" == parts[-1]}
    if not candidates and len(legacy) == 1:
        raise SystemExit("SOURCE_VERSION_UNVERIFIED")
    if len(candidates) != 1 or legacy - set(candidates):
        raise SystemExit("SOURCE_MAPPING_UNAVAILABLE")
    key = candidates[0]
    record = records[key]
    if (key not in state.get("files", {}) or Path(key).suffix.lower() != expected_suffix
            or record.get("source_path") != key or record.get("source_id") != tx.digest(key.encode())
            or record.get("parse_status") != "success"):
        raise SystemExit("SOURCE_MAPPING_UNAVAILABLE")
    return raw, key, record, expected_suffix


def _one_locator(args, suffix):
    values = (args.page, args.paragraph, args.table, args.query)
    if (sum(value is not None for value in values) != 1 or
        (args.query is not None and not args.query.strip()) or
        (args.row is not None and args.table is None) or
        (suffix == ".pdf" and (args.paragraph is not None or args.table is not None)) or
        (suffix == ".docx" and args.page is not None) or
        any(value is not None for value in (args.anchor, args.chunk, args.line_start, args.line_end))):
        raise SystemExit("INVALID_LOCATOR")


def _pdf_docx_lookup(args):
    state = kb_visibility.read_state()
    if args.scope != "main":
        raise SystemExit("DENIED_BY_VISIBILITY")
    if kb_visibility.status(args.path) not in {"active", "restored", "pending_delete"}:
        raise SystemExit("DENIED_BY_VISIBILITY")
    raw, key, record, suffix = _source_for_request(args.path, state)
    if kb_visibility.is_denied(key):
        raise SystemExit("DENIED_BY_VISIBILITY")
    _one_locator(args, suffix)
    hashes = ("source_sha256", "raw_sha256", "indexed_sha256")
    if not all(isinstance(record.get(field), str) and re.fullmatch(r"[0-9a-f]{64}", record[field])
               for field in hashes):
        raise SystemExit("SOURCE_VERSION_UNVERIFIED")
    if record.get("generation_id") != state["fts_generation"]:
        raise SystemExit("STALE_CONTENT")
    try:
        with tx.secure_open(ICLOUD, key) as stream:
            source_data = stream.read()
        with tx.secure_open(KB, raw) as stream:
            raw_data = stream.read()
    except OSError:
        raise SystemExit("SOURCE_MAPPING_UNAVAILABLE")
    if tx.digest(source_data) != record["source_sha256"] or tx.digest(raw_data) != record["raw_sha256"]:
        raise SystemExit("STALE_CONTENT")
    if args.expected_content_hash and args.expected_content_hash != record["raw_sha256"]:
        raise SystemExit("STALE_CONTENT")
    with contextlib.closing(tx.connect(KB / tx.DATABASE)) as db:
        indexed = db.execute("""SELECT source_sha256, indexed_sha256, content FROM kb_source_manifest
            JOIN documents ON document_path=file_path
            JOIN documents_fts ON documents.id=documents_fts.rowid
            WHERE document_path=? AND active=1""", (str(KB / raw),)).fetchone()
    if (not indexed or indexed[:2] != (record["raw_sha256"], record["indexed_sha256"])
            or tx.digest(indexed[2].encode()) != record["indexed_sha256"]):
        raise SystemExit("STALE_CONTENT")
    try:
        if suffix == ".pdf":
            loc = pdf_docx_locator.parse(suffix, "pdf_locate", source_data, args.query, args.page)
        else:
            loc = pdf_docx_locator.parse(suffix, "docx_locate", source_data, args.query,
                                         args.paragraph, args.table, args.row)
    except tx.TransactionError as exc:
        raise SystemExit(str(exc)) from exc
    except Exception as exc:
        raise SystemExit("PARSER_ERROR") from exc
    for root, rel, expected in ((ICLOUD, key, record["source_sha256"]),
                               (KB, raw, record["raw_sha256"])):
        try:
            with tx.secure_open(root, rel) as stream:
                current = _sha256_stream(stream)
        except OSError:
            raise SystemExit("STALE_CONTENT")
        if current != expected:
            raise SystemExit("STALE_CONTENT")
    if not kb_visibility.visible(raw):
        raise SystemExit("DENIED_BY_VISIBILITY")
    if "text" in loc and len(loc["text"].encode()) > LOCATOR_BUDGET:
        loc.update(text=loc["text"].encode()[:LOCATOR_BUDGET].decode(errors="ignore"), truncated=True)
    if "rows" in loc:
        rows = []
        remaining = LOCATOR_BUDGET
        for row in loc["rows"]:
            # Count structure and escapes as well as UTF-8 text.
            size = len(json.dumps(row, ensure_ascii=False).encode()) + 2
            if size > remaining:
                loc["truncated"] = True
                break
            rows.append(row)
            remaining -= size
        loc["rows"] = rows
    out = {
        "path": raw, "source_path": key, "source_id": record["source_id"],
        "generation_id": state["fts_generation"], "source_sha256": record["source_sha256"],
        "content_hash": record["raw_sha256"], "indexed_sha256": record["indexed_sha256"],
        "locator_verified": True, "path_verified": True, "content_verified": True,
        "source_mapping_verified": True, "source_version_verified": True,
        "source_verified": True, "human_verified": False,
        "verification": "pdf_page" if suffix == ".pdf" else "docx_structure",
        **loc,
    }
    print(json.dumps(out, ensure_ascii=False))


def meta(lines):
    out = {}
    if lines and lines[0].strip() == "---":
        for line in lines[1:]:
            if line.strip() == "---":
                break
            if ":" in line:
                k, v = line.split(":", 1)
                v = v.strip().strip('"').strip("'")
                if k.strip() in ("title", "asof", "stability", "domain"):
                    out[k.strip()] = v.split("#", 1)[0].strip()
    return out


@kb_visibility.read_guard
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--path", required=True)
    ap.add_argument("--scope", choices=["main", "corpus"], default="main")
    ap.add_argument("--line-start", type=int)
    ap.add_argument("--line-end", type=int)
    ap.add_argument("--chunk", help="C0001 style or chunk_id")
    ap.add_argument("--query", help="query text; locate first matching line")
    ap.add_argument("--anchor", help="literal anchor; locate first matching line")
    ap.add_argument("--expected-content-hash")
    ap.add_argument("--page", type=int)
    ap.add_argument("--paragraph", type=int)
    ap.add_argument("--table", type=int)
    ap.add_argument("--row", type=int)
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    try:
        rel = kb_visibility._relative(args.path)
    except (ValueError, tx.TransactionError):
        if Path(args.path).suffix.lower() in (".pdf", ".docx"):
            raise SystemExit("SOURCE_MAPPING_UNAVAILABLE")
        raise SystemExit("refuse path outside KB")
    if any(component.startswith(".") for component in Path(rel).parts):
        raise SystemExit("DENIED_BY_VISIBILITY")
    if not kb_visibility.visible(rel, args.scope):
        raise SystemExit("DENIED_BY_VISIBILITY")
    with contextlib.closing(tx.connect(KB / tx.DATABASE)) as db:
        published = db.execute(
            "SELECT 1 FROM kb_source_manifest WHERE document_path=? AND active=1",
            (str(KB / rel),),
        ).fetchone()
    if not published:
        raise SystemExit("DOCUMENT_NOT_PUBLISHED")
    raw_pdf_word = rel.split("/")[0] in ("raw_pdf", "raw_word")
    if (any(value is not None for value in (args.page, args.paragraph, args.table, args.row))
            or raw_pdf_word and args.query is not None
            or Path(rel).suffix.lower() in (".pdf", ".docx")):
        _pdf_docx_lookup(args)
        return

    p = KB / rel
    with tx.secure_open(KB, rel) as stream:
        data = stream.read()

    # Verify normal text against the same generation/hash chain as PDF/DOCX.
    state = kb_visibility.read_state()
    parts = Path(rel).parts
    is_raw_copy = bool(parts) and parts[0] in {"raw_text", "raw_pdf", "raw_word"}
    if is_raw_copy:
        record = next((item for item in state.get("parse_status", {}).values()
                       if item.get("raw_path") == rel and item.get("parse_status") == "success"), None)
        if not record:
            raise SystemExit("SOURCE_VERSION_UNVERIFIED")
        source_path = record.get("source_path")
        required_hashes = ("source_sha256", "raw_sha256", "indexed_sha256")
        if (not isinstance(source_path, str) or not source_path
                or record.get("source_id") != tx.digest(source_path.encode())
                or not all(isinstance(record.get(field), str)
                           and re.fullmatch(r"[0-9a-f]{64}", record[field])
                           for field in required_hashes)):
            raise SystemExit("SOURCE_VERSION_UNVERIFIED")
        if record.get("generation_id") != state["fts_generation"]:
            raise SystemExit("STALE_CONTENT")
        try:
            with tx.secure_open(ICLOUD, source_path) as stream:
                source_data = stream.read()
        except (OSError, tx.TransactionError):
            raise SystemExit("SOURCE_MAPPING_UNAVAILABLE")
        if tx.digest(source_data) != record["source_sha256"] or tx.digest(data) != record["raw_sha256"]:
            raise SystemExit("STALE_CONTENT")
    with contextlib.closing(tx.connect(KB / tx.DATABASE)) as db:
        indexed = db.execute("""SELECT source_sha256, indexed_sha256, content FROM kb_source_manifest
            JOIN documents ON document_path=file_path
            JOIN documents_fts ON documents.id=documents_fts.rowid
            WHERE document_path=? AND active=1""", (str(p),)).fetchone()
    if is_raw_copy:
        if (not indexed or indexed[:2] != (record["raw_sha256"], record["indexed_sha256"])
                or tx.digest(indexed[2].encode()) != record["indexed_sha256"]):
            raise SystemExit("STALE_CONTENT")
    elif (not indexed or not isinstance(indexed[2], str)
          or tx.digest(data) != indexed[0]
          or tx.digest(indexed[2].encode()) != indexed[1]):
        raise SystemExit("STALE_CONTENT")

    lines = data.decode("utf-8", errors="replace").splitlines()
    total = len(lines)
    anchor_verified = False
    if args.query or args.anchor:
        needle = args.anchor or args.query
        q = needle.strip().lower()
        found = None
        for i, line in enumerate(lines, 1):
            if q and q in line.lower():
                found = i; break
        if found is None and args.query:
            toks = [t for t in re.split(r"\s+", q) if len(t) >= 3]
            for i, line in enumerate(lines, 1):
                if any(t in line.lower() for t in toks):
                    found = i; break
        if found is None:
            print(json.dumps({"path": str(p.relative_to(KB)), "locator_unresolved": True,
                              "path_verified": True, "content_verified": True,
                              "locator_verified": False, "anchor_verified": False,
                              "source_verified": False, "human_verified": False},
                             ensure_ascii=False, indent=2))
            raise SystemExit(3)
        start = max(1, found - 2); end = min(total, found + 2)
        anchor_verified = True
    elif args.chunk:
        m = re.match(r"C(\d+)$", args.chunk)
        if not m:
            raise SystemExit("unknown chunk id; use Cnnnn or line range")
        start = int(m.group(1)) * CHUNK_LINES + 1
        end = min(total, start + CHUNK_LINES - 1)
    else:
        if not args.line_start:
            print(json.dumps({"path": str(p.relative_to(KB)), "locator_unresolved": True,
                              "path_verified": True, "content_verified": True,
                              "locator_verified": False, "anchor_verified": False,
                              "source_verified": False, "human_verified": False},
                             ensure_ascii=False, indent=2))
            raise SystemExit(3)
        start = args.line_start
        end = args.line_end or min(total, start + CHUNK_LINES - 1)
    if start < 1 or end < start or start > total:
        raise SystemExit(f"bad range start={start} end={end} total={total}")
    end = min(end, total)
    digest = tx.digest(data)
    if args.expected_content_hash and digest != args.expected_content_hash:
        raise SystemExit("STALE_CONTENT: file hash does not match index generation")
    rel = str(p.relative_to(KB))
    doc_id = "DOC-" + hashlib.sha1(rel.encode()).hexdigest()[:10]
    chunk_id = "C%04d" % ((start - 1) // CHUNK_LINES)
    stable = hashlib.sha1(f"{rel}:{digest}:{start}:{end}".encode()).hexdigest()[:12]
    snippet = "\n".join(lines[start - 1:end])
    source_version = "unversioned"
    try:
        import subprocess
        g = subprocess.run(["git", "-C", str(KB), "ls-files", "--error-unmatch", rel],
                           capture_output=True, text=True, timeout=5)
        if g.returncode == 0:
            source_version = "git-tracked"
            commit = subprocess.run(["git", "-C", str(KB), "log", "-1", "--format=%H", "--", rel],
                                    capture_output=True, text=True, timeout=5).stdout.strip()
            if commit:
                source_version = "git:" + commit[:12]
    except Exception:
        source_version = "unknown"
    out = {
        "doc_id": doc_id, "chunk_id": chunk_id,
        "chunk_fingerprint": stable, "path": rel,
        "line_start": start, "line_end": end, "total_lines": total,
        "snippet": snippet, "content_hash": digest,
        "source_version": source_version,
        "asof": meta(lines).get("asof"), "stability": meta(lines).get("stability"),
        "domain": meta(lines).get("domain"), "authority": "unknown",
        "path_verified": True, "content_verified": True,
        "locator_verified": True, "anchor_verified": anchor_verified,
        "source_verified": True, "human_verified": False,
        "verification": "line_range_only",
    }
    print(json.dumps(out, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
