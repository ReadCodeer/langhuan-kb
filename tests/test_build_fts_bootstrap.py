import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

KB = Path(__file__).resolve().parents[1] / "src" / "kb_service"
BUILD = KB / "build_fts_index.py"


class BuildFtsBootstrapTest(unittest.TestCase):
    def test_bootstrap_rebuilds_missing_fts_from_raw_and_state(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / "raw_text").mkdir()
            (root / "raw_text" / "a.txt").write_text("bootstrap text", encoding="utf-8")
            (root / ".kb_denylist.json").write_text(
                json.dumps({"version": 1, "paths": ["raw_text/denied.txt"]}), encoding="utf-8")
            (root / ".sync_state.json").write_text(json.dumps({
                "files": {}, "parse_status": {}, "tombstones": {},
                "fts_generation": "gen-old", "fts_documents": 0,
            }), encoding="utf-8")
            env = {**os.environ, "KB_ROOT": str(root), "HERMES_KB_ROOT": str(root)}
            p = subprocess.run([sys.executable, str(BUILD), "--bootstrap"], env=env,
                               capture_output=True, text=True, timeout=60)
            self.assertEqual(p.returncode, 0, p.stderr or p.stdout)
            self.assertIn("FTS_RESTORE_OK", p.stdout)
            self.assertTrue((root / "fts_index.db").is_file())
            state = json.loads((root / ".sync_state.json").read_text(encoding="utf-8"))
            self.assertEqual(state["fts_documents"], 1)
            self.assertNotEqual(state["fts_generation"], "gen-old")


if __name__ == "__main__":
    unittest.main()
