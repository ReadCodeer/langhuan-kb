from pathlib import Path
import os
import sys
import tempfile
import unittest

KB = Path(__file__).resolve().parents[1] / "src" / "kb_service"
sys.path.insert(0, str(KB))
os.environ.setdefault("KB_ROOT", str(KB))
import build_fts_index  # noqa: E402


class BuildFtsFilesTest(unittest.TestCase):
    def test_skips_header_only_pdf_word_placeholders(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / "raw_pdf").mkdir()
            (root / "raw_word").mkdir()
            (root / "raw_text").mkdir()
            (root / "raw_pdf" / "placeholder.txt").write_text("来源: scan.pdf\n\n", encoding="utf-8")
            (root / "raw_pdf" / "real.txt").write_text("来源: real.pdf\n\n正文", encoding="utf-8")
            (root / "raw_word" / "placeholder.txt").write_text("来源: scan.docx\n", encoding="utf-8")
            (root / "raw_text" / "empty.txt").write_text("来源: x.txt\n", encoding="utf-8")
            (root / "structured_text").mkdir()
            (root / "structured_text" / "projection.md").write_text("projection", encoding="utf-8")
            files = build_fts_index._files(root, {})
            self.assertNotIn("raw_pdf/placeholder.txt", files)
            self.assertIn("raw_pdf/real.txt", files)
            self.assertNotIn("raw_word/placeholder.txt", files)
            # raw_text is a direct user source, not a parser placeholder; keep existing semantics.
            self.assertIn("raw_text/empty.txt", files)
            self.assertEqual(files["structured_text/projection.md"], "structured")


if __name__ == "__main__":
    unittest.main()
