import hashlib
import json
import os
from pathlib import Path
import sys
import tempfile
import time
import unittest

KB = Path(__file__).resolve().parents[1] / "src" / "kb_service"
sys.path.insert(0, str(KB))
os.environ.setdefault("KB_ROOT", str(KB))
import sync  # noqa: E402


def version(rel, mtime=1.0, sha="a" * 64):
    return {"source_size": 1, "mtime_ns": int(mtime * 1_000_000_000),
            "source_mtime": mtime, "source_sha256": sha}


class SyncCompareTest(unittest.TestCase):
    def test_confirmed_tombstone_is_not_actionable_missing(self):
        old = {
            "files": {"old.md": 1.0, "live.md": 2.0},
            "parse_status": {},
            "tombstones": {"old.md": {"status": "confirmed_delete",
                                      "raw_target": "raw_text/old.md.txt"}},
        }
        versions = {"live.md": version("live.md", 2.0)}
        state, updates, summary = sync.compare(old, versions, {}, [], ())
        self.assertEqual(summary["deleted"], 0)
        self.assertEqual(summary["confirmed_missing"], 1)
        self.assertEqual(summary["confirmed_delete"], 1)
        self.assertEqual(updates, [])
        self.assertEqual(state["tombstones"]["old.md"]["status"], "confirmed_delete")

    def test_pending_missing_is_actionable(self):
        old = {"files": {"new.md": 1.0}, "parse_status": {}, "tombstones": {}}
        state, updates, summary = sync.compare(old, {}, {}, [], ())
        self.assertEqual(summary["deleted"], 1)
        self.assertEqual(summary["pending_delete"], 1)
        self.assertEqual(state["tombstones"]["new.md"]["status"], "pending_delete")

    def test_unloaded_icloud_placeholder_prevents_deletion(self):
        with tempfile.TemporaryDirectory() as td:
            source = Path(td)
            (source / ".a.pdf.icloud").write_text("", encoding="utf-8")
            old_cloud = sync.ICLOUD
            try:
                sync.ICLOUD = source
                versions, errors = sync.scan()
            finally:
                sync.ICLOUD = old_cloud
            self.assertEqual(versions, {})
            self.assertIn("SOURCE_FILE_NOT_DOWNLOADED", errors)

    def test_source_policy_excludes_configured_directory(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td) / "kb"
            source = Path(td) / "source"
            root.mkdir()
            (source / "keep").mkdir(parents=True)
            (source / "skip").mkdir()
            (source / "keep" / "a.txt").write_text("keep", encoding="utf-8")
            (source / "skip" / "b.txt").write_text("skip", encoding="utf-8")
            (root / ".source_policy.json").write_text(
                json.dumps({"exclude_dirs": ["skip"]}), encoding="utf-8")
            old_cloud, old_kb = sync.ICLOUD, sync.KB
            try:
                sync.ICLOUD, sync.KB = source, root
                versions, errors = sync.scan()
            finally:
                sync.ICLOUD, sync.KB = old_cloud, old_kb
            self.assertEqual(list(versions), ["keep/a.txt"])
            self.assertEqual(errors, [])

    def test_missing_source_root_reports_unavailable(self):
        with tempfile.TemporaryDirectory() as td:
            old_cloud = sync.ICLOUD
            try:
                sync.ICLOUD = Path(td) / "missing"
                versions, errors = sync.scan()
            finally:
                sync.ICLOUD = old_cloud
            self.assertEqual(versions, {})
            self.assertIn("ICLOUD_ROOT_UNAVAILABLE", errors)

    def test_restored_tombstone_is_marked_restored(self):
        old = {"files": {"x.md": 1.0}, "parse_status": {},
               "tombstones": {"x.md": {"status": "confirmed_delete",
                                       "raw_target": "raw_text/x.md.txt"}}}
        versions = {"x.md": version("x.md", 1.0)}
        state, updates, summary = sync.compare(old, versions, {}, [], ())
        self.assertEqual(state["tombstones"]["x.md"]["status"], "restored")
        self.assertEqual(summary["deleted"], 0)

    def test_historical_confirmed_tombstones_do_not_trigger_mass_missing(self):
        old = {
            "files": {f"old{i}.md": 1.0 for i in range(28)},
            "parse_status": {},
            "tombstones": {f"old{i}.md": {"status": "confirmed_delete",
                                          "raw_target": f"raw_text/old{i}.md.txt"}
                           for i in range(28)},
        }
        state, updates, summary = sync.compare(old, {}, {}, [], ())
        self.assertFalse(summary["mass_missing"])
        self.assertEqual(summary["deleted"], 0)
        self.assertEqual(summary["confirmed_missing"], 28)

    def test_backfill_requires_byte_identical_raw_source(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / "raw_text").mkdir()
            raw = root / "raw_text" / "a.txt.txt"
            raw.write_bytes(b"same-content")
            digest = hashlib.sha256(b"same-content").hexdigest()
            old_root = sync.KB
            try:
                sync.KB = root
                state = {"files": {"a.txt": 1.0}, "parse_status": {}, "tombstones": {}}
                versions = {"a.txt": version("a.txt", 1.0, digest)}
                n, mismatched, missing = sync._backfill_legacy_text(state, versions, [])
                self.assertEqual((n, mismatched, missing), (1, 0, 0))
                self.assertEqual(state["parse_status"]["a.txt"]["raw_sha256"], digest)
                self.assertEqual(state["parse_status"]["a.txt"]["parser_version"], "backfill-v1")

                raw.write_bytes(b"different")
                state2 = {"files": {"a.txt": 1.0}, "parse_status": {}, "tombstones": {}}
                n2, mismatched2, missing2 = sync._backfill_legacy_text(state2, versions, [])
                self.assertEqual((n2, mismatched2, missing2), (0, 1, 0))
                self.assertNotIn("a.txt", state2["parse_status"])
            finally:
                sync.KB = old_root


if __name__ == "__main__":
    unittest.main()
