"""Durable publication and recovery for the Hermes knowledge base."""
import contextlib
import fcntl
import gzip
import hashlib
import json
import os
from pathlib import Path
import shutil
import sqlite3
import stat
import tempfile
import time
import uuid

DATABASE = "fts_index.db"
STATE = ".sync_state.json"
JOURNAL = ".kb_transaction"
PHASES = ("PREPARED", "RAW_PUBLISHED", "FTS_PUBLISHED", "STATE_COMMITTED", "VERIFIED")


class TransactionError(RuntimeError):
    pass


def relative(path):
    if (not isinstance(path, str) or not path or path.startswith("/")
            or any(part in ("", ".", "..") for part in path.split("/"))
            or "\x00" in path):
        raise TransactionError("UNSAFE_PATH")
    return path


def secure_open(root, rel):
    """Pin each directory component and refuse symlinks and non-regular files."""
    parts = relative(rel).split("/")
    directory_flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    fd = os.open(root, directory_flags)
    try:
        for part in parts[:-1]:
            child = os.open(part, directory_flags, dir_fd=fd)
            os.close(fd)
            fd = child
        handle = os.open(parts[-1], os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=fd)
        if not stat.S_ISREG(os.fstat(handle).st_mode):
            os.close(handle)
            raise TransactionError("NOT_REGULAR_FILE")
        return os.fdopen(handle, "rb")
    finally:
        os.close(fd)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def sha256(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def fingerprint(path):
    try:
        with secure_open(path.parent, path.name) as stream:
            return hashlib.file_digest(stream, "sha256").hexdigest()
    except FileNotFoundError:
        return None


def fsync_dir(path):
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def atomic_write(path, writer, mode=0o600):
    fd, tmp = tempfile.mkstemp(prefix=".kb-publish-", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as stream:
            os.fchmod(stream.fileno(), mode)
            writer(stream)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(tmp, path)
        fsync_dir(path.parent)
    finally:
        Path(tmp).unlink(missing_ok=True)


def write_json(path, payload):
    atomic_write(path, lambda stream: stream.write(
        json.dumps(payload, ensure_ascii=False, indent=2).encode()))


def copy_file(source, target, mode=0o600):
    with secure_open(source.parent, source.name) as stream:
        atomic_write(target, lambda out: shutil.copyfileobj(stream, out), mode)


@contextlib.contextmanager
def locked(root, *, write=False, allow_pending=False):
    flags = os.O_NOFOLLOW | (os.O_RDWR | os.O_CREAT if write else os.O_RDONLY)
    with os.fdopen(os.open(root / ".sync.lock", flags, 0o600), "rb") as handle:
        try:
            fcntl.flock(handle, (fcntl.LOCK_EX if write else fcntl.LOCK_SH) | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise TransactionError("KB_BUSY") from exc
        if not allow_pending and os.path.lexists(root / JOURNAL):
            raise TransactionError("KB_RECOVERY_REQUIRED")
        yield


def reject_sidecars(path):
    if any(os.path.lexists(str(path) + suffix) for suffix in ("-wal", "-shm", "-journal")):
        raise TransactionError("SQLITE_SIDECAR_PRESENT")


def connect(path):
    reject_sidecars(path)
    if path.is_symlink():
        raise TransactionError("UNSAFE_DATABASE_PATH")
    return sqlite3.connect(path.as_uri() + "?mode=ro&immutable=1", uri=True)


def verify_pair(root):
    with secure_open(root, STATE) as stream:
        state = json.load(stream)
    with contextlib.closing(connect(root / DATABASE)) as db:
        if db.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
            raise TransactionError("SQLITE_INTEGRITY_FAILED")
        row = db.execute("SELECT value FROM kb_meta WHERE key='generation_id'").fetchone()
        count = db.execute("SELECT count(*) FROM documents").fetchone()[0]
        if not row or row[0] != state.get("fts_generation") or count != state.get("fts_documents"):
            raise TransactionError("FTS_STATE_MISMATCH")
        db.execute("SELECT rowid FROM documents_fts WHERE documents_fts MATCH 'transactionprobe'").fetchall()
    return state


def _target(root, rel):
    target = root / relative(rel)
    if rel not in (DATABASE, STATE) and (
        len(Path(rel).parts) != 2 or Path(rel).parts[0] not in ("raw_text", "raw_word", "raw_pdf")
        or not rel.endswith(".txt")
    ):
        raise TransactionError("INVALID_TRANSACTION_TARGET")
    if target.parent.is_symlink() or not target.parent.is_dir():
        raise TransactionError("UNSAFE_TARGET_PARENT")
    return target


def _record(path, journal, phase):
    journal.update(phase=phase, updated_at=time.time())
    write_json(path / "journal.json", journal)


def _retire(root, journal):
    # Keep the completed descriptor and exact recovery materials local and private.
    archive = root / ".kb_transaction_history"
    archive.mkdir(mode=0o700, exist_ok=True)
    if archive.is_symlink():
        raise TransactionError("UNSAFE_RECOVERY_DIRECTORY")
    fsync_dir(root)
    destination = archive / (journal["id"] + "-" + journal["phase"])
    os.rename(root / JOURNAL, destination)
    fsync_dir(archive)
    fsync_dir(root)
    # The prior exact versions and journal suffice after durable retirement.
    for artifact in destination.iterdir():
        if artifact.name.startswith(("new-", "raw-", "candidate.")) or artifact.name == "sqlite-backup.db":
            with contextlib.suppress(OSError):
                artifact.unlink()
    # old-* 是 FTS 库与 state 的旧版本；压缩存放，避免备份链的未登记 SQLite 闸
    # 按文件头在 knowledge_base/.kb_transaction_history/ 下抓到裸库（2026-12-04 实锤）。
    for artifact in list(destination.iterdir()):
        if (artifact.name.startswith("old-") and artifact.is_file()
                and not artifact.is_symlink() and not artifact.name.endswith(".gz")):
            with contextlib.suppress(OSError):
                with open(artifact, "rb") as src, gzip.open(str(artifact) + ".gz", "wb", compresslevel=6) as dst:
                    shutil.copyfileobj(src, dst)
                os.chmod(str(artifact) + ".gz", 0o600)
                artifact.unlink()
    _prune_archive(archive)


ARCHIVE_RETAIN = 3


def _prune_archive(archive):
    """Keep only the newest completed transactions; older ones are recovery evidence, not live state."""
    completed = sorted(
        (path for path in archive.iterdir()
         if path.is_dir() and not path.is_symlink() and path.name.endswith("-VERIFIED")),
        key=lambda path: path.stat().st_mtime, reverse=True)
    for stale in completed[ARCHIVE_RETAIN:]:
        with contextlib.suppress(OSError):
            shutil.rmtree(stale)


def recover(root):
    path = root / JOURNAL
    if not os.path.lexists(path):
        return
    if path.is_symlink():
        raise TransactionError("UNSAFE_JOURNAL_PATH")
    reject_sidecars(root / DATABASE)
    with secure_open(path, "journal.json") as stream:
        journal = json.load(stream)
    if (journal["phase"] not in (*PHASES, "ROLLED_BACK")
            or uuid.UUID(journal["id"]).hex != journal["id"]):
        raise TransactionError("INVALID_TRANSACTION_JOURNAL")
    entries = journal["entries"]
    names = [entry["target"] for entry in entries]
    if len(set(names)) != len(names) or names[-2:] != [DATABASE, STATE]:
        raise TransactionError("INVALID_TRANSACTION_ENTRIES")
    actual = []
    for index, entry in enumerate(entries):
        target = _target(root, entry["target"])
        current = fingerprint(target)
        if current not in (entry["old"], entry["new"]):
            raise TransactionError("UNRECOGNIZED_LIVE_FINGERPRINT")
        if entry["old"] is not None and fingerprint(path / f"old-{index}") != entry["old"]:
            raise TransactionError("INVALID_RECOVERY_BACKUP")
        if fingerprint(path / f"new-{index}") != entry["new"] or entry["new"] is None:
            raise TransactionError("INVALID_RECOVERY_CANDIDATE")
        actual.append(current)
    if (journal["phase"] in ("STATE_COMMITTED", "VERIFIED")
            and actual == [entry["new"] for entry in entries]):
        if verify_pair(root)["fts_generation"] != journal["new_generation"]:
            raise TransactionError("INVALID_RECOVERY_GENERATION")
        _record(path, journal, "VERIFIED")
    else:
        for index, entry in reversed(list(enumerate(entries))):
            target = _target(root, entry["target"])
            if actual[index] == entry["old"]:
                continue
            if entry["old"] is None:
                target.unlink()
                fsync_dir(target.parent)
            else:
                copy_file(path / f"old-{index}", target, entry["old_mode"])
        if verify_pair(root)["fts_generation"] != journal["old_generation"]:
            raise TransactionError("INVALID_ROLLBACK_GENERATION")
        for entry in entries:
            if fingerprint(_target(root, entry["target"])) != entry["old"]:
                raise TransactionError("ROLLBACK_HASH_MISMATCH")
        _record(path, journal, "ROLLED_BACK")
    _retire(root, journal)


def publish(root, staging, changes, candidate_db, candidate_state, old_state, new_state):
    """Caller holds the writer lock and completed candidate verification."""
    reject_sidecars(root / DATABASE)
    token = uuid.uuid4().hex
    path = root / JOURNAL
    entries = []
    for index, (rel, candidate) in enumerate(
        [*changes.items(), (DATABASE, candidate_db), (STATE, candidate_state)]
    ):
        target = _target(root, rel)
        old = fingerprint(target)
        mode = stat.S_IMODE(target.stat().st_mode) if old is not None else 0o600
        if old is not None:
            copy_file(target, staging / f"old-{index}", mode=0o600)
        copy_file(candidate, staging / f"new-{index}")
        if fingerprint(staging / f"old-{index}") != old:
            raise TransactionError("LIVE_CHANGED_DURING_BACKUP")
        entries.append({"target": rel, "old": old, "new": sha256(staging / f"new-{index}"),
                        "old_mode": mode})
    # A native SQLite backup also validates that the prior DB is restorable.
    with contextlib.closing(connect(root / DATABASE)) as old_db:
        backup = staging / "sqlite-backup.db"
        with contextlib.closing(sqlite3.connect(backup)) as saved:
            old_db.backup(saved)
            if saved.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
                raise TransactionError("SQLITE_BACKUP_FAILED")
        backup.chmod(0o600)
        with backup.open("rb") as stream:
            os.fsync(stream.fileno())
    journal = {"id": token, "entries": entries, "created_at": time.time(),
               "old_generation": old_state["fts_generation"],
               "new_generation": new_state["fts_generation"]}
    _record(staging, journal, "PREPARED")
    os.rename(staging, path)
    fsync_dir(root)
    try:
        if not changes:
            _record(path, journal, "RAW_PUBLISHED")
        for index, entry in enumerate(entries):
            target = _target(root, entry["target"])
            if fingerprint(target) != entry["old"]:
                raise TransactionError("LIVE_CHANGED_BEFORE_PUBLISH")
            if target.name == DATABASE:
                reject_sidecars(target)
            copy_file(path / f"new-{index}", target, entry["old_mode"])
            if index == len(entries) - 3:
                _record(path, journal, "RAW_PUBLISHED")
            elif target.name == DATABASE:
                _record(path, journal, "FTS_PUBLISHED")
            elif target.name == STATE:
                _record(path, journal, "STATE_COMMITTED")
        recover(root)
    except Exception:
        recover(root)
        raise
