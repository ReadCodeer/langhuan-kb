import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

KB = Path(__file__).resolve().parents[1] / "src" / "kb_service"
sys.path.insert(0, str(KB))
os.environ.setdefault("KB_ROOT", str(KB))
import query  # noqa: E402


class QueryPlaceholderTest(unittest.TestCase):
    def test_helper_matches_build_semantics(self):
        self.assertTrue(query._is_header_only_placeholder("来源: a.pdf\n\n"))
        self.assertTrue(query._is_header_only_placeholder("\ufeff来源: a.pdf\n"))
        self.assertFalse(query._is_header_only_placeholder("来源: a.pdf\n正文"))
        self.assertFalse(query._is_header_only_placeholder("正文无来源头"))

    def test_grep_skips_header_only_pdf_and_word(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            for d in ("raw_pdf", "raw_word", "raw_text", "kb_corpus"):
                (root / d).mkdir()
            (root / "raw_pdf" / "placeholder.txt").write_text(
                "来源: 录用确认书.pdf\n\n", encoding="utf-8")
            (root / "raw_pdf" / "real.txt").write_text(
                "来源: 录用确认书.pdf\n\n录用确认书正文", encoding="utf-8")
            (root / "raw_word" / "word_placeholder.txt").write_text(
                "来源: 录用确认书.docx\n", encoding="utf-8")
            (root / "raw_text" / "text.txt").write_text(
                "来源: 录用确认书.txt\n录用确认书原文", encoding="utf-8")
            with mock.patch.object(query, "KB_DIR", str(root)), \
                    mock.patch.object(query, "CORPUS_DIR", str(root / "kb_corpus")), \
                    mock.patch.object(query, "_visible", lambda *a, **k: True):
                rows = query._grep_search("录用确认书", limit=20, scope="main")
            names = {r["filename"] for r in rows}
            self.assertIn("real.txt", names)
            self.assertIn("text.txt", names)
            self.assertNotIn("placeholder.txt", names)
            self.assertNotIn("word_placeholder.txt", names)


if __name__ == "__main__":
    unittest.main()
