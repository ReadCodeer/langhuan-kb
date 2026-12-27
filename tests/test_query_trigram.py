import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

SERVICE = Path(__file__).resolve().parents[1] / "src" / "kb_service"
SYNC = SERVICE / "sync.py"
QUERY = SERVICE / "query.py"


class QueryTrigramTest(unittest.TestCase):
    def test_trigram_exact_and_short_query_fallback(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td) / "kb"
            source = Path(td) / "source"
            source.mkdir()
            (source / "a.txt").write_text("纾困贷 示例文档\n", encoding="utf-8")
            (source / "b.txt").write_text("计息规则\n", encoding="utf-8")
            env = {**os.environ, "KB_ROOT": str(root), "KB_SOURCE": str(source),
                   "PYTHONPATH": str(SERVICE)}
            p = subprocess.run([sys.executable, str(SYNC), "--init"], env=env,
                               capture_output=True, text=True, timeout=120)
            self.assertEqual(p.returncode, 0, p.stderr or p.stdout)

            trigram_env = {**env, "KB_EXACT_BACKEND": "trigram"}
            p = subprocess.run(
                [sys.executable, str(QUERY), "--json", "--grep", "纾困贷",
                 "--scope", "main"], env=trigram_env, capture_output=True, text=True)
            self.assertEqual(p.returncode, 0, p.stderr or p.stdout)
            data = json.loads(p.stdout)
            self.assertEqual(data["mode"], "trigram")
            self.assertEqual(data["count"], 1)
            self.assertEqual(data["results"][0]["filename"], "a.txt.txt")

            p = subprocess.run(
                [sys.executable, str(QUERY), "--json", "--grep", "计息",
                 "--scope", "main"], env=trigram_env, capture_output=True, text=True)
            self.assertEqual(p.returncode, 0, p.stderr or p.stdout)
            data = json.loads(p.stdout)
            self.assertEqual(data["mode"], "grep")
            self.assertEqual(data["count"], 1)


    def test_trigram_and_grep_agree_with_denylist(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td) / "kb"
            source = Path(td) / "source"
            source.mkdir()
            (source / "a.txt").write_text("纾困贷 正常文档\n", encoding="utf-8")
            (source / "c.txt").write_text("纾困贷 排除文档\n", encoding="utf-8")
            env = {**os.environ, "KB_ROOT": str(root), "KB_SOURCE": str(source),
                   "PYTHONPATH": str(SERVICE)}
            p = subprocess.run([sys.executable, str(SYNC), "--init"], env=env,
                               capture_output=True, text=True, timeout=120)
            self.assertEqual(p.returncode, 0, p.stderr or p.stdout)
            (root / ".kb_denylist.json").write_text(
                json.dumps({"version": 1, "paths": ["raw_text/c.txt.txt"]}),
                encoding="utf-8")
            outputs = {}
            for backend in ("grep", "trigram"):
                qenv = {**env, "KB_EXACT_BACKEND": backend}
                p = subprocess.run(
                    [sys.executable, str(QUERY), "--json", "--grep", "纾困贷",
                     "--scope", "main"], env=qenv, capture_output=True, text=True)
                self.assertEqual(p.returncode, 0, p.stderr or p.stdout)
                data = json.loads(p.stdout)
                outputs[backend] = sorted(
                    row["filename"] for row in data["results"])
            self.assertEqual(outputs["grep"], outputs["trigram"])
            self.assertEqual(outputs["grep"], ["a.txt.txt"])


if __name__ == "__main__":
    unittest.main()
