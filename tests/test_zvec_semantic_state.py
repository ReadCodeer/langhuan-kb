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
import kb_zvec_policy  # noqa: E402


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

    def test_structured_projection_returns_fetchable_path_with_source_provenance(self):
        (self.root / "structured_text").mkdir()
        (self.root / "flowable-models").mkdir()
        (self.root / "flowable-models" / "PA99.xml").write_text("<process/>", encoding="utf-8")
        projection = self.root / "structured_text" / "projection.md"
        projection.write_text(
            "---\ntitle: Structured asset PA99.xml\n"
            "source_path: flowable-models/PA99.xml\nsource_type: structured\n---\n\nbody\n",
            encoding="utf-8",
        )
        (self.root / "structured_projection_manifest.json").write_text(json.dumps([
            {"source_path": "flowable-models/PA99.xml",
             "projection": "structured_text/projection.md",
             "type": ".xml", "chars": 1},
        ]), encoding="utf-8")
        zg_result = mock.Mock(
            returncode=0,
            stdout="#1 matchedBy=vector structured_text/projection.md:1-2\n",
            stderr="",
        )
        with mock.patch.object(kb_search, "KB", str(self.root)), \
                mock.patch.object(kb_search, "CORPUS", str(self.root / "kb_corpus")), \
                mock.patch.object(kb_search, "_PROJECTION_MAP", None), \
                mock.patch.object(kb_search, "_PROJECTION_MAP_PATH", None), \
                mock.patch.object(kb_search, "_run", return_value=zg_result), \
                mock.patch.object(kb_visibility, "KB", self.root), \
                mock.patch.object(kb_visibility, "STATE_FILE", self.root / ".sync_state.json"), \
                mock.patch.object(kb_visibility, "DB_FILE", self.root / "fts_index.db"), \
                mock.patch.object(kb_visibility, "DENY_FILE", self.root / ".kb_denylist.json"):
            policy = kb_zvec_policy.get_policy(self.root)
            (self.root / ".zvec_state.json").write_text(json.dumps({
                "status": "ready", "generation_id": "gen-test",
                "policy_version": policy["policy_version"],
            }), encoding="utf-8")
            rows, err = kb_search._semantic("PA99", "main", 5)
        self.assertIsNone(err)
        self.assertEqual(len(rows), 1)
        row = rows[0]
        self.assertEqual(row["path"], str(projection))
        self.assertEqual(row["projection"], "structured_text/projection.md")
        self.assertEqual(row["source_path"], "flowable-models/PA99.xml")
        self.assertEqual(row["filename"], "PA99.xml")
        self.assertEqual(row["source_type"], "structured")


if __name__ == "__main__":
    unittest.main()
