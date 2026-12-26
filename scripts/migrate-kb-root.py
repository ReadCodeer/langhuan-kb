#!/usr/bin/env python3
"""Preview or apply KB_ROOT absolute-path migration in fts_index.db."""
import argparse
import json
import os
from pathlib import Path
import sqlite3
import sys

TABLES = (
    ("kb_source_manifest", "document_path"),
    ("documents", "file_path"),
)


def normalize_root(value):
    root = os.path.abspath(os.path.expanduser(value)).rstrip(os.sep)
    if not root or root == os.sep:
        raise ValueError("root must not be filesystem root")
    return root


def matching_count(db, table, column, old_root):
    query = f"SELECT COUNT(*) FROM {table} WHERE {column}=? OR {column} LIKE ?"
    return db.execute(query, (old_root, old_root + os.sep + "%")).fetchone()[0]


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--db", default=os.path.join(
        os.path.expanduser(os.environ.get("KB_ROOT") or "~/knowledge"), "fts_index.db"))
    ap.add_argument("--old-root", required=True)
    ap.add_argument("--new-root", required=True)
    ap.add_argument("--apply", action="store_true", help="write changes; default is preview")
    args = ap.parse_args()

    try:
        old_root = normalize_root(args.old_root)
        new_root = normalize_root(args.new_root)
    except ValueError as exc:
        print(f"MIGRATE_FAILED: {exc}", file=sys.stderr)
        return 2
    if old_root == new_root:
        print("MIGRATE_FAILED: old and new roots are identical", file=sys.stderr)
        return 2
    db_path = Path(os.path.abspath(os.path.expanduser(args.db)))
    if not db_path.is_file():
        print(f"MIGRATE_FAILED: database not found: {db_path}", file=sys.stderr)
        return 2

    if args.apply:
        conn = sqlite3.connect(db_path)
    else:
        conn = sqlite3.connect(db_path.as_uri() + "?mode=ro", uri=True)
    try:
        counts = {}
        for table, column in TABLES:
            try:
                counts[f"{table}.{column}"] = matching_count(conn, table, column, old_root)
            except sqlite3.Error as exc:
                print(f"MIGRATE_FAILED: {table}.{column}: {exc}", file=sys.stderr)
                return 2
        result = {
            "db": str(db_path),
            "old_root": old_root,
            "new_root": new_root,
            "apply": bool(args.apply),
            "matching": counts,
        }
        if not args.apply:
            print(json.dumps(result, ensure_ascii=False, indent=2))
            return 0

        backup = db_path.with_name(db_path.name + ".bak_migrate_root")
        if not backup.exists():
            import shutil
            shutil.copy2(db_path, backup)
        with conn:
            for table, column in TABLES:
                query = (f"UPDATE {table} SET {column}=? || substr({column}, ?) "
                         f"WHERE {column}=? OR {column} LIKE ?")
                old_len = len(old_root)
                conn.execute(query, (new_root, old_len + 1, old_root,
                                     old_root + os.sep + "%"))
        remaining = {f"{table}.{column}": matching_count(conn, table, column, old_root)
                     for table, column in TABLES}
        result["remaining"] = remaining
        result["backup"] = str(backup)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0 if not any(remaining.values()) else 1
    finally:
        conn.close()


if __name__ == "__main__":
    raise SystemExit(main())
