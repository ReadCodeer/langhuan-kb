import json
import os
import sys
import unittest
from pathlib import Path
from unittest import mock

SERVICE = Path(__file__).resolve().parents[1] / "src" / "kb_service"
sys.path.insert(0, str(SERVICE))

import kb_mcp  # noqa: E402


class KbMcpTest(unittest.TestCase):
    def test_clean_path_rejects_missing_and_traversal(self):
        self.assertEqual(kb_mcp.clean_path("raw_text/a.txt"), "raw_text/a.txt")
        with self.assertRaises(kb_mcp.ToolError):
            kb_mcp.clean_path("../secret")
        with self.assertRaises(kb_mcp.ToolError):
            kb_mcp.clean_path("raw_text/.hidden")

    def test_cli_arguments_requires_one_locator(self):
        self.assertEqual(
            kb_mcp.cli_arguments("kb_fetch", {"path": "raw_text/a.txt", "line_start": 1}),
            ["--json", "--path=raw_text/a.txt", "--line-start=1"],
        )
        with self.assertRaises(kb_mcp.ToolError):
            kb_mcp.cli_arguments("kb_fetch", {"path": "raw_text/a.txt", "line_start": 1, "query": "x"})

    def test_search_arguments_pass_domain_and_stability(self):
        self.assertEqual(
            kb_mcp.cli_arguments("kb_search", {"query": "x", "domain": "信贷", "stability": "高"}),
            ["--json", "--query=x", "--domain=信贷", "--stability=高"],
        )

    def test_check_result_rewrites_absolute_search_paths(self):
        root = Path("/tmp/kb-root")
        body = json.dumps({"results": [{"path": str(root / "raw_text" / "a.txt")}]}).encode()
        data = kb_mcp.check_result("kb_search", 0, body, b"", root)
        self.assertEqual(data["results"][0]["path"], "raw_text/a.txt")

    def test_cli_defaults_use_environment_and_package_dir(self):
        with mock.patch.dict(
                os.environ,
                {"KB_ROOT": "/tmp/kb-root", "KB_SOURCE": "/tmp/kb-source"}):
            args = kb_mcp.build_parser().parse_args([])
        self.assertEqual(args.kb_root, Path("/tmp/kb-root"))
        self.assertEqual(args.source_root, Path("/tmp/kb-source"))
        self.assertEqual(args.cli_dir, SERVICE)

    def test_check_result_requires_verified_fetch_locator(self):
        body = json.dumps({"locator_verified": False}).encode()
        with self.assertRaises(kb_mcp.ToolError):
            kb_mcp.check_result("kb_fetch", 0, body, b"", Path("/tmp/kb-root"))


if __name__ == "__main__":
    unittest.main()
