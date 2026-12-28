#!/usr/bin/env python3
"""Build and atomically publish a verified FTS generation."""
import argparse
import contextlib
import json
import os
from pathlib import Path
import sqlite3
import sys
import tempfile
import time
import uuid

try:
    from . import kb_transaction as tx
except ImportError:
    import kb_transaction as tx
try:
    from . import kb_visibility as visibility
except ImportError:
    import kb_visibility as visibility
try:
    from . import kb_policy
except ImportError:
    import kb_policy

KB = visibility.KB
KNOWN_CLASSIFICATION = kb_policy.DEFAULT_CLASSIFICATION
RAW_DIRS = {"raw_text": "text", "raw_pdf": "pdf", "raw_word": "word"}
EXTRA_DIRS = {"structured_text": "structured"}
LIMIT = 500_000

SCHEMA = """
CREATE TABLE documents (id INTEGER PRIMARY KEY, source_type TEXT, filename TEXT, file_path TEXT, indexed_at TEXT);
CREATE VIRTUAL TABLE documents_fts USING fts5(title, content, tokenize='unicode61');
CREATE VIRTUAL TABLE documents_trigram USING fts5(title, content, tokenize='trigram');
CREATE TABLE kb_source_manifest (document_path TEXT PRIMARY KEY, source_type TEXT, source_sha256 TEXT, indexed_sha256 TEXT, file_size INTEGER, indexed_chars INTEGER, truncated INTEGER, last_indexed_at TEXT, active INTEGER, tombstone_status TEXT);
CREATE TABLE kb_meta (key TEXT PRIMARY KEY, value TEXT);
"""


def create_empty_database(path, generation):
    """Create a valid zero-document FTS database for first-run initialization."""
    with contextlib.closing(sqlite3.connect(path)) as db:
        db.execute("PRAGMA journal_mode=DELETE")
        db.executescript(SCHEMA)
        db.execute("INSERT INTO kb_meta VALUES (?, ?)", ("generation_id", generation))
        db.commit()


def _has_pdf_word_text(path):
    """Skip header-only extraction placeholders (OCR_REQUIRED / empty PDF/Word)."""
    if path.suffix != ".txt":
        return True
    try:
        text = path.read_text(encoding="utf-8", errors="replace").lstrip("\ufeff")
    except OSError:
        return False
    lines = text.splitlines()
    if lines and lines[0].startswith("来源:"):
        lines = lines[1:]
    return bool("\n".join(lines).strip())


def _files(root, overlay):
    files = {}
    classified = kb_policy.classification_dirs(root)
    for directory in sorted(root.iterdir()):
        if directory.is_symlink():
            continue
        name = directory.name
        if directory.is_dir() and (name in RAW_DIRS or name in EXTRA_DIRS or name in classified):
            kind = RAW_DIRS.get(name, EXTRA_DIRS.get(name, f"classified:{name}"))
            for path in directory.iterdir():
                suffixes = (".md",) if name in EXTRA_DIRS else (".txt", ".md")
                if path.suffix in suffixes and not path.is_symlink():
                    if name in ("raw_pdf", "raw_word") and not _has_pdf_word_text(path):
                        continue
                    files[path.relative_to(root).as_posix()] = kind
        elif directory.is_file() and directory.suffix == ".md" and not directory.is_symlink():
            files[name] = "meta"
        elif directory.is_dir() and name == "kb_corpus":
            for subdir, dirs, names in os.walk(directory, onerror=_raise):
                dirs[:] = [d for d in dirs if not (Path(subdir) / d).is_symlink()]
                for filename in names:
                    path = Path(subdir) / filename
                    if path.suffix in (".md", ".txt") and not path.is_symlink():
                        rel = path.relative_to(root)
                        files[rel.as_posix()] = "corpus:personal" if "personal" in rel.parts[1:-1] else "corpus"
    for rel in overlay:
        top = Path(rel).parts[0]
        files[rel] = RAW_DIRS[top] if top in RAW_DIRS else EXTRA_DIRS[top]
    return files


def _raise(error):
    raise error


def _content(data):
    text = data.decode("utf-8", errors="replace").replace("\r\n", "\n").replace("\r", "\n")
    truncated = len(text) > LIMIT
    return (text[:LIMIT] + "\n\n[...截断]" if truncated else text), truncated


