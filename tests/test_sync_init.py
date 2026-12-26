import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

KB = Path(__file__).resolve().parents[1] / "src" / "kb_service"
SYNC = KB / "sync.py"


class SyncInitTest(unittest.TestCase):
    def test_init_creates_fresh_root_and_syncs(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td) / "kb"
            source = Path(td) / "source"
            source.mkdir()
            (source / "a.txt").write_text("纾困贷 初始化测试\n", encoding="utf-8")
            env = {**os.environ, "KB_ROOT": str(root), "KB_SOURCE": str(source)}
            p = subprocess.run([sys.executable, str(SYNC), "--init"], env=env,
                               capture_output=True, text=True, timeout=120)
            self.assertEqual(p.returncode, 0, p.stderr or p.stdout)
            self.assertTrue((root / "fts_index.db").is_file())
            state = json.loads((root / ".sync_state.json").read_text(encoding="utf-8"))
            self.assertEqual(state["fts_documents"], 1)
            self.assertTrue((root / "raw_text" / "a.txt.txt").is_file())

            p2 = subprocess.run([sys.executable, str(SYNC), "--init"], env=env,
                                capture_output=True, text=True, timeout=120)
            self.assertNotEqual(p2.returncode, 0)
            self.assertIn("KB_NOT_EMPTY", p2.stderr or p2.stdout)


if __name__ == "__main__":
    unittest.main()
