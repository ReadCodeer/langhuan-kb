import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

SERVICE = Path(__file__).resolve().parents[1] / "src" / "kb_service"
SYNC = SERVICE / "sync.py"


class PublishCrashRecoveryTest(unittest.TestCase):
    def test_killed_publish_recovers_at_each_phase(self):
        for phase in ("RAW_PUBLISHED", "FTS_PUBLISHED", "STATE_COMMITTED"):
            with self.subTest(phase=phase), tempfile.TemporaryDirectory() as td:
                root = Path(td) / "kb"
                source = Path(td) / "source"
                source.mkdir()
                (source / "a.txt").write_text("first document\n", encoding="utf-8")
                env = {**os.environ, "KB_ROOT": str(root), "KB_SOURCE": str(source)}
                p = subprocess.run([sys.executable, str(SYNC), "--init"], env=env,
                                   capture_output=True, text=True, timeout=120)
                self.assertEqual(p.returncode, 0, p.stderr or p.stdout)
                (source / "b.txt").write_text("second document\n", encoding="utf-8")

                child = f"""
import os, signal, sys
sys.path.insert(0, {str(SERVICE)!r})
import kb_transaction as tx
original = tx._record
def record(path, journal, phase):
    original(path, journal, phase)
    if phase == {phase!r}:
        os.kill(os.getpid(), signal.SIGKILL)
tx._record = record
import sync
sys.argv = ['sync.py']
raise SystemExit(sync.main())
"""
                p = subprocess.run([sys.executable, "-c", child], env=env,
                                   capture_output=True, text=True, timeout=120)
                self.assertNotEqual(p.returncode, 0)
                self.assertTrue((root / ".kb_transaction").is_dir())

                p = subprocess.run([sys.executable, str(SYNC), "--recover-only"], env=env,
                                   capture_output=True, text=True, timeout=120)
                self.assertEqual(p.returncode, 0, p.stderr or p.stdout)
                self.assertFalse((root / ".kb_transaction").exists())

                state = json.loads((root / ".sync_state.json").read_text(encoding="utf-8"))
                expected = 2 if phase == "STATE_COMMITTED" else 1
                self.assertEqual(state["fts_documents"], expected)

                p = subprocess.run([sys.executable, str(SYNC)], env=env,
                                   capture_output=True, text=True, timeout=120)
                self.assertEqual(p.returncode, 0, p.stderr or p.stdout)
                self.assertTrue((root / "raw_text" / "b.txt.txt").is_file())


if __name__ == "__main__":
    unittest.main()
