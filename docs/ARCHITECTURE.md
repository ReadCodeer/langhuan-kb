# Architecture

## Components

```text
MCP clients (Claude Desktop, Codex, Cursor, Hermes, other harnesses)
        |
   src/kb_service/kb_mcp.py   (stdio MCP, read-only)
        |
   src/kb_service/kb_search.py / kb_fetch.py / query.py
        |
   KB_ROOT  (raw copies, FTS5 index, optional zvec, state)
        ^
   src/kb_service/sync.py     (single writer)
   kb_service/kb_poison_scan.py / kb_zvec_policy.py / maintenance
```

## Data boundary

- **Code**: this repository.
- **Data**: `KB_ROOT` (default `~/knowledge`), never tracked.
- **Source**: `KB_SOURCE` (default `~/knowledge-source`), read by `sync.py` only.
- **Single writer**: `sync.py`; MCP clients and read tools are read-only.
- **Publication**: raw copies, FTS generation, and `.sync_state.json` are
  published through a journal; readers fail closed on mismatch or lock state.
- **Optional policy**: `KB_ROOT/.zvec_policy.json`,
  `KB_ROOT/.kb_access_probes.json`, `KB_ROOT/.source_policy.json`, and
  `KB_ROOT/.classification.json` live in the data root, not in source.
- **First run**: `sync.py --init` creates an empty generation and performs the
  first scan; normal `sync.py` requires an existing generation.
- **Cloud placeholders**: `.icloud` files are reported as
  `SOURCE_FILE_NOT_DOWNLOADED`; incomplete scans cannot mark source files as
  deleted.

## Retrieval path

1. `kb_search` calls `query.py` for FTS exact results.
2. For `semantic`/`hybrid`, it calls `zg query` against the main and/or corpus
   index, then fuses ranked results with RRF and a small authority prior.
   Structured projections under `structured_text/` are returned as the
   fetchable `path` while their original asset remains available as
   `source_path`; exact and semantic paths share the same key for fusion.
3. `kb_fetch` first verifies the path against the current manifest and
   visibility policy, then verifies source/raw content hashes and the optional
   locator (line range, PDF page, DOCX paragraph/table/row, chunk, query).
4. `kb_mcp.py` validates input schemas, strips hidden/traversal paths, and maps
   child-process failures to stable error codes.

## Storage

- `fts_index.db`: SQLite FTS5 `documents`, `documents_fts`,
  `kb_source_manifest`, and `kb_meta` tables.
- `.sync_state.json`: generation, per-source status, tombstones, parse status.
- `raw_text/`, `raw_pdf/`, `raw_word/`, `structured_text/`, `kb_corpus/`:
  published text and source copies. Structured Markdown projections are
  included in the FTS/source manifest alongside zvec, so a semantic hit can be
  verified and fetched without bypassing hash and visibility checks.
- `.kb_transaction_history/`: writer journal/recovery history.
- Optional zvec: `.zvec-grep/` and `kb_corpus/.zvec-grep/` with manifests and
  coverage metadata.

## Compatibility

- `KB_ROOT` / `KB_SOURCE` are the canonical names.
- `HERMES_KB_ROOT` / `HERMES_KB_SOURCE` remain a migration fallback for older
  deployments; new installs should use `KB_*`.
- `KB_ZG_BINARY` and `KB_MODEL_CACHE` configure optional zvec.
- `KB_PARSER_PYTHON` optionally selects a parser-capable interpreter when the
  active interpreter lacks `pypdf`/`python-docx`.

## Boundaries and non-goals

- No hosted database, Redis, Docker, or multi-writer coordination.
- No web UI or HTTP API in `0.1`; MCP stdio is the primary interface.
- The repository does not ship data, indexes, credentials, or business content.
- This project is macOS-only for service scheduling (iCloud use case).
