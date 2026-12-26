import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

SERVICE = Path(__file__).resolve().parents[1] / "src" / "kb_service"
SYNC = SERVICE / "sync.py"
MCP = SERVICE / "kb_mcp.py"


class McpStdioTest(unittest.IsolatedAsyncioTestCase):
    async def test_initialize_list_tools_and_search(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td) / "kb"
            source = Path(td) / "source"
            source.mkdir()
            (source / "a.txt").write_text("纾困贷 MCP 集成测试\n", encoding="utf-8")
            env = {**os.environ, "KB_ROOT": str(root), "KB_SOURCE": str(source)}
            p = subprocess.run([sys.executable, str(SYNC), "--init"], env=env,
                               capture_output=True, text=True, timeout=120)
            self.assertEqual(p.returncode, 0, p.stderr or p.stdout)

            params = StdioServerParameters(
                command=sys.executable,
                args=[str(MCP), "--kb-root", str(root),
                      "--cli-dir", str(SERVICE), "--source-root", str(source)],
                env={**env, "PYTHONPATH": str(SERVICE)},
            )
            async with stdio_client(params) as (read, write):
                async with ClientSession(read, write) as session:
                    init = await session.initialize()
                    self.assertEqual(init.server_info.name, "langhuan")
                    tools = await session.list_tools()
                    self.assertEqual({t.name for t in tools.tools}, {"kb_search", "kb_fetch"})
                    result = await session.call_tool(
                        "kb_search", {"query": "纾困贷", "mode": "exact", "scope": "main"})
                    self.assertFalse(result.is_error)
                    data = result.structured_content or {}
                    self.assertGreaterEqual(data.get("count", 0), 1)
                    self.assertEqual(data["results"][0]["key"], "raw_text/a.txt.txt")

                    fetched = await session.call_tool(
                        "kb_fetch", {"path": "raw_text/a.txt.txt", "line_start": 1})
                    self.assertFalse(fetched.is_error, fetched.content)
                    fetched_data = fetched.structured_content or {}
                    self.assertTrue(fetched_data.get("locator_verified"))
                    self.assertIn("纾困贷", fetched_data.get("snippet", ""))


if __name__ == "__main__":
    unittest.main()