def build_candidate(root, target, state, overlay):
    visibility.validate_state(state)
    exclusions = visibility.exclusions(state)
    files = {rel: kind for rel, kind in _files(root, overlay).items()
             if not visibility.matches_exclusion(rel, exclusions)}
    generation = time.strftime("gen-%Y%m%d-%H%M%S-") + uuid.uuid4().hex
    now = time.strftime("%Y-%m-%d %H:%M:%S")
    with contextlib.closing(sqlite3.connect(target)) as db:
        db.execute("PRAGMA journal_mode=DELETE")
        db.executescript(SCHEMA)
        db.execute("INSERT INTO kb_meta VALUES (?, ?)", ("generation_id", generation))
        manifests = {}
        for rel, kind in sorted(files.items()):
            if rel in overlay:
                data = overlay[rel].read_bytes()
            else:
                with tx.secure_open(root, rel) as stream:
                    data = stream.read()
            text, truncated = _content(data)
            path = str(root / rel)
            filename = Path(rel).name
            indexed_hash = tx.digest(text.encode())
            source_hash = tx.digest(data)
            row = db.execute("INSERT INTO documents(source_type,filename,file_path,indexed_at) VALUES(?,?,?,?)",
                             (kind, filename, path, now))
            db.execute("INSERT INTO documents_fts(rowid,title,content) VALUES(?,?,?)",
                       (row.lastrowid, filename.replace(".txt", "").replace(".md", "")[:200], text))
            db.execute("INSERT INTO documents_trigram(rowid,title,content) VALUES(?,?,?)",
                       (row.lastrowid, filename.replace(".txt", "").replace(".md", "")[:200], text))
            db.execute("INSERT INTO kb_source_manifest VALUES(?,?,?,?,?,?,?,?,?,?)",
                       (path, kind, source_hash, indexed_hash, len(data), len(text), truncated, now, 1, "active"))
            manifests[path] = (source_hash, indexed_hash)
        db.execute("INSERT INTO documents_fts(documents_fts) VALUES('integrity-check')")
        db.execute("INSERT INTO documents_trigram(documents_trigram) VALUES('integrity-check')")
        db.commit()
        if db.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
            raise tx.TransactionError("FTS_INTEGRITY_FAILED")
        rows = db.execute("""SELECT file_path, source_sha256, indexed_sha256, content
            FROM documents JOIN documents_fts ON documents.id=documents_fts.rowid
            JOIN kb_source_manifest ON file_path=document_path""")
        checked = set()
        for path, source_hash, indexed_hash, text in rows:
            if (source_hash, indexed_hash) != manifests[path] or tx.digest(text.encode()) != indexed_hash:
                raise tx.TransactionError("FTS_HASH_MISMATCH")
            checked.add(path)
        if checked != manifests.keys() or any(
            db.execute(f"SELECT count(*) FROM {table}").fetchone()[0] != len(manifests)
            for table in ("documents", "documents_fts", "documents_trigram", "kb_source_manifest")
        ):
            raise tx.TransactionError("FTS_PATH_SET_MISMATCH")
    tx.reject_sidecars(target)
    state["fts_generation"] = generation
    state["fts_documents"] = len(manifests)
    for entry in state.get("parse_status", {}).values():
        rel = entry.get("raw_path")
        if not rel:
            continue
        entry.pop("generation_id", None)
        entry.pop("indexed_sha256", None)
        record = manifests.get(str(root / rel))
        if record and record[0] == entry.get("raw_sha256"):
            entry["generation_id"], entry["indexed_sha256"] = generation, record[1]
    return generation


def rebuild(root, old_state, state, overlay, staging):
    candidate_db = staging / "candidate.db"
    candidate_state = staging / "candidate.json"
    generation = build_candidate(root, candidate_db, state, overlay)
    tx.write_json(candidate_state, state)
    tx.publish(root, staging, overlay, candidate_db, candidate_state, old_state, state)
    print(f"FTS_BUILD_OK documents={state['fts_documents']} generation={generation}")


def bootstrap():
    """Create the first FTS generation after a restore when DB is absent."""
    with tx.locked(KB, write=True):
        if os.path.lexists(KB / tx.DATABASE):
            raise tx.TransactionError("FTS_ALREADY_EXISTS")
        with tx.secure_open(KB, tx.STATE) as stream:
            old_state = json.load(stream)
        visibility.validate_state(old_state)
        state = json.loads(json.dumps(old_state))
        with tempfile.TemporaryDirectory(prefix=".kb-stage-", dir=KB) as name:
            staging = Path(name)
            candidate_db = staging / "fts-restore.db"
            generation = build_candidate(KB, candidate_db, state, {})
            candidate_db.chmod(0o600)
            tx.write_json(KB / tx.STATE, state)
            os.replace(candidate_db, KB / tx.DATABASE)
            tx.fsync_dir(KB)
            try:
                tx.verify_pair(KB)
            except Exception:
                tx.write_json(KB / tx.STATE, old_state)
                (KB / tx.DATABASE).unlink(missing_ok=True)
                raise
    print(f"FTS_RESTORE_OK documents={state['fts_documents']} generation={generation}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bootstrap", action="store_true",
                        help="restore-only: create fts_index.db from raw files and .sync_state.json")
    args = parser.parse_args()
    try:
        if args.bootstrap:
            bootstrap()
            return 0
        with tx.locked(KB, write=True, allow_pending=True):
            tx.recover(KB)
            old = tx.verify_pair(KB)
            with tempfile.TemporaryDirectory(prefix=".kb-stage-", dir=KB) as name:
                rebuild(KB, old, old.copy(), {}, Path(name))
        return 0
    except (OSError, sqlite3.Error, ValueError, RuntimeError) as exc:
        print(f"FTS_BUILD_FAILED: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
