import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

SERVICE = Path(__file__).resolve().parents[1] / "src" / "kb_service"
SYNC = SERVICE / "sync.py"
SEARCH = SERVICE / "kb_search.py"


class SearchFilterTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.td = tempfile.TemporaryDirectory()
        cls.root = Path(cls.td.name) / "kb"
        cls.source = Path(cls.td.name) / "source"
        cls.source.mkdir()
        (cls.source / "credit.md").write_text(
            "---\ndomain: 信贷\nstability: 高\n---\n\n纾困贷 信贷 流程\n",
            encoding="utf-8")
        (cls.source / "other.md").write_text(
            "---\ndomain: 其他\nstability: 低\n---\n\n纾困贷 其他 流程\n",
            encoding="utf-8")
        (cls.source / "plain.txt").write_text("纾困贷 无 frontmatter\n", encoding="utf-8")
        (cls.source / "repeat.txt").write_text("纾困贷 纾困贷 纾困贷\n", encoding="utf-8")
        env = {**os.environ, "KB_ROOT": str(cls.root), "KB_SOURCE": str(cls.source)}
        p = subprocess.run([sys.executable, str(SYNC), "--init"], env=env,
                           capture_output=True, text=True, timeout=120)
        if p.returncode:
            raise AssertionError(p.stderr or p.stdout)

    @classmethod
    def tearDownClass(cls):
        cls.td.cleanup()

    def search(self, *args):
        env = {**os.environ, "KB_ROOT": str(self.root), "KB_SOURCE": str(self.source),
               "PYTHONPATH": str(SERVICE)}
        p = subprocess.run([sys.executable, str(SEARCH), "--query", "纾困贷",
                            "--mode", "exact", "--scope", "main", "--json", *args],
                           env=env, capture_output=True, text=True, timeout=60)
        if p.returncode:
            raise AssertionError(p.stderr or p.stdout)
        return json.loads(p.stdout)

    def test_domain_filter_returns_only_matching_frontmatter(self):
        data = self.search("--domain", "信贷")
        self.assertEqual(data["count"], 1)
        self.assertEqual(data["results"][0]["filename"], "credit.md.txt")
        self.assertEqual(data["results"][0]["domain"], "信贷")

    def test_stability_filter_returns_only_matching_frontmatter(self):
        data = self.search("--stability", "高")
        self.assertEqual(data["count"], 1)
        self.assertEqual(data["results"][0]["filename"], "credit.md.txt")

    def test_missing_frontmatter_is_not_matched_by_domain_filter(self):
        data = self.search("--domain", "信贷")
        names = [row["filename"] for row in data["results"]]
        self.assertNotIn("plain.txt.txt", names)

    def test_repeat_match_has_match_count_and_sorts_first(self):
        data = self.search()
        self.assertEqual(data["results"][0]["filename"], "repeat.txt.txt")
        self.assertEqual(data["results"][0]["match_count"], 3)

    def test_diagnostics_are_opt_in_and_report_actual_backend(self):
        default_data = self.search()
        self.assertNotIn("diagnostics", default_data)
        env = {
            **os.environ,
            "KB_ROOT": str(self.root),
            "KB_SOURCE": str(self.source),
            "PYTHONPATH": str(SERVICE),
            "KB_EXACT_BACKEND": "auto",
        }
        p = subprocess.run(
            [sys.executable, str(SEARCH), "--query", "纾困贷", "--mode", "exact",
             "--scope", "main", "--limit", "5", "--json", "--diagnostics"],
            env=env, capture_output=True, text=True, timeout=60,
        )
        self.assertEqual(p.returncode, 0, p.stderr or p.stdout)
        data = json.loads(p.stdout)
        self.assertEqual(data["diagnostics"]["exact_backend"], "trigram")


if __name__ == "__main__":
    unittest.main()
