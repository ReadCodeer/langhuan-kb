import sys
import unittest
from pathlib import Path

SERVICE = Path(__file__).resolve().parents[1] / "src" / "kb_service"
sys.path.insert(0, str(SERVICE))
import kb_eval  # noqa: E402


class EvalMultiDocTest(unittest.TestCase):
    def test_one_result_cannot_satisfy_two_expected_docs(self):
        results = [{"filename": "贷款申请流程.md", "path": "/kb/贷款申请流程.md"}]
        rank, _, matched = kb_eval.match_expected(["贷款", "贷款申请"], results)
        self.assertEqual(rank, 1)
        self.assertEqual(matched, ["贷款"])

    def test_all_expected_requires_distinct_result_rows(self):
        results = [
            {"filename": "贷款申请流程.md", "path": "/kb/贷款申请流程.md"},
            {"filename": "审批流程.md", "path": "/kb/审批流程.md"},
        ]
        _, _, matched = kb_eval.match_expected(["贷款申请", "审批流程"], results)
        self.assertEqual(matched, ["贷款申请", "审批流程"])


if __name__ == "__main__":
    unittest.main()
