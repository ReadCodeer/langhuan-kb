import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest

SERVICE = Path(__file__).resolve().parents[1] / "src" / "kb_service"
QUERY = SERVICE / "query.py"


class QueryPolicyFailClosedTest(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.root = Path(self.td.name)
        (self.root / "raw_text").mkdir()
        (self.root / "raw_text" / "a.txt").write_text("示例内容\n", encoding="utf-8")
        (self.root / ".kb_denylist.json").write_text(
            json.dumps({"version": 1, "paths": ["raw_text/denied.txt"]}), encoding="utf-8")
        (self.root / ".sync.lock").write_bytes(b"")
        (self.root / ".sync_state.json").write_text(json.dumps({
            "files": {}, "parse_status": {}, "tombstones": {},
            "fts_generation": "gen-test", "fts_documents": 1,
        }), encoding="utf-8")
        with sqlite3.connect(self.root / "fts_index.db") as db:
            db.execute("CREATE TABLE kb_meta (key TEXT PRIMARY KEY, value TEXT)")
            db.execute("INSERT INTO kb_meta VALUES ('generation_id', 'gen-test')")

    def tearDown(self):
        self.td.cleanup()

    def run_query(self):
        env = {**os.environ, "KB_ROOT": str(self.root),
               "HERMES_KB_ROOT": str(self.root), "PYTHONPATH": str(SERVICE)}
        return subprocess.run(
            [sys.executable, str(QUERY), "--json", "--grep", "示例"],
            env=env, capture_output=True, text=True, timeout=60)

    def test_invalid_classification_json_fails_closed(self):
        (self.root / ".classification.json").write_text("{bad json", encoding="utf-8")
        p = self.run_query()
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("CLASSIFICATION_POLICY_INVALID", p.stderr + p.stdout)

    def test_invalid_classification_shape_fails_closed(self):
        (self.root / ".classification.json").write_text(
            json.dumps({"dirs": ["../outside"]}), encoding="utf-8")
        p = self.run_query()
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("CLASSIFICATION_POLICY_INVALID", p.stderr + p.stdout)

    def test_symlinked_classification_policy_fails_closed(self):
        target = self.root / "policy.json"
        target.write_text(json.dumps({"dirs": ["raw_text"]}), encoding="utf-8")
        (self.root / ".classification.json").symlink_to(target.name)
        p = self.run_query()
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("CLASSIFICATION_POLICY_INVALID", p.stderr + p.stdout)


if __name__ == "__main__":
    unittest.main()
