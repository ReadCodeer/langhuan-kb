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

class TrigramGrepDifferentialTest(unittest.TestCase):
    """Compare recall and report ordering across Trigram and Grep.

    Recall differences must be empty where both backends are applicable.
    Ordering is reported separately because trigram uses FTS rank order while
    grep orders by structured source type, match count, and filename.
    """

    QUERIES = [
        "纾困贷", "计息", "审批 流程", "A+B", "C++", "T+1",
        "API Gateway", "api gateway", "重复出现", "不存在的组合",
    ]
    SCOPES = ("main", "corpus", "all")

    @staticmethod
    def _compare(trigram_rows, grep_rows):
        if trigram_rows is None:
            return {
                "trigram_available": False,
                "trigram_only": [],
                "grep_only": [],
                "order_equal": None,
                "trigram_duplicates": 0,
                "grep_duplicates": 0,
            }
        trigram_set = set(trigram_rows)
        grep_set = set(grep_rows)
        common_t = [item for item in trigram_rows if item in grep_set]
        common_g = [item for item in grep_rows if item in trigram_set]
        return {
            "trigram_available": True,
            "trigram_only": sorted(trigram_set - grep_set),
            "grep_only": sorted(grep_set - trigram_set),
            "order_equal": common_t == common_g,
            "trigram_duplicates": len(trigram_rows) - len(trigram_set),
            "grep_duplicates": len(grep_rows) - len(grep_set),
        }

    @classmethod
    def setUpClass(cls):
        cls.td = tempfile.TemporaryDirectory(prefix="lh-diff-test-")
        base = Path(cls.td.name)
        cls.root = base / "kb"
        cls.source = base / "source"
        cls.source.mkdir()
        all_terms = (
            "纾困贷 审批 流程 A+B C++ T+1 API Gateway REST API "
            "重复出现 重复出现 重复出现 计息\n"
        )
        (cls.source / "main_a.md").write_text(
            "---\ndomain: 测试\nstability: 高\n---\n\n" + all_terms,
            encoding="utf-8",
        )
        (cls.source / "main_b.md").write_text(
            "纾困贷 另一份正常文档 API Gateway\n", encoding="utf-8",
        )
        (cls.source / "denied_main.md").write_text(
            "纾困贷 denied-main " + all_terms, encoding="utf-8",
        )
        cls.env = {
            **os.environ,
            "KB_ROOT": str(cls.root),
            "KB_SOURCE": str(cls.source),
            "PYTHONPATH": str(SERVICE),
            "KB_EXACT_BACKEND": "auto",
        }
        completed = subprocess.run(
            [sys.executable, str(SYNC), "--init"], env=cls.env,
            capture_output=True, text=True, timeout=120,
        )
        if completed.returncode != 0:
            raise AssertionError(completed.stderr or completed.stdout)

        (cls.root / "自定义分类").mkdir()
        (cls.root / "自定义分类" / "kept.md").write_text(all_terms, encoding="utf-8")
        (cls.root / "自定义分类" / "denied_cls.md").write_text(
            "纾困贷 denied-classified " + all_terms, encoding="utf-8")
        (cls.root / "未授权目录").mkdir()
        (cls.root / "未授权目录" / "secret.md").write_text(
            "纾困贷 unlisted-directory " + all_terms, encoding="utf-8")
        (cls.root / "kb_corpus" / "personal").mkdir(parents=True, exist_ok=True)
        (cls.root / "kb_corpus" / "corpus_keep.md").write_text(all_terms, encoding="utf-8")
        (cls.root / "kb_corpus" / "personal" / "corpus_denied.md").write_text(
            "纾困贷 denied-corpus " + all_terms, encoding="utf-8")
        (cls.root / ".classification.json").write_text(
            json.dumps({"dirs": ["自定义分类"]}, ensure_ascii=False), encoding="utf-8")
        (cls.root / ".kb_denylist.json").write_text(
            json.dumps({
                "version": 1,
                "paths": [
                    "raw_text/denied_main.md.txt",
                    "自定义分类/denied_cls.md",
                    "kb_corpus/personal/corpus_denied.md",
                ],
            }, ensure_ascii=False),
            encoding="utf-8",
        )
        completed = subprocess.run(
            [sys.executable, str(SERVICE / "build_fts_index.py")],
            env=cls.env, capture_output=True, text=True, timeout=120,
        )
        if completed.returncode != 0:
            raise AssertionError(completed.stderr or completed.stdout)

        runner = r'''
import json
import os
from pathlib import Path
import sys
sys.path.insert(0, os.environ["PYTHONPATH"])
import query

root = Path(os.environ["KB_ROOT"])
queries = json.loads(sys.argv[1])
scopes = ["main", "corpus", "all"]

def rels(rows):
    if rows is None:
        return None
    return [os.path.relpath(row["path"], root).replace(os.sep, "/") for row in rows]

out = {}
for text in queries:
    out[text] = {}
    for scope in scopes:
        trigram = query._trigram_search(text, limit=20, scope=scope)
        grep = query._grep_search(text, limit=20, scope=scope)
        forced_rows, forced_mode = query._search(
            text, limit=20, scope=scope, force_grep=True)
        default_rows, default_mode = query._search(text, limit=20, scope=scope)
        out[text][scope] = {
            "trigram": rels(trigram),
            "grep": rels(grep),
            "search_forced": rels(forced_rows),
            "search_forced_mode": forced_mode,
            "search_default": rels(default_rows),
            "search_default_mode": default_mode,
        }
print(json.dumps(out, ensure_ascii=False))
'''
        completed = subprocess.run(
            [sys.executable, "-c", runner, json.dumps(cls.QUERIES, ensure_ascii=False)],
            env=cls.env, capture_output=True, text=True, timeout=120,
        )
        if completed.returncode != 0:
            raise AssertionError(completed.stderr or completed.stdout)
        cls.matrix = json.loads(completed.stdout)
        cls.main_expected = {
            "raw_text/main_a.md.txt",
            "raw_text/main_b.md.txt",
            "自定义分类/kept.md",
        }
        cls.corpus_expected = {"kb_corpus/corpus_keep.md"}
        cls.forbidden = {
            "raw_text/denied_main.md.txt",
            "自定义分类/denied_cls.md",
            "未授权目录/secret.md",
            "kb_corpus/personal/corpus_denied.md",
        }

    @classmethod
    def tearDownClass(cls):
        cls.td.cleanup()

    def _expected_for_query(self, query_text, scope):
        main = set()
        corpus = set()
        if query_text in {"纾困贷", "审核不匹配"}:
            main = set(self.main_expected)
            corpus = set(self.corpus_expected)
        elif query_text == "计息":
            main = {"raw_text/main_a.md.txt", "自定义分类/kept.md"}
            corpus = set(self.corpus_expected)
        elif query_text in {"审批 流程", "A+B", "C++", "T+1", "重复出现"}:
            main = {"raw_text/main_a.md.txt", "自定义分类/kept.md"}
            corpus = set(self.corpus_expected)
        elif query_text in {"API Gateway", "api gateway"}:
            main = set(self.main_expected)
            corpus = set(self.corpus_expected)
        elif query_text == "不存在的组合":
            main = set()
            corpus = set()
        else:
            raise AssertionError(query_text)
        if scope == "main":
            return main
        if scope == "corpus":
            return corpus
        return main | corpus

    def test_scope_denylist_and_classification_filtering_for_trigram_and_grep(self):
        for scope in ("main", "corpus", "all"):
            data = self.matrix["纾困贷"][scope]
            comparison = self._compare(data["trigram"], data["grep"])
            self.assertTrue(comparison["trigram_available"])
            self.assertEqual(comparison["trigram_only"], [])
            self.assertEqual(comparison["grep_only"], [])
            self.assertEqual(comparison["trigram_duplicates"], 0)
            self.assertEqual(comparison["grep_duplicates"], 0)

            expected = self._expected_for_query("纾困贷", scope)
            self.assertEqual(set(data["trigram"]), expected)
            self.assertEqual(set(data["grep"]), expected)
            self.assertEqual(set(data["search_forced"]), expected)
            self.assertEqual(set(data["search_default"]), expected)
            self.assertEqual(data["search_forced_mode"], "trigram")
            self.assertEqual(data["search_default_mode"], "trigram")
            self.assertTrue(expected.isdisjoint(self.forbidden))
            for forbidden in self.forbidden:
                self.assertNotIn(forbidden, data["trigram"])
                self.assertNotIn(forbidden, data["grep"])

    def test_chinese_multiword_short_fallback_and_empty_result(self):
        for query_text in ("计息", "审批 流程"):
            for scope in self.SCOPES:
                data = self.matrix[query_text][scope]
                self.assertIsNone(data["trigram"], query_text)
                comparison = self._compare(data["trigram"], data["grep"])
                self.assertFalse(comparison["trigram_available"])
                expected = self._expected_for_query(query_text, scope)
                self.assertEqual(set(data["grep"]), expected)
                self.assertEqual(set(data["search_forced"]), expected)
                self.assertEqual(set(data["search_default"]), expected)
                self.assertEqual(data["search_forced_mode"], "grep")
                self.assertEqual(data["search_default_mode"], "grep")

        for scope in self.SCOPES:
            data = self.matrix["不存在的组合"][scope]
            self.assertEqual(data["trigram"], [])
            self.assertEqual(data["grep"], [])
            self.assertEqual(data["search_forced"], [])
            self.assertEqual(data["search_forced_mode"], "trigram")

    def test_special_chars_case_and_space_boundaries(self):
        for query_text in ("A+B", "C++", "T+1"):
            for scope in self.SCOPES:
                data = self.matrix[query_text][scope]
                comparison = self._compare(data["trigram"], data["grep"])
                self.assertTrue(comparison["trigram_available"])
                self.assertEqual(comparison["trigram_only"], [])
                self.assertEqual(comparison["grep_only"], [])
                self.assertEqual(
                    set(data["search_forced"]),
                    self._expected_for_query(query_text, scope),
                )
                self.assertEqual(data["search_forced_mode"], "trigram")

        for query_text in ("API Gateway", "api gateway"):
            for scope in self.SCOPES:
                data = self.matrix[query_text][scope]
                self.assertIsNone(data["trigram"])
                expected = self._expected_for_query(query_text, scope)
                self.assertEqual(set(data["grep"]), expected)
                self.assertEqual(set(data["search_forced"]), expected)
                self.assertEqual(set(data["search_default"]), expected)
                self.assertEqual(data["search_forced_mode"], "grep")
                self.assertEqual(data["search_default_mode"], "fts")

    def test_duplicate_results_are_not_duplicated(self):
        for scope in self.SCOPES:
            data = self.matrix["重复出现"][scope]
            comparison = self._compare(data["trigram"], data["grep"])
            self.assertTrue(comparison["trigram_available"])
            self.assertEqual(comparison["trigram_only"], [])
            self.assertEqual(comparison["grep_only"], [])
            self.assertEqual(comparison["trigram_duplicates"], 0)
            self.assertEqual(comparison["grep_duplicates"], 0)
            self.assertEqual(
                set(data["search_forced"]),
                self._expected_for_query("重复出现", scope),
            )

    def test_order_difference_is_reported_separately_from_recall(self):
        data = self.matrix["纾困贷"]["main"]
        comparison = self._compare(data["trigram"], data["grep"])
        # Recall must match; backend order is deliberately not asserted equal.
        self.assertEqual(comparison["trigram_only"], [])
        self.assertEqual(comparison["grep_only"], [])
        self.assertIn(comparison["order_equal"], (True, False))
        # This fixture has >1 result, so an ordering comparison is meaningful.
        self.assertGreaterEqual(len(data["trigram"]), 2)


if __name__ == "__main__":
    unittest.main()
