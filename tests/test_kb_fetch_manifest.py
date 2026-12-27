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
SYNC = SERVICE / "sync.py"


class FetchManifestPathTest(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.root = Path(self.td.name) / "kb"
        self.source = Path(self.td.name) / "source"
        self.source.mkdir()
        (self.source / "a.txt").write_text("hello\nworld\n", encoding="utf-8")
        env = {**os.environ, "KB_ROOT": str(self.root), "KB_SOURCE": str(self.source)}
        p = subprocess.run([sys.executable, str(SYNC), "--init"], env=env,
                           capture_output=True, text=True, timeout=120)
        if p.returncode:
            raise AssertionError(p.stderr or p.stdout)
        self.db_path = self.root / "fts_index.db"

    def tearDown(self):
        self.td.cleanup()

    def set_manifest_path(self, path):
        with sqlite3.connect(self.db_path) as db:
            db.execute("UPDATE kb_source_manifest SET document_path=?", (path,))

    def run_fetch(self):
        env = os.environ.copy()
        env["KB_ROOT"] = str(self.root)
        env["HERMES_KB_ROOT"] = str(self.root)
        env["KB_SOURCE"] = str(self.source)
        env["HERMES_KB_SOURCE"] = str(self.source)
        return subprocess.run(
            [sys.executable, str(FETCH), "--path", "raw_text/a.txt.txt",
             "--line-start", "1", "--line-end", "1", "--json"],
            env=env, capture_output=True, text=True, timeout=30,
        )

    def test_manifest_path_under_current_root_succeeds(self):
        p = self.run_fetch()
        self.assertEqual(p.returncode, 0, p.stderr or p.stdout)
        data = json.loads(p.stdout)
        self.assertTrue(data["locator_verified"])
        self.assertTrue(data["source_verified"])

    def test_manifest_path_from_old_root_is_rejected(self):
        self.set_manifest_path("/tmp/old-kb/raw_text/a.txt.txt")
        p = self.run_fetch()
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("DOCUMENT_NOT_PUBLISHED", p.stderr + p.stdout)

    def test_tampered_raw_text_is_rejected(self):
        (self.root / "raw_text" / "a.txt.txt").write_text("tampered\n", encoding="utf-8")
        p = self.run_fetch()
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("STALE_CONTENT", p.stderr + p.stdout)

    def test_tampered_source_text_is_rejected(self):
        (self.source / "a.txt").write_text("source changed\n", encoding="utf-8")
        p = self.run_fetch()
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("STALE_CONTENT", p.stderr + p.stdout)


if __name__ == "__main__":
    unittest.main()
