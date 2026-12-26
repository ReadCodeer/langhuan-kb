import os
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class PackageImportTest(unittest.TestCase):
    def test_package_modules_import(self):
        env = os.environ.copy()
        env["PYTHONPATH"] = str(ROOT / "src")
        p = subprocess.run(
            [sys.executable, "-c", "import kb_service.sync, kb_service.kb_fetch, kb_service.kb_search, kb_service.kb_mcp, kb_service.zvec_supervisor"],
            env=env, capture_output=True, text=True, timeout=30,
        )
        self.assertEqual(p.returncode, 0, p.stderr or p.stdout)


if __name__ == "__main__":
    unittest.main()
