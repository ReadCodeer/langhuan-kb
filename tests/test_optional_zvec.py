import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

KB = Path(__file__).resolve().parents[1] / "src" / "kb_service"
SYNC = KB / "sync.py"
ACCESS = KB / "kb_access_check.py"
SEARCH = KB / "kb_search.py"


class OptionalZvecTest(unittest.TestCase):
    def test_fts_only_access_and_default_search_mode(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td) / "kb"
            source = Path(td) / "source"
            source.mkdir()
            (source / "a.txt").write_text("纾困贷 只读测试\n", encoding="utf-8")
            env = {**os.environ, "KB_ROOT": str(root), "KB_SOURCE": str(source)}
            p = subprocess.run([sys.executable, str(SYNC), "--init"], env=env,
                               capture_output=True, text=True, timeout=120)
            self.assertEqual(p.returncode, 0, p.stderr or p.stdout)

            access = {**env, "KB_ZVEC_ENABLED": "0",
                      "PYTHONPATH": str(KB)}
            p = subprocess.run([sys.executable, str(ACCESS), "--no-zvec", "--json"],
                               env=access, capture_output=True, text=True, timeout=120)
            self.assertEqual(p.returncode, 0, p.stderr or p.stdout)
            report = json.loads(p.stdout)
            self.assertTrue(report["ok"])
            self.assertTrue(report["zvec"]["skipped"])

            search = {**env, "KB_ZG_BINARY": "/nonexistent/zg",
                      "PYTHONPATH": str(KB)}
            p = subprocess.run([sys.executable, str(SEARCH), "--query", "纾困贷", "--json"],
                               env=search, capture_output=True, text=True, timeout=120)
            self.assertEqual(p.returncode, 0, p.stderr or p.stdout)
            result = json.loads(p.stdout)
            self.assertEqual(result["mode"], "exact")
            self.assertEqual(result["count"], 1)

            hybrid = {**search, "KB_ZG_BINARY": "/nonexistent/zg"}
            p = subprocess.run([sys.executable, str(SEARCH), "--query", "纾困贷",
                                "--mode", "hybrid", "--json"],
                               env=hybrid, capture_output=True, text=True, timeout=120)
            self.assertNotEqual(p.returncode, 0)
            self.assertIn("KB_UNAVAILABLE", p.stderr + p.stdout)

    def test_stale_zvec_state_fails_closed(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td) / "kb"
            source = Path(td) / "source"
            source.mkdir()
            (source / "a.txt").write_text("纾困贷 状态测试\n", encoding="utf-8")
            env = {**os.environ, "KB_ROOT": str(root), "KB_SOURCE": str(source)}
            p = subprocess.run([sys.executable, str(SYNC), "--init"], env=env,
                               capture_output=True, text=True, timeout=120)
            self.assertEqual(p.returncode, 0, p.stderr or p.stdout)
            (root / ".zvec_state.json").write_text(
                json.dumps({"status": "ready", "generation_id": "old-generation",
                            "policy_version": "old-policy"}), encoding="utf-8")
            search = {**env, "KB_ZG_BINARY": "/nonexistent/zg",
                      "PYTHONPATH": str(KB)}
            p = subprocess.run([sys.executable, str(SEARCH), "--query", "纾困贷",
                                "--mode", "hybrid", "--json"],
                               env=search, capture_output=True, text=True, timeout=120)
            self.assertNotEqual(p.returncode, 0)
            self.assertIn("ZVEC_STALE", p.stderr + p.stdout)


if __name__ == "__main__":
    unittest.main()
