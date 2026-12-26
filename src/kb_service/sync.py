#!/usr/bin/env python3
"""Detect iCloud changes and publish raw, FTS and state as one transaction."""
import argparse
from copy import deepcopy
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import sys
import tempfile
import threading
import time
import unicodedata

try:
    from . import build_fts_index as fts
except ImportError:
    import build_fts_index as fts
try:
    from . import kb_transaction as tx
except ImportError:
    import kb_transaction as tx
try:
    from . import kb_visibility as visibility
except ImportError:
    import kb_visibility as visibility

KB = visibility.KB
ICLOUD = Path(os.path.abspath(os.path.expanduser(os.environ.get("KB_SOURCE") or os.environ.get("HERMES_KB_SOURCE") or "~/knowledge-source")))
TYPES = {suffix: "raw_text" for suffix in (".txt", ".sql", ".csv", ".xml", ".md")}
TYPES.update({".pdf": "raw_pdf", ".docx": "raw_word"})
RETRY = ".sync_retry.json"
DELETE_INTERVAL = 3600
SOURCE_POLICY = ".source_policy.json"
DEFAULT_EXCLUDE_DIRS = {".DocumentRevisions"}


def _source_exclude_dirs():
    excluded = set(DEFAULT_EXCLUDE_DIRS)
    policy = KB / SOURCE_POLICY
    if os.path.lexists(policy):
        with tx.secure_open(KB, SOURCE_POLICY) as stream:
            data = json.load(stream)
        values = data.get("exclude_dirs", []) if isinstance(data, dict) else None
        if (not isinstance(values, list)
                or any(not isinstance(item, str) or not item or "/" in item or "\\" in item
                       for item in values)):
            raise tx.TransactionError("INVALID_SOURCE_POLICY")
        excluded.update(values)
    return excluded


def raw_path(rel):
    return f"{TYPES[Path(rel).suffix.lower()]}/{rel.replace('/', '_').replace(' ', '_')}.txt"


def source_version(rel, capture=False):
    with tx.secure_open(ICLOUD, rel) as stream:
        before = os.fstat(stream.fileno())
        data = stream.read() if capture else None
        digest = tx.digest(data) if capture else hashlib.file_digest(stream, "sha256").hexdigest()
        after = os.fstat(stream.fileno())
    with tx.secure_open(ICLOUD, rel) as stream:
        current = os.fstat(stream.fileno())
    def identity(st):
        return st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns
    if identity(before) != identity(after) or identity(after) != identity(current):
        raise tx.TransactionError("SOURCE_CHANGED_DURING_READ")
    return {"source_size": before.st_size, "mtime_ns": before.st_mtime_ns, "source_mtime": before.st_mtime,
            "source_sha256": digest}, data


def scan(timeout=240):
    result = {}

    def walk():
        versions, errors = {}, []
        def inaccessible(_error):
            errors.append("SOURCE_TRAVERSAL_FAILED")
        try:
            if ICLOUD.is_symlink() or not ICLOUD.is_dir():
                raise tx.TransactionError("ICLOUD_ROOT_UNAVAILABLE")
            excluded = _source_exclude_dirs()
            for directory, dirs, names in os.walk(ICLOUD, onerror=inaccessible):
                dirs[:] = [d for d in dirs if d not in excluded]
                if any((Path(directory) / d).is_symlink() for d in dirs):
                    errors.append("SOURCE_DIRECTORY_SYMLINK")
                dirs[:] = [d for d in dirs if not (Path(directory) / d).is_symlink()]
                for name in names:
                    if name.endswith(".icloud"):
                        errors.append("SOURCE_FILE_NOT_DOWNLOADED")
                        continue
                    path = Path(directory) / name
                    if path.suffix.lower() in TYPES:
                        rel = path.relative_to(ICLOUD).as_posix()
                        try:
                            versions[rel] = source_version(rel)[0]
                        except (OSError, tx.TransactionError):
                            errors.append("SOURCE_UNREADABLE")
        except (OSError, tx.TransactionError) as exc:
            errors.append(str(exc))
        result.update(versions=versions, errors=errors)

    worker = threading.Thread(target=walk, daemon=True)
    worker.start()
    worker.join(timeout)
    if worker.is_alive():
        return {}, ["SOURCE_SCAN_TIMEOUT"]
    return result["versions"], result["errors"]


def pending():
    path = KB / RETRY
    if not os.path.lexists(path):
        return {}
    with tx.secure_open(KB, RETRY) as stream:
        result = json.load(stream)
    if not isinstance(result, dict):
        raise tx.TransactionError("INVALID_RETRY_STATE")
    return result


