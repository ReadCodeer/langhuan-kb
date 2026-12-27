import json
import os
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

SERVICE = Path(__file__).resolve().parents[1] / "src" / "kb_service"
sys.path.insert(0, str(SERVICE))
import kb_search  # noqa: E402
import kb_visibility  # noqa: E402


class SemanticZvecStateTest(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.root = Path(self.td.name)
        (self.root / "raw_text").mkdir()
        (self.root / "kb_corpus").mkdir()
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

    def run_semantic(self, state):
        (self.root / ".zvec_state.json").write_text(json.dumps(state), encoding="utf-8")
        with mock.patch.object(kb_search, "KB", str(self.root)), \
                mock.patch.object(kb_search, "CORPUS", str(self.root / "kb_corpus")), \
                mock.patch.object(kb_visibility, "KB", self.root), \
                mock.patch.object(kb_visibility, "STATE_FILE", self.root / ".sync_state.json"), \
                mock.patch.object(kb_visibility, "DB_FILE", self.root / "fts_index.db"), \
                mock.patch.object(kb_visibility, "DENY_FILE", self.root / ".kb_denylist.json"):
            return kb_search._semantic("示例", "main", 1)

    def test_rebuilding_state_fails_closed(self):
        _, err = self.run_semantic({"status": "rebuilding", "generation_id": "gen-test"})
        self.assertIn("ZVEC_REBUILDING", err)

    def test_policy_version_mismatch_fails_closed(self):
        _, err = self.run_semantic({
            "status": "ready", "generation_id": "gen-test",
            "policy_version": "wrong-policy",
        })
        self.assertIn("ZVEC_POLICY_STALE", err)


if __name__ == "__main__":
    unittest.main()
