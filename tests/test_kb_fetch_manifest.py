import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SERVICE = Path(__file__).resolve().parents[1] / "src" / "kb_service"
FETCH = SERVICE / "kb_fetch.py"


class FetchManifestPathTest(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.root = Path(self.td.name)
        (self.root / "raw_text").mkdir()
        (self.root / "raw_text" / "a.txt").write_text("hello\nworld\n", encoding="utf-8")
        (self.root / ".kb_denylist.json").write_text(
            json.dumps({"version": 1, "paths": ["raw_text/denied.txt"]}), encoding="utf-8")
        (self.root / ".sync.lock").write_bytes(b"")
        (self.root / ".sync_state.json").write_text(json.dumps({
            "files": {}, "parse_status": {}, "tombstones": {},
            "fts_generation": "gen-test", "fts_documents": 1,
        }), encoding="utf-8")
        db_path = self.root / "fts_index.db"
        with sqlite3.connect(db_path) as db:
            db.execute("CREATE TABLE kb_meta (key TEXT PRIMARY KEY, value TEXT)")
            db.execute("INSERT INTO kb_meta VALUES ('generation_id', 'gen-test')")
            db.execute("CREATE TABLE kb_source_manifest (document_path TEXT PRIMARY KEY, active INTEGER)")
        self.db_path = db_path
        self.set_manifest_path(str(self.root / "raw_text" / "a.txt"))

    def tearDown(self):
        self.td.cleanup()

    def set_manifest_path(self, path):
        with sqlite3.connect(self.db_path) as db:
            db.execute("DELETE FROM kb_source_manifest")
            db.execute("INSERT INTO kb_source_manifest VALUES (?, 1)", (path,))

    def run_fetch(self):
        env = os.environ.copy()
        env["KB_ROOT"] = str(self.root)
        env["HERMES_KB_ROOT"] = str(self.root)
        env["KB_SOURCE"] = str(self.root)
        env["HERMES_KB_SOURCE"] = str(self.root)
        return subprocess.run(
            [sys.executable, str(FETCH), "--path", "raw_text/a.txt",
             "--line-start", "1", "--line-end", "1", "--json"],
            env=env, capture_output=True, text=True, timeout=30,
        )

    def test_manifest_path_under_current_root_succeeds(self):
        p = self.run_fetch()
        self.assertEqual(p.returncode, 0, p.stderr or p.stdout)
        self.assertEqual(json.loads(p.stdout)["locator_verified"], True)

    def test_manifest_path_from_old_root_is_rejected(self):
        self.set_manifest_path("/tmp/old-kb/raw_text/a.txt")
        p = self.run_fetch()
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("DOCUMENT_NOT_PUBLISHED", p.stderr + p.stdout)


if __name__ == "__main__":
    unittest.main()
