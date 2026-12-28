import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

SERVICE = Path(__file__).resolve().parents[1] / "src" / "kb_service"
sys.path.insert(0, str(SERVICE))

import kb_access_check  # noqa: E402
import kb_policy  # noqa: E402
import kb_zvec_policy  # noqa: E402


class KbConfigTest(unittest.TestCase):
    def test_classification_dirs_default_and_data_override(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            self.assertIn("财务拨备", kb_policy.classification_dirs(root))
            (root / ".classification.json").write_text(json.dumps({
                "dirs": ["自定义分类", "项目复盘"],
            }), encoding="utf-8")
            self.assertEqual(kb_policy.classification_dirs(root), {"自定义分类", "项目复盘"})

    def test_extra_zvec_globs_are_loaded_from_data_root(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / ".zvec_policy.json").write_text(json.dumps({
                "version": 1, "main_exclusions": ["!raw_text/private-*.txt"],
            }), encoding="utf-8")
            self.assertEqual(
                kb_zvec_policy.extra_main_globs(root),
                ("!raw_text/private-*.txt",),
            )

    def test_combined_exclusions_stay_within_zg_limits(self):
        patterns = [f"!raw_text/personal_{i:03d}.txt{{,/**}}" for i in range(200)]
        combined = kb_zvec_policy.combine_exclusions(patterns)
        self.assertGreater(len(combined), 0)
        self.assertLess(len(combined), 128)
        self.assertTrue(all(len(item) <= 1024 for item in combined))
        self.assertTrue(all(item.startswith("!{") and item.endswith("}") for item in combined))
        joined = "".join(combined)
        for marker in ("personal_000.txt", "personal_199.txt"):
            self.assertIn(marker, joined)

    def test_literal_glob_escapes_brace_separator(self):
        self.assertEqual(kb_zvec_policy.literal_glob("a,b{c}"), "a[,]b[{]c[}]")

    def test_access_probes_are_loaded_from_data_root(self):
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / ".kb_access_probes.json"
            path.write_text(json.dumps({"probes": [
                {"scope": "main", "query": "示例", "minimum": 2},
            ]}), encoding="utf-8")
            with mock.patch.object(kb_access_check, "PROBES_FILE", str(path)):
                self.assertEqual(kb_access_check.load_probes(), [("main", "示例", 2)])


if __name__ == "__main__":
    unittest.main()