def compare(old, versions, retry, errors, reconcile=()):
    state = deepcopy(old)
    files = state.setdefault("files", {})
    parsed = state.setdefault("parse_status", {})
    tombstones = state["tombstones"]
    paths = {}
    for rel in files.keys() | versions.keys():
        if Path(rel).suffix.lower() not in TYPES:
            continue
        raw = raw_path(rel)
        collision_key = unicodedata.normalize("NFC", raw).casefold()
        if collision_key in paths and paths[collision_key] != rel:
            raise tx.TransactionError("SOURCE_MAPPING_COLLISION")
        paths[collision_key] = rel
    new = sorted(versions.keys() - files.keys())
    modified = []
    for rel in sorted(versions.keys() & files.keys()):
        entry = parsed.get(rel, {})
        version = versions[rel]
        version_changed = (any(entry.get(k) != v for k, v in version.items())
                           if entry.get("source_sha256") else
                           files[rel] != version["source_mtime"])
        if rel in retry or rel in reconcile or entry.get("parse_status") == "retry_pending" or version_changed:
            modified.append(rel)
    for rel in versions:
        if rel in tombstones:
            tombstones[rel]["status"] = "restored"
    missing = sorted(rel for rel in files.keys() - versions.keys() if Path(rel).suffix.lower() in TYPES)
    # A confirmed_delete is historical state, not an unresolved source gap.
    # Keep it out of the actionable count and mass-missing guard so old
    # tombstones cannot eventually block all future syncs.
    actionable_missing = [rel for rel in missing
                          if tombstones.get(rel, {}).get("status") != "confirmed_delete"]
    mass_missing = len(actionable_missing) >= 10 and len(actionable_missing) * 5 >= len(files)
    if not errors and not mass_missing:
        now = time.time()
        for rel in missing:
            entry = tombstones.get(rel)
            if not entry or entry["status"] in ("active", "restored"):
                tombstones[rel] = {"status": "pending_delete", "seen": 1, "first_seen": now,
                                   "last_seen": now, "source_path": rel, "raw_target": raw_path(rel)}
            elif entry["status"] == "pending_delete" and now - entry.get(
                "last_seen", entry.get("first_seen", now)
            ) >= DELETE_INTERVAL:
                entry.update(seen=2, last_seen=now, status="confirmed_delete")
    summary = {"new": len(new), "modified": len(modified), "deleted": len(actionable_missing),
               "confirmed_missing": sum(1 for rel in missing
                                        if tombstones.get(rel, {}).get("status") == "confirmed_delete"),
               "pending_delete": sum(t["status"] == "pending_delete" for t in tombstones.values()),
               "confirmed_delete": sum(t["status"] == "confirmed_delete" for t in tombstones.values()),
               "parse_failed": len(retry), "inaccessible": len(errors),
               "scan_incomplete": bool(errors), "mass_missing": mass_missing,
               "total": len(new) + len(modified)}
    return state, new + modified, summary


def _backfill_legacy_text(state, versions, updates):
    """Bind hash metadata for legacy text rows whose raw copy matches source.

    V2 migrated only files changed after 2026-12-04.  Older rows still compare
    by mtime and report ``source_sha256`` missing.  For non-PDF/DOCX sources the
    raw file is a byte-for-byte copy, so a matching hash is safe to bind without
    re-extracting content.  PDF/DOCX stay on the explicit reconcile path.
    """
    parsed = state.setdefault("parse_status", {})
    update_set = set(updates)
    backfilled = mismatched = missing_raw = 0
    for rel in sorted(state.get("files", {})):
        if rel in update_set or Path(rel).suffix.lower() in {".pdf", ".docx"}:
            continue
        if parsed.get(rel, {}).get("source_sha256"):
            continue
        existing = parsed.get(rel)
        if existing and existing.get("parse_status") != "success":
            continue
        version = versions.get(rel)
        if not version:
            continue
        target = raw_path(rel)
        try:
            with tx.secure_open(KB, target) as stream:
                raw_digest = hashlib.file_digest(stream, "sha256").hexdigest()
        except (OSError, tx.TransactionError):
            missing_raw += 1
            continue
        if raw_digest != version["source_sha256"]:
            mismatched += 1
            continue
        now = time.time()
        parsed[rel] = {
            **version,
            "source_id": tx.digest(rel.encode()),
            "source_path": rel,
            "raw_path": target,
            "raw_sha256": raw_digest,
            "parse_status": "success",
            "parser_version": "backfill-v1",
            "last_attempt_at": now,
            "last_success_at": now,
        }
        backfilled += 1
    return backfilled, mismatched, missing_raw


def extract(rel, data):
    suffix = Path(rel).suffix.lower()
    if suffix not in {".pdf", ".docx"}:
        return data
    try:
        from . import pdf_docx_locator as locator
    except ImportError:
        import pdf_docx_locator as locator
    try:
        body = locator.parse(suffix, "extract", data)
    except (ImportError, tx.TransactionError):
        raise
    except Exception as exc:
        raise tx.TransactionError("PARSER_ERROR") from exc
    return f"来源: {Path(rel).name}\n\n{body}".encode()


