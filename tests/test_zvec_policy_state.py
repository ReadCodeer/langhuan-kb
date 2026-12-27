import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

SERVICE = Path(__file__).resolve().parents[1] / "src" / "kb_service"
SYNC = SERVICE / "sync.py"
sys.path.insert(0, str(SERVICE))
import kb_zvec_policy  # noqa: E402


class ZvecPolicyStateTest(unittest.TestCase):
    def run_policy_with_failure(self, side_effect):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td) / "kb"
            source = Path(td) / "source"
            source.mkdir()
            (source / "a.txt").write_text("sample", encoding="utf-8")
            env = {**os.environ, "KB_ROOT": str(root), "KB_SOURCE": str(source),
                   "PYTHONPATH": str(SERVICE)}
            p = subprocess.run([sys.executable, str(SYNC), "--init"], env=env,
                               capture_output=True, text=True, timeout=120)
            self.assertEqual(p.returncode, 0, p.stderr or p.stdout)
            (root / "kb_corpus" / ".zvec-grep").mkdir(parents=True, exist_ok=True)
            with mock.patch.object(kb_zvec_policy.visibility, "KB", root), \
                    mock.patch.object(kb_zvec_policy, "_run", side_effect=side_effect), \
                    mock.patch.object(sys, "argv", ["kb_zvec_policy.py"]):
                rc = kb_zvec_policy.main()
            state = json.loads((root / ".zvec_state.json").read_text(encoding="utf-8"))
            return rc, state

    def test_main_failure_leaves_rebuilding_stamp(self):
        rc, state = self.run_policy_with_failure([1, 0])
        self.assertNotEqual(rc, 0)
        self.assertEqual(state["status"], "rebuilding")

    def test_corpus_failure_leaves_rebuilding_stamp(self):
        rc, state = self.run_policy_with_failure([0, 1])
        self.assertNotEqual(rc, 0)
        self.assertEqual(state["status"], "rebuilding")


if __name__ == "__main__":
    unittest.main()
