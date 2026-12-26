# MCP client configuration

`langhuan-kb` exposes one stdio MCP server named **`langhuan`** with two tools:

```text
kb_search  exact / semantic / hybrid search
kb_fetch   verified excerpt by locator
```

## Generic stdio configuration

Use absolute paths; the example assumes the repository and data root are local:

```json
{
  "mcpServers": {
    "langhuan": {
      "command": "/ABS/PATH/langhuan-kb/.venv/bin/python",
      "args": [
        "/ABS/PATH/langhuan-kb/src/kb_service/kb_mcp.py",
        "--kb-root", "/ABS/PATH/knowledge",
        "--source-root", "/ABS/PATH/knowledge-source"
      ]
    }
  }
}
```

Equivalent installed entry point:

```json
{
  "command": "/ABS/PATH/langhuan-kb/.venv/bin/langhuan-mcp",
  "args": [
    "--kb-root", "/ABS/PATH/knowledge",
    "--source-root", "/ABS/PATH/knowledge-source"
  ]
}
```

Put this object in the MCP client's `mcpServers` section (Claude Desktop, Cursor,
Hermes, or any client that supports stdio MCP). Check the client's own config
location; this repository does not write client config files.

`--cli-dir` is optional and defaults to the installed package directory.
`--kb-root` and `--source-root` default to `KB_ROOT` / `KB_SOURCE`, or
`~/knowledge` / `~/knowledge-source`.

## Tool examples

Search:

```json
{
  "query": "纾困贷",
  "mode": "hybrid",
  "scope": "main",
  "limit": 5,
  "domain": "信贷核心流程",
  "stability": "高"
}
```

`domain` and `stability` are optional frontmatter filters.

Fetch by line range:

```json
{
  "path": "raw_text/example.txt",
  "line_start": 1,
  "line_end": 3
}
```

Fetch by PDF page:

```json
{
  "path": "raw_pdf/sample.pdf.txt",
  "page": 1
}
```

`kb_fetch` requires **exactly one** of `query`, `anchor`, `line_start`,
`chunk`, `page`, `paragraph`, or `table`. `line_end` may accompany
`line_start`; `row` may accompany `table`.

## Error codes

Common tool errors:

| Code | Meaning |
|---|---|
| `INVALID_ARGUMENTS` | Schema validation failed |
| `INVALID_LOCATOR` | Missing or conflicting fetch locator |
| `INVALID_PATH` | Path traversal / hidden path rejected by the MCP adapter |
| `DENIED_BY_VISIBILITY` | Path is denied or tombstoned |
| `DOCUMENT_NOT_PUBLISHED` | Path is not in the current manifest |
| `LOCATOR_UNRESOLVED` | Locator did not match or was not verified |
| `LOCATOR_OUT_OF_RANGE` | Page / paragraph / table index out of range |
| `STALE_CONTENT` | Expected content hash does not match |
| `KB_UNAVAILABLE` | Data root, state, or lock unavailable |
| `KB_OUTPUT_LIMIT` | Response exceeded the MCP output limit |

The MCP server is read-only. It does not rebuild indexes or modify the data
root; run `sync.py` or the nightly wrapper separately as the single writer.
