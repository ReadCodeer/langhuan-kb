import json
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
SCRIPT = REPO / "scripts" / "migrate-kb-root.py"


class MigrateKbRootTest(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.db = Path(self.td.name) / "fts_index.db"
        with sqlite3.connect(self.db) as conn:
            conn.execute("CREATE TABLE kb_source_manifest (document_path TEXT)")
            conn.execute("CREATE TABLE documents (file_path TEXT)")
            conn.executemany("INSERT INTO kb_source_manifest VALUES (?)", [
                ("/old/kb/raw_text/a.txt.txt",),
                ("/old/kb/raw_text/b.txt.txt",),
            ])
            conn.executemany("INSERT INTO documents VALUES (?)", [
                ("/old/kb/raw_text/a.txt.txt",),
                ("/other/root/c.txt",),
            ])

    def tearDown(self):
        self.td.cleanup()

    def run_script(self, *args):
        p = subprocess.run([sys.executable, str(SCRIPT), "--db", str(self.db),
                            "--old-root", "/old/kb", "--new-root", "/new/kb", *args],
                           capture_output=True, text=True, timeout=60)
        return p, json.loads(p.stdout) if p.stdout.strip().startswith("{") else None

    def test_preview_is_read_only(self):
        p, data = self.run_script()
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(data["matching"]["kb_source_manifest.document_path"], 2)
        with sqlite3.connect(self.db) as conn:
            self.assertEqual(conn.execute(
                "SELECT document_path FROM kb_source_manifest LIMIT 1").fetchone()[0],
                "/old/kb/raw_text/a.txt.txt")

    def test_apply_migrates_only_old_root_paths(self):
        p, data = self.run_script("--apply")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(data["remaining"], {
            "kb_source_manifest.document_path": 0,
            "documents.file_path": 0,
        })
        self.assertTrue(Path(data["backup"]).is_file())
        with sqlite3.connect(self.db) as conn:
            paths = [row[0] for row in conn.execute(
                "SELECT document_path FROM kb_source_manifest ORDER BY document_path")]
            self.assertEqual(paths, ["/new/kb/raw_text/a.txt.txt", "/new/kb/raw_text/b.txt.txt"])
            self.assertEqual(conn.execute("SELECT file_path FROM documents WHERE file_path LIKE '/other/%'").fetchone()[0], "/other/root/c.txt")


if __name__ == "__main__":
    unittest.main()
