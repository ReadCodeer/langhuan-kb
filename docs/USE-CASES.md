# Use cases

## 1. Content recall over iCloud documents

Point `KB_SOURCE` at a local iCloud folder. `sync.py` maintains a single-writer
FTS index; agents use `kb_search` with `scope=main`, `corpus`, or `all`.

Best for: finding known phrases, Chinese business terminology, SQL identifiers,
and documents whose exact location matters.

## 2. Evidence fetch for an agent answer

An agent calls `kb_search` for candidates, then `kb_fetch` with one locator:

- line range for Markdown/text
- page for PDF
- paragraph/table/row for DOCX
- query/anchor/chunk

`kb_fetch` verifies manifest, source/raw/indexed hashes, generation, and
locator before returning the excerpt. It returns an error instead of silently
returning stale content.

## 3. Shared read-only knowledge across agent clients

Point Claude Desktop, Cursor, Codex, Hermes, or another stdio MCP client at the
same local server. Clients share the dataset but cannot rebuild or mutate it.
Only `sync.py` writes.

## 4. Scheduled macOS maintenance

`scripts/install-service.sh` registers LaunchAgents for nightly sync and
maintenance, plus an optional zvec supervisor. The installer is opt-in and
does not delete data. `scripts/uninstall-service.sh` removes only registration.

## 5. Auditing whether a retrieved answer is traceable

Useful when an answer must point back to a line/page/paragraph rather than an
opaque similarity score. This is useful for technical docs, rules, runbooks,
and contract-related reference material.

## Not a good fit

- Multi-user permissions and collaboration
- Web UI or hosted RAG platform
- iCloud document editing/write-back
- Windows/Linux service scheduling
- OCR-heavy scanned PDF pipelines
- Large graph/RAG platforms with PostgreSQL/Neo4j/Docker

For unsupported formats (XLSX, PPTX, scanned PDF), convert or extend the
source pipeline deliberately rather than silently indexing raw bytes.
