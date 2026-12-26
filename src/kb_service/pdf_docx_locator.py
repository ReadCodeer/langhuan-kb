#!/usr/bin/env python3
"""Internal evidence parsers. The caller supplies already verified bytes."""
import io
import sys

if __name__ == "__main__":
    sys.exit("Use kb_fetch.py for evidence access")

try:
    from . import kb_transaction as tx
except ImportError:
    import kb_transaction as tx


def _pdf(data):
    from pypdf import PdfReader
    return PdfReader(io.BytesIO(data))


def _pdf_text(page):
    return page.extract_text() or ""


def _docx(data):
    from docx import Document
    return Document(io.BytesIO(data))


def _rows(table):
    return [[cell.text for cell in row.cells] for row in table.rows]


def extract(suffix, data):
    if suffix == ".pdf":
        body = "\n".join(_pdf_text(page) for page in _pdf(data).pages)
        if not body.strip():
            raise tx.TransactionError("OCR_REQUIRED")
        return body
    document = _docx(data)
    paragraphs = [paragraph.text for paragraph in document.paragraphs if paragraph.text.strip()]
    rows = [" | ".join(row) for table in document.tables for row in _rows(table)
            if any(cell.strip() for cell in row)]
    if not paragraphs and not rows:
        raise tx.TransactionError("EMPTY_DOCUMENT")
    return "\n".join(paragraphs) + "\n\n" + "\n".join(rows)


def _index(index, count, label):
    if not 1 <= index <= count:
        raise tx.TransactionError(f"LOCATOR_OUT_OF_RANGE: {label} 1..{count}")
    return index - 1


def pdf_locate(data, query, page):
    doc = _pdf(data)
    pages = doc.pages
    count = len(pages)
    if page is not None:
        text = _pdf_text(pages[_index(page, count, "page")])
        return {"locator_type": "page", "page": page, "text": text, "total_pages": count}
    for number, item in enumerate(pages, 1):
        text = _pdf_text(item)
        if query.casefold() in text.casefold():
            return {"locator_type": "page", "page": number, "text": text, "total_pages": count}
    raise tx.TransactionError("LOCATOR_UNRESOLVED")


def docx_locate(data, query, paragraph, table, row):
    document = _docx(data)
    paras = document.paragraphs
    tables = document.tables
    if paragraph is not None:
        text = paras[_index(paragraph, len(paras), "paragraph")].text
        return {"locator_type": "paragraph", "paragraph": paragraph, "text": text,
                "total_paragraphs": len(paras)}
    if table is None:
        needle = query.casefold()
        for number, para in enumerate(paras, 1):
            if needle in para.text.casefold():
                return {"locator_type": "paragraph", "paragraph": number, "text": para.text,
                        "total_paragraphs": len(paras)}
        table = next((number for number, item in enumerate(tables, 1)
                      if any(needle in cell.casefold() for line in _rows(item) for cell in line)), None)
        if table is None:
            raise tx.TransactionError("LOCATOR_UNRESOLVED")
    rows = _rows(tables[_index(table, len(tables), "table")])
    result = {"locator_type": "table", "table": table, "rows": rows, "total_tables": len(tables)}
    if row is not None:
        result.update(rows=[rows[_index(row, len(rows), "row")]], row=row)
    return result


def parse(suffix, operation, data, *args):
    """Use an installed parser runtime when the CLI interpreter lacks native bindings."""
    import importlib.util
    import json
    import os
    from pathlib import Path
    import subprocess

    package = "pypdf" if suffix == ".pdf" else "docx"
    functions = {"extract": lambda: extract(suffix, data), "pdf_locate": lambda: pdf_locate(data, *args),
                 "docx_locate": lambda: docx_locate(data, *args)}
    if importlib.util.find_spec(package):
        return functions[operation]()
    runtime = Path(os.environ.get("KB_PARSER_PYTHON") or sys.executable)
    if not runtime.is_file():
        raise tx.TransactionError("PARSER_RUNTIME_UNAVAILABLE")
    code = """
import json
import sys
import pdf_docx_locator as locator
suffix, operation, args = json.loads(sys.argv[1])
data = sys.stdin.buffer.read()
try:
    if operation == "extract":
        result = locator.extract(suffix, data)
    else:
        result = getattr(locator, operation)(data, *args)
except locator.tx.TransactionError as exc:
    print(json.dumps({"error": str(exc)}))
else:
    print(json.dumps({"result": result}))
"""
    completed = subprocess.run([str(runtime), "-c", code, json.dumps([suffix, operation, args])],
                               input=data, cwd=Path(__file__).resolve().parent,
                               capture_output=True, timeout=90, check=False,
                               env={**os.environ, "PYTHONPATH": str(Path(tx.__file__).resolve().parent)})
    if completed.returncode:
        raise tx.TransactionError("PARSER_ERROR")
    output = json.loads(completed.stdout)
    if "error" in output:
        raise tx.TransactionError(output["error"])
    return output["result"]
