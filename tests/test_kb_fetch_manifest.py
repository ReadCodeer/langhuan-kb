import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SERVICE = Path(__file__).resolve().parents[1] / "src" / "kb_service"
FETCH = SERVICE / "kb_fetch.py"
SYNC = SERVICE / "sync.py"
BUILD = SERVICE / "build_fts_index.py"


class FetchManifestPathTest(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.root = Path(self.td.name) / "kb"
        self.source = Path(self.td.name) / "source"
        self.source.mkdir()
        (self.source / "a.txt").write_text("hello\nworld\n", encoding="utf-8")
        env = {**os.environ, "KB_ROOT": str(self.root), "KB_SOURCE": str(self.source)}
        p = subprocess.run([sys.executable, str(SYNC), "--init"], env=env,
                           capture_output=True, text=True, timeout=120)
        if p.returncode:
            raise AssertionError(p.stderr or p.stdout)
        self.db_path = self.root / "fts_index.db"

    def tearDown(self):
        self.td.cleanup()

    def set_manifest_path(self, path):
        with sqlite3.connect(self.db_path) as db:
            db.execute("UPDATE kb_source_manifest SET document_path=?", (path,))

    def run_fetch(self, path="raw_text/a.txt.txt", scope="main", line_start=1, line_end=1):
        env = os.environ.copy()
        env["KB_ROOT"] = str(self.root)
        env["HERMES_KB_ROOT"] = str(self.root)
        env["KB_SOURCE"] = str(self.source)
        env["HERMES_KB_SOURCE"] = str(self.source)
        command = [sys.executable, str(FETCH), "--path", path,
                   "--line-start", str(line_start), "--line-end", str(line_end), "--json"]
        if scope != "main":
            command.extend(["--scope", scope])
        return subprocess.run(
            command, env=env, capture_output=True, text=True, timeout=30,
        )

    def add_direct_documents(self):
        classified = self.root / "业务模式"
        corpus = self.root / "kb_corpus"
        classified.mkdir(exist_ok=True)
        corpus.mkdir(exist_ok=True)
        (classified / "b.md").write_text("# Classified\n\nclassified body\n", encoding="utf-8")
        (corpus / "c.md").write_text("# Corpus\n\ncorpus body\n", encoding="utf-8")
        env = {**os.environ, "KB_ROOT": str(self.root), "KB_SOURCE": str(self.source)}
        p = subprocess.run([sys.executable, str(BUILD)], env=env,
                           capture_output=True, text=True, timeout=60)
        self.assertEqual(p.returncode, 0, p.stderr or p.stdout)

    def add_structured_projection(self):
        (self.root / "structured_text").mkdir(exist_ok=True)
        (self.root / "flowable-models").mkdir(exist_ok=True)
        (self.root / "flowable-models" / "PA99.xml").write_text(
            "<process id='PA99'/>", encoding="utf-8")
        projection = self.root / "structured_text" / "projection.md"
        projection.write_text(
            "---\n"
            "title: Structured asset PA99.xml\n"
            "source_path: flowable-models/PA99.xml\n"
            "source_type: structured\n"
            "---\n\n"
            "structured projection body\n",
            encoding="utf-8",
        )
        (self.root / "structured_projection_manifest.json").write_text(json.dumps([
            {"source_path": "flowable-models/PA99.xml",
             "projection": "structured_text/projection.md",
             "type": ".xml", "chars": len(projection.read_text(encoding="utf-8"))},
        ]), encoding="utf-8")
        env = {**os.environ, "KB_ROOT": str(self.root), "KB_SOURCE": str(self.source)}
        p = subprocess.run([sys.executable, str(BUILD)], env=env,
                           capture_output=True, text=True, timeout=60)
        self.assertEqual(p.returncode, 0, p.stderr or p.stdout)

    def test_manifest_path_under_current_root_succeeds(self):
        p = self.run_fetch()
        self.assertEqual(p.returncode, 0, p.stderr or p.stdout)
        data = json.loads(p.stdout)
        self.assertTrue(data["locator_verified"])
        self.assertTrue(data["source_verified"])

    def test_manifest_path_from_old_root_is_rejected(self):
        self.set_manifest_path("/tmp/old-kb/raw_text/a.txt.txt")
        p = self.run_fetch()
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("DOCUMENT_NOT_PUBLISHED", p.stderr + p.stdout)

    def test_tampered_raw_text_is_rejected(self):
        (self.root / "raw_text" / "a.txt.txt").write_text("tampered\n", encoding="utf-8")
        p = self.run_fetch()
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("STALE_CONTENT", p.stderr + p.stdout)

    def test_tampered_source_text_is_rejected(self):
        (self.source / "a.txt").write_text("source changed\n", encoding="utf-8")
        p = self.run_fetch()
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("STALE_CONTENT", p.stderr + p.stdout)

    def test_classified_markdown_fetch_succeeds_with_manifest_hashes(self):
        self.add_direct_documents()
        p = self.run_fetch("业务模式/b.md")
        self.assertEqual(p.returncode, 0, p.stderr or p.stdout)
        data = json.loads(p.stdout)
        self.assertTrue(data["locator_verified"])
        self.assertTrue(data["path_verified"])
        self.assertTrue(data["content_verified"])
        self.assertTrue(data["source_verified"])
        self.assertIn("Classified", data["snippet"])

    def test_corpus_markdown_fetch_succeeds_with_corpus_scope(self):
        self.add_direct_documents()
        p = self.run_fetch("kb_corpus/c.md", "corpus")
        self.assertEqual(p.returncode, 0, p.stderr or p.stdout)
        data = json.loads(p.stdout)
        self.assertTrue(data["locator_verified"])
        self.assertTrue(data["content_verified"])
        self.assertEqual(data["path"], "kb_corpus/c.md")

    def test_tampered_classified_markdown_is_rejected(self):
        self.add_direct_documents()
        (self.root / "业务模式" / "b.md").write_text("tampered\n", encoding="utf-8")
        p = self.run_fetch("业务模式/b.md")
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("STALE_CONTENT", p.stderr + p.stdout)

    def test_structured_projection_is_fetchable_with_manifest_hashes(self):
        self.add_structured_projection()
        p = self.run_fetch("structured_text/projection.md", line_start=7, line_end=7)
        self.assertEqual(p.returncode, 0, p.stderr or p.stdout)
        data = json.loads(p.stdout)
        self.assertTrue(data["locator_verified"])
        self.assertTrue(data["content_verified"])
        self.assertTrue(data["source_verified"])
        self.assertIn("structured projection body", data["snippet"])

    def test_denied_structured_source_hides_projection_from_fetch_and_index(self):
        self.add_structured_projection()
        deny_path = self.root / ".kb_denylist.json"
        deny = json.loads(deny_path.read_text(encoding="utf-8"))
        deny["paths"].append("flowable-models/PA99.xml")
        deny_path.write_text(json.dumps(deny), encoding="utf-8")
        env = {**os.environ, "KB_ROOT": str(self.root), "KB_SOURCE": str(self.source)}
        p = subprocess.run([sys.executable, str(BUILD)], env=env,
                           capture_output=True, text=True, timeout=60)
        self.assertEqual(p.returncode, 0, p.stderr or p.stdout)
        with sqlite3.connect(self.db_path) as db:
            count = db.execute(
                "SELECT count(*) FROM kb_source_manifest WHERE document_path=?",
                (str(self.root / "structured_text" / "projection.md"),),
            ).fetchone()[0]
        self.assertEqual(count, 0)
        p = self.run_fetch("structured_text/projection.md")
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("DENIED_BY_VISIBILITY", p.stderr + p.stdout)

    def test_raw_text_without_parse_status_still_requires_source_mapping(self):
        state_path = self.root / ".sync_state.json"
        state = json.loads(state_path.read_text(encoding="utf-8"))
        state["parse_status"] = {}
        state_path.write_text(json.dumps(state), encoding="utf-8")
        p = self.run_fetch()
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("SOURCE_VERSION_UNVERIFIED", p.stderr + p.stdout)


if __name__ == "__main__":
    unittest.main()
