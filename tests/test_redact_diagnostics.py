import os
from pathlib import Path
import subprocess
import sys
import unittest

REPO = Path(__file__).resolve().parents[1]
SCRIPT = REPO / "scripts" / "redact-diagnostics.py"


class RedactDiagnosticsTest(unittest.TestCase):
    def test_redacts_home_and_kb_roots(self):
        p = subprocess.run(
            [sys.executable, str(SCRIPT)],
            input="root=/Users/alice/knowledge\nfile=/Users/alice/knowledge/raw_text/a.txt\n",
            text=True, capture_output=True, timeout=30,
            env={**os.environ, "HOME": "/Users/alice", "KB_ROOT": "/Users/alice/knowledge"})
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("root=$KB_ROOT", p.stdout)
        self.assertIn("file=$KB_ROOT/raw_text/a.txt", p.stdout)
        self.assertNotIn("/Users/alice", p.stdout)


if __name__ == "__main__":
    unittest.main()
