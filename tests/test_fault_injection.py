import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

SERVICE = Path(__file__).resolve().parents[1] / "src" / "kb_service"
SYNC = SERVICE / "sync.py"
FETCH = SERVICE / "kb_fetch.py"
sys.path.insert(0, str(SERVICE))
import kb_transaction as tx  # noqa: E402


class FaultInjectionTest(unittest.TestCase):
    def test_second_writer_receives_kb_busy(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            code = """
import sys, time
from pathlib import Path
sys.path.insert(0, sys.argv[2])
import kb_transaction as tx
with tx.locked(Path(sys.argv[1]), write=True, allow_pending=True):
    print("LOCKED", flush=True)
    time.sleep(10)
"""
            proc = subprocess.Popen(
                [sys.executable, "-c", code, str(root), str(SERVICE)],
                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
            try:
                self.assertEqual(proc.stdout.readline().strip(), "LOCKED")
                with self.assertRaises(tx.TransactionError) as ctx:
                    with tx.locked(root, write=True, allow_pending=True):
                        pass
                self.assertIn("KB_BUSY", str(ctx.exception))
                with self.assertRaises(tx.TransactionError) as ctx:
                    with tx.locked(root, write=False):
                        pass
                self.assertIn("KB_BUSY", str(ctx.exception))
            finally:
                proc.terminate()
                proc.wait(timeout=5)
                if proc.stdout is not None:
                    proc.stdout.close()
                if proc.stderr is not None:
                    proc.stderr.close()

    def test_corrupt_fts_database_is_rejected(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td) / "kb"
            source = Path(td) / "source"
            source.mkdir()
            (source / "a.txt").write_text("纾困贷 损坏测试\n", encoding="utf-8")
            env = {**os.environ, "KB_ROOT": str(root), "KB_SOURCE": str(source)}
            p = subprocess.run([sys.executable, str(SYNC), "--init"], env=env,
                               capture_output=True, text=True, timeout=120)
            self.assertEqual(p.returncode, 0, p.stderr or p.stdout)
            (root / "fts_index.db").write_bytes(b"not a sqlite database")
            p = subprocess.run(
                [sys.executable, str(FETCH), "--path", "raw_text/a.txt.txt",
                 "--line-start", "1", "--json"],
                env=env, capture_output=True, text=True, timeout=60)
            self.assertNotEqual(p.returncode, 0)
            self.assertIn("KB_UNAVAILABLE", p.stderr + p.stdout)

    def test_fetch_during_writer_lock_fails_closed(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td) / "kb"
            source = Path(td) / "source"
            source.mkdir()
            (source / "a.txt").write_text("纾困贷 并发读取测试\n", encoding="utf-8")
            env = {**os.environ, "KB_ROOT": str(root), "KB_SOURCE": str(source)}
            p = subprocess.run([sys.executable, str(SYNC), "--init"], env=env,
                               capture_output=True, text=True, timeout=120)
            self.assertEqual(p.returncode, 0, p.stderr or p.stdout)
            code = f"""
import sys, time
sys.path.insert(0, {str(SERVICE)!r})
import kb_transaction as tx
from pathlib import Path
with tx.locked(Path({str(root)!r}), write=True, allow_pending=True):
    print("LOCKED", flush=True)
    time.sleep(10)
"""
            proc = subprocess.Popen([sys.executable, "-c", code],
                                    stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
            try:
                self.assertEqual(proc.stdout.readline().strip(), "LOCKED")
                p = subprocess.run(
                    [sys.executable, str(FETCH), "--path", "raw_text/a.txt.txt",
                     "--line-start", "1", "--json"],
                    env=env, capture_output=True, text=True, timeout=60)
                self.assertNotEqual(p.returncode, 0)
                self.assertIn("KB_BUSY", p.stderr + p.stdout)
            finally:
                proc.terminate()
                proc.wait(timeout=5)
                if proc.stdout is not None:
                    proc.stdout.close()
                if proc.stderr is not None:
                    proc.stderr.close()


if __name__ == "__main__":
    unittest.main()
