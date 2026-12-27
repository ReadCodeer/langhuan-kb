import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest

SERVICE = Path(__file__).resolve().parents[1] / "src" / "kb_service"
SYNC = SERVICE / "sync.py"
FETCH = SERVICE / "kb_fetch.py"


class DeletionRecoveryTest(unittest.TestCase):
    def test_delete_confirm_and_restore_end_to_end(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td) / "kb"
            source = Path(td) / "source"
            source.mkdir()
            source_file = source / "a.txt"
            source_file.write_text("deletion recovery test\n", encoding="utf-8")
            env = {**os.environ, "KB_ROOT": str(root), "KB_SOURCE": str(source)}
            p = subprocess.run([sys.executable, str(SYNC), "--init"], env=env,
                               capture_output=True, text=True, timeout=120)
            self.assertEqual(p.returncode, 0, p.stderr or p.stdout)
            source_file.unlink()

            p = subprocess.run([sys.executable, str(SYNC)], env=env,
                               capture_output=True, text=True, timeout=120)
            self.assertEqual(p.returncode, 0, p.stderr or p.stdout)
            state = json.loads((root / ".sync_state.json").read_text(encoding="utf-8"))
            self.assertEqual(state["tombstones"]["a.txt"]["status"], "pending_delete")

            # Simulate the observation window without sleeping an hour.
            state["tombstones"]["a.txt"]["first_seen"] = time.time() - 7200
            state["tombstones"]["a.txt"]["last_seen"] = time.time() - 7200
            (root / ".sync_state.json").write_text(json.dumps(state), encoding="utf-8")
            p = subprocess.run([sys.executable, str(SYNC)], env=env,
                               capture_output=True, text=True, timeout=120)
            self.assertEqual(p.returncode, 0, p.stderr or p.stdout)
            state = json.loads((root / ".sync_state.json").read_text(encoding="utf-8"))
            self.assertEqual(state["tombstones"]["a.txt"]["status"], "confirmed_delete")

            source_file.write_text("deletion recovery test\n", encoding="utf-8")
            p = subprocess.run([sys.executable, str(SYNC)], env=env,
                               capture_output=True, text=True, timeout=120)
            self.assertEqual(p.returncode, 0, p.stderr or p.stdout)
            state = json.loads((root / ".sync_state.json").read_text(encoding="utf-8"))
            self.assertEqual(state["tombstones"]["a.txt"]["status"], "restored")

            p = subprocess.run(
                [sys.executable, str(FETCH), "--path", "raw_text/a.txt.txt",
                 "--line-start", "1", "--json"],
                env=env, capture_output=True, text=True, timeout=60)
            self.assertEqual(p.returncode, 0, p.stderr or p.stdout)
            data = json.loads(p.stdout)
            self.assertTrue(data["locator_verified"])
            self.assertTrue(data["source_verified"])


if __name__ == "__main__":
    unittest.main()