def init_kb():
    """Create a new KB_ROOT and an empty generation ready for the first sync."""
    if KB.exists() and (not KB.is_dir() or any(KB.iterdir())):
        raise tx.TransactionError("KB_NOT_EMPTY")
    KB.mkdir(parents=True, exist_ok=True)
    for directory in ("raw_text", "raw_pdf", "raw_word", "kb_corpus"):
        (KB / directory).mkdir(exist_ok=True)
    denylist = KB / ".kb_denylist.json"
    if not os.path.lexists(denylist):
        tx.write_json(denylist, {"version": 1, "paths": ["raw_text/.kb-denied"]})
    state = {"files": {}, "parse_status": {}, "tombstones": {},
             "fts_generation": "gen-init", "fts_documents": 0}
    tx.write_json(KB / tx.STATE, state)
    fts.create_empty_database(KB / tx.DATABASE, state["fts_generation"])


def sync(args):
    checking = args.check or args.check_json
    with tx.locked(KB, write=not checking, allow_pending=not checking):
        return _sync_locked(args, checking)


def _sync_locked(args, checking=False):
    if args.recover_only:
        tx.recover(KB)
        tx.verify_pair(KB)
        return 0
    if not checking:
        tx.recover(KB)
    old = visibility.read_state() if checking else tx.verify_pair(KB)
    visibility.validate_state(old)
    if not visibility.available():
        raise tx.TransactionError("VISIBILITY_UNAVAILABLE")
    retry = pending()
    versions, errors = scan()
    if set(args.reconcile_source) - versions.keys():
        raise tx.TransactionError("RECONCILE_SOURCE_UNAVAILABLE")
    state, updates, summary = compare(old, versions, retry, errors, args.reconcile_source)
    print(json.dumps(summary, ensure_ascii=False))
    if summary["scan_incomplete"] or summary["mass_missing"]:
        return 2
    if checking:
        return 0
    backfilled, mismatched, missing_raw = _backfill_legacy_text(state, versions, updates)
    if backfilled or mismatched or missing_raw:
        print(json.dumps({"backfilled": backfilled, "legacy_hash_mismatch": mismatched,
                          "legacy_missing_raw": missing_raw}, ensure_ascii=False))
    failed = {}
    with tempfile.TemporaryDirectory(prefix=".kb-stage-", dir=KB) as name:
        staging = Path(name)
        overlay = {}
        for index, rel in enumerate(updates):
            try:
                version, data = source_version(rel, capture=True)
                if version != versions[rel]:
                    raise tx.TransactionError("SOURCE_CHANGED_DURING_SCAN")
                raw = extract(rel, data)
                if not raw.strip():
                    raise tx.TransactionError("EMPTY_DOCUMENT")
                if version != source_version(rel)[0]:
                    raise tx.TransactionError("SOURCE_CHANGED_DURING_PARSE")
                target = raw_path(rel)
                tx._target(KB, target)
                candidate = staging / f"raw-{index}"
                tx.atomic_write(candidate, lambda stream: stream.write(raw))
                overlay[target] = candidate
                now = time.time()
                state["files"][rel] = version["source_mtime"]
                state["parse_status"][rel] = {
                    **version, "source_id": tx.digest(rel.encode()), "source_path": rel,
                    "raw_path": target, "raw_sha256": tx.digest(raw),
                    "parse_status": "success", "parser_version": "v3",
                    "last_attempt_at": now, "last_success_at": now,
                }
            except (OSError, ImportError, tx.TransactionError) as exc:
                code = str(exc) if isinstance(exc, tx.TransactionError) else type(exc).__name__
                failed[rel] = {"parse_status": "retry_pending", "error_code": code,
                               "last_attempt_at": time.time()}
                print(f"SYNC_PARSE_FAILED {code}", file=sys.stderr)
        if failed:
            tx.write_json(KB / RETRY, {**retry, **failed})
            return 1
        state["last_sync"] = time.time()
        fts.rebuild(KB, old, state, overlay, staging)
    if retry:
        tx.write_json(KB / RETRY, {})
    return 0

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--check", action="store_true")
    modes.add_argument("--check-json", action="store_true")
    modes.add_argument("--list", action="store_true", help="show changes and synchronize")
    modes.add_argument("--recover-only", action="store_true")
    modes.add_argument("--init", action="store_true", help="initialize an empty KB_ROOT, then sync")
    parser.add_argument("--reconcile-source", action="append", default=[], metavar="RELATIVE_PATH",
                        help="re-extract this registered source and bind it to the new FTS generation")
    try:
        args = parser.parse_args()
        if args.init:
            init_kb()
        return sync(args)
    except (OSError, sqlite3.Error, ValueError, RuntimeError) as exc:
        print(f"SYNC_FAILED: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
