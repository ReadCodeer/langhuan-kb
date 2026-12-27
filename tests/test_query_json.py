import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

KB = Path(__file__).resolve().parents[1] / "src" / "kb_service"
QUERY = KB / "query.py"


class QueryJsonTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.td = tempfile.TemporaryDirectory()
        cls.root = Path(cls.td.name)
        (cls.root / "raw_text").mkdir()
        (cls.root / "kb_corpus").mkdir()
        for i in range(4):
            (cls.root / "raw_text" / f"main{i}.txt").write_text(
                f"纾困贷 示例 {i}", encoding="utf-8")
        (cls.root / "raw_text" / "repeat.txt").write_text(
            "纾困贷 纾困贷 纾困贷", encoding="utf-8")
        (cls.root / "raw_text" / "denied.txt").write_text(
            "纾困贷 不应返回", encoding="utf-8")
        (cls.root / "logs").mkdir()
        (cls.root / "logs" / "eval_special.md").write_text(
            "纾困贷 评测日志不应进入知识检索", encoding="utf-8")
        (cls.root / "raw_text" / "核心系统介绍.txt").write_text(
            "这是系统说明正文", encoding="utf-8")
        (cls.root / "kb_corpus" / "corpus.txt").write_text("对话 示例", encoding="utf-8")
        (cls.root / ".kb_denylist.json").write_text(
            json.dumps({"version": 1, "paths": ["raw_text/denied.txt"]}), encoding="utf-8")
        (cls.root / ".sync.lock").write_bytes(b"")
        (cls.root / ".sync_state.json").write_text(json.dumps({
            "files": {}, "parse_status": {}, "tombstones": {},
            "fts_generation": "gen-test", "fts_documents": 5,
        }), encoding="utf-8")
        with sqlite3.connect(cls.root / "fts_index.db") as db:
            db.execute("CREATE TABLE kb_meta (key TEXT PRIMARY KEY, value TEXT)")
            db.execute("INSERT INTO kb_meta VALUES ('generation_id', 'gen-test')")

    @classmethod
    def tearDownClass(cls):
        cls.td.cleanup()

    def run_json(self, *args):
        env = os.environ.copy()
        env["KB_ROOT"] = str(self.root)
        env["HERMES_KB_ROOT"] = str(self.root)
        p = subprocess.run(
            [sys.executable, str(QUERY), "--json", *args],
            capture_output=True, text=True, timeout=60, env=env,
        )
        if p.returncode != 0:
            raise AssertionError(p.stderr or p.stdout)
        return json.loads(p.stdout)

    def test_main_scope_excludes_corpus(self):
        data = self.run_json("--grep", "纾困贷", "--scope", "main")
        self.assertEqual(data["scope"], "main")
        self.assertGreaterEqual(data["count"], 4)
        for row in data["results"]:
            self.assertTrue(row["path"].startswith(str(self.root)))
            self.assertNotIn("/kb_corpus/", row["path"])

    def test_exact_grep_prefers_higher_match_count(self):
        data = self.run_json("--grep", "纾困贷", "--scope", "main")
        self.assertEqual(data["results"][0]["filename"], "repeat.txt")
        self.assertEqual(data["results"][0]["match_count"], 3)

    def test_corpus_scope_only_returns_corpus(self):
        data = self.run_json("--grep", "对话", "--scope", "corpus")
        self.assertGreaterEqual(data["count"], 1)
        for row in data["results"]:
            self.assertTrue(row["source_type"].startswith("corpus"))
            self.assertIn("/kb_corpus/", row["path"])

    def test_missing_query_returns_zero(self):
        data = self.run_json("--grep", "不存在的唯一测试词-8c19e1", "--scope", "all")
        self.assertEqual(data["count"], 0)
        self.assertEqual(data["results"], [])

    def test_denied_path_is_excluded_from_snapshot(self):
        data = self.run_json("--grep", "纾困贷", "--scope", "main")
        names = [row["filename"] for row in data["results"]]
        self.assertNotIn("denied.txt", names)

    def test_logs_directory_is_not_searched(self):
        data = self.run_json("--grep", "纾困贷", "--scope", "main")
        names = [row["filename"] for row in data["results"]]
        self.assertNotIn("eval_special.md", names)

    def test_chinese_filename_terms_can_match_without_spaces(self):
        data = self.run_json("--grep", "核心系统 介绍", "--scope", "main")
        names = [row["filename"] for row in data["results"]]
        self.assertIn("核心系统介绍.txt", names)


if __name__ == "__main__":
    unittest.main()
