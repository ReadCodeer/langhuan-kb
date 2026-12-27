#!/usr/bin/env python3
"""Fail-closed denylist, tombstone and scope policy."""
import contextlib
import json
import os
import sqlite3
from pathlib import Path

try:
    from . import kb_transaction as tx
except ImportError:
    import kb_transaction as tx

KB = Path(os.path.abspath(os.path.expanduser(os.environ.get("KB_ROOT") or os.environ.get("HERMES_KB_ROOT") or "~/knowledge")))
DENY_FILE = KB / ".kb_denylist.json"
STATE_FILE = KB / tx.STATE
DB_FILE = KB / tx.DATABASE
VALID_TOMBSTONE = {"active", "pending_delete", "confirmed_delete", "restored"}


def _relative(path):
    p = Path(path)
    if p.is_absolute():
        p = p.relative_to(KB)
    return tx.relative(p.as_posix())


def _safe(rel):
    current = KB
    for part in rel.split("/"):
        current /= part
        if current.is_symlink():
            return False
    return True


def _deny_paths():
    with tx.secure_open(DENY_FILE.parent, DENY_FILE.name) as stream:
        paths = json.load(stream)["paths"]
    if not isinstance(paths, list) or not paths:
        raise tx.TransactionError("INVALID_DENYLIST")
    return {tx.relative(item) for item in paths}


def available():
    try:
        _deny_paths()
        return True
    except (OSError, ValueError, TypeError, KeyError, sqlite3.Error, RuntimeError):
        return False


def validate_state(state):
    if (not isinstance(state, dict) or not isinstance(state.get("fts_generation"), str)
            or not state["fts_generation"] or not isinstance(state.get("tombstones"), dict)):
        raise tx.TransactionError("INVALID_STATE")
    for name in ("files", "parse_status"):
        if name in state and not isinstance(state[name], dict):
            raise tx.TransactionError("INVALID_STATE")
        for key, item in state.get(name, {}).items():
            tx.relative(key)
            if name == "parse_status":
                if not isinstance(item, dict):
                    raise tx.TransactionError("INVALID_PARSE_STATUS")
                if item.get("raw_path"):
                    tx.relative(item["raw_path"])
    for key, record in state["tombstones"].items():
        tx.relative(key)
        if not isinstance(record, dict) or record.get("status") not in VALID_TOMBSTONE:
            raise tx.TransactionError("INVALID_TOMBSTONE")
        raw = record.get("raw_target")
        if raw:
            _relative(raw)
        elif record["status"] == "confirmed_delete":
            raise tx.TransactionError("CONFIRMED_TOMBSTONE_RAW_MISSING")


def read_state():
    if os.path.lexists(KB / tx.JOURNAL):
        raise tx.TransactionError("KB_RECOVERY_REQUIRED")
    with tx.secure_open(STATE_FILE.parent, STATE_FILE.name) as stream:
        state = json.load(stream)
    validate_state(state)
    with contextlib.closing(tx.connect(DB_FILE)) as db:
        row = db.execute("SELECT value FROM kb_meta WHERE key='generation_id'").fetchone()
    if not row or row[0] != state["fts_generation"]:
        raise tx.TransactionError("GENERATION_MISMATCH")
    return state


def state_ok():
    try:
        read_state()
        return True
    except (OSError, ValueError, TypeError, sqlite3.Error, RuntimeError):
        return False


def matches_exclusion(rel, exclusions):
    return any(rel == path or rel.startswith(path + "/") for path in exclusions)


def exclusions(state):
    validate_state(state)
    paths = _deny_paths()
    paths.update(_relative(record["raw_path"])
                 for key, record in state.get("parse_status", {}).items()
                 if record.get("raw_path") and matches_exclusion(key, paths))
    for key, item in state["tombstones"].items():
        if item["status"] == "confirmed_delete":
            paths.add(key)
            paths.add(_relative(item["raw_target"]))
    return paths


def is_denied(path):
    try:
        return matches_exclusion(_relative(path), _deny_paths())
    except (OSError, ValueError, TypeError, KeyError, sqlite3.Error, RuntimeError):
        return True


def snapshot():
    """Return a read-only visibility snapshot for repeated path checks in one process."""
    return {"paths": _deny_paths(), "state": read_state()}


def status(path, scope="main", snapshot=None):
    try:
        if snapshot is None:
            paths = _deny_paths()
            state = read_state()
        else:
            paths = snapshot["paths"]
            state = snapshot["state"]
    except (OSError, ValueError, TypeError, KeyError, sqlite3.Error, RuntimeError):
        return "visibility_unavailable"
    try:
        rel = _relative(path)
    except (ValueError, TypeError, sqlite3.Error, RuntimeError):
        return "scope_restricted"
    if scope not in ("main", "corpus") or (scope == "corpus") != rel.startswith("kb_corpus/"):
        return "scope_restricted"
    if (any(part.startswith(".") for part in rel.split("/"))
            or not _safe(rel) or matches_exclusion(rel, paths)
            or any(record.get("raw_path") == rel and matches_exclusion(key, paths)
                   for key, record in state.get("parse_status", {}).items())):
        return "denied"
    statuses = {item["status"] for key, item in state["tombstones"].items()
                if key == rel or (item.get("raw_target") and _relative(item["raw_target"]) == rel)}
    for value in ("confirmed_delete", "pending_delete", "restored"):
        if value in statuses:
            return value
    return "active"


def visible(path, scope="main", snapshot=None):
    return status(path, scope, snapshot=snapshot) in {"active", "restored", "pending_delete"}


def filter_rows(rows, scope="main", key="path"):
    return [row for row in rows if visible(row.get(key) or row.get("key") or "", scope)]


def read_guard(function):
    def guarded(*args, **kwargs):
        try:
            with tx.locked(KB):
                if not available() or not state_ok():
                    raise tx.TransactionError("VISIBILITY_UNAVAILABLE")
                return function(*args, **kwargs)
        except (OSError, tx.TransactionError) as exc:
            raise SystemExit(f"KB_UNAVAILABLE: {exc}") from exc
    return guarded
