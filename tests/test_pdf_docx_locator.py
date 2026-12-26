import io
import os
import sys
import unittest
from pathlib import Path
from unittest import mock

SERVICE = Path(__file__).resolve().parents[1] / "src" / "kb_service"
sys.path.insert(0, str(SERVICE))

import pdf_docx_locator  # noqa: E402


def docx_bytes(text):
    from docx import Document

    doc = Document()
    doc.add_paragraph(text)
    out = io.BytesIO()
    doc.save(out)
    return out.getvalue()


class PdfDocxLocatorTest(unittest.TestCase):
    def test_pdf_blank_page_locator_and_ocr_error(self):
        from pypdf import PdfWriter
        out = io.BytesIO()
        writer = PdfWriter()
        writer.add_blank_page(width=72, height=72)
        writer.write(out)
        data = out.getvalue()
        loc = pdf_docx_locator.pdf_locate(data, "", 1)
        self.assertEqual(loc["locator_type"], "page")
        self.assertEqual(loc["page"], 1)
        self.assertEqual(loc["total_pages"], 1)
        with self.assertRaises(pdf_docx_locator.tx.TransactionError) as ctx:
            pdf_docx_locator.extract(".pdf", data)
        self.assertIn("OCR_REQUIRED", str(ctx.exception))

    def test_docx_query_locates_paragraph(self):
        loc = pdf_docx_locator.docx_locate(docx_bytes("录用确认书正文"), "录用确认书", None, None, None)
        self.assertEqual(loc["locator_type"], "paragraph")
        self.assertIn("录用确认书", loc["text"])

    def test_parser_fallback_uses_configured_python(self):
        data = docx_bytes("fallback 录用确认书")
        old = os.environ.get("KB_PARSER_PYTHON")
        os.environ["KB_PARSER_PYTHON"] = sys.executable
        try:
            with mock.patch("importlib.util.find_spec", return_value=None):
                loc = pdf_docx_locator.parse(
                    ".docx", "docx_locate", data, "录用确认书", None, None, None)
        finally:
            if old is None:
                os.environ.pop("KB_PARSER_PYTHON", None)
            else:
                os.environ["KB_PARSER_PYTHON"] = old
        self.assertEqual(loc["locator_type"], "paragraph")


if __name__ == "__main__":
    unittest.main()
