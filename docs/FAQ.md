# FAQ

## Does langhuan-kb upload my documents?

No. The service reads a local directory (`KB_SOURCE`) and writes only to
`KB_ROOT`. It has no hosted backend, telemetry, or cloud API dependency.

## Does it modify iCloud files?

No. `KB_SOURCE` is read-only input. The project does not write back to iCloud
or edit source documents. Deletions are represented as tombstones in the local
data root after an observation window.

## Why macOS/iCloud only?

The project targets a focused personal workflow: macOS document trees,
especially iCloud Drive, plus MCP agents. Linux/Windows service scheduling is
intentionally out of scope.

## Do I need zvec-grep?

No. FTS5 exact search works without it. `zvec-grep` adds optional semantic and
hybrid retrieval. Without `zg`, `kb_search` defaults to `exact` and maintenance
skips zvec.

## How do I verify a fetch?

Use `kb_fetch` with a line/page/paragraph/table locator. The response includes
`locator_verified`, `path_verified`, `content_verified`, and `source_verified`.
If a source, raw copy, or index generation is stale, the command fails closed.

## Can I move `KB_ROOT` to another disk/machine?

Copy the data root, then use `scripts/migrate-kb-root.py` (preview first,
`--apply` only after reviewing) to rewrite absolute paths in
`fts_index.db`. See `docs/MIGRATION.md`.

## What about scanned PDFs or XLSX/PPTX?

The current source pipeline supports text-like extensions, PDF, and DOCX.
Scanned PDFs need OCR separately; XLSX/PPTX are not indexed. These are
intentional current limits, not silent behavior.
