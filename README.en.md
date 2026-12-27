# langhuan-kb

**Langhuan / 琅嬛** — a local-first, read-only knowledge service for agents.

[中文](README.md) | English

`langhuan-kb` turns a local or iCloud document tree into a small, inspectable
knowledge service. It keeps documents, indexes, and state outside the
repository, exposes only two read-only MCP tools (`kb_search` / `kb_fetch`),
and uses one writer (`sync.py`) with transactional publication.

**Platform:** macOS (designed around iCloud Drive). Linux and Windows service
scheduling are not supported.

## Why another knowledge base?

Most "MCP + files" tools return fuzzy snippets. Langhuan is built around
**evidence, not just similarity**:

- `sync.py` is a single writer; readers fail closed.
- `kb_fetch` verifies manifest, source hash, raw hash, indexed hash, and an
  explicit locator before returning content.
- Locators include line ranges, PDF pages, DOCX paragraphs/tables/rows, query
  matches, chunks, and expected content hashes.
- It is intentionally small: SQLite FTS5 plus optional `zvec-grep`; no server,
  Docker, Redis, or cloud account.

It is a focused personal tool, not a general RAG platform or a multi-user
service.

## Features

- Local-first data root (`KB_ROOT`, default `~/knowledge`).
- Read-only MCP stdio server named `langhuan`.
- One transactional writer; tombstones, visibility checks, and path validation.
- FTS5 exact search plus optional `zvec-grep` semantic/hybrid search.
- PDF/DOCX parsing with `pypdf` and `python-docx`.
- macOS LaunchAgent installer and uninstaller.
- Hermetic synthetic tests, CI, and a no-data demo.

## Requirements

- Python **3.11+**
- macOS for the optional LaunchAgent service installer
- Optional: `zvec-grep` (`zg`) for semantic/hybrid search
  - `brew install zvec-grep` or npm `@zvec/zvec-grep`
  - `KB_ZG_BINARY` defaults to `/opt/homebrew/bin/zg`
  - model cache defaults to `~/.zvec-grep/models`

## Install

Using `uv`:

```bash
uv venv --python 3.11 .venv
uv pip install --python .venv/bin/python -r requirements.lock
uv pip install --python .venv/bin/python -e . --no-deps
```

Using standard Python tooling:

```bash
python3.11 -m venv .venv
.venv/bin/python -m pip install -r requirements.lock
.venv/bin/python -m pip install -e . --no-deps
```

The package exposes `langhuan-mcp`. Direct scripts in `src/kb_service/` remain
supported.

## Quickstart

Try the synthetic demo first; it needs no private data:

```bash
bash scripts/demo.sh
```

For a real source directory:

```bash
export KB_ROOT="$HOME/knowledge"
export KB_SOURCE="$HOME/knowledge-source"   # any local/iCloud directory

PYTHONPATH=src/kb_service .venv/bin/python src/kb_service/sync.py --init
PYTHONPATH=src/kb_service .venv/bin/python src/kb_service/sync.py
PYTHONPATH=src/kb_service .venv/bin/python src/kb_service/kb_search.py \
  --query "keyword" --mode exact --scope main --limit 5 --json
```

MCP server:

```bash
.venv/bin/python src/kb_service/kb_mcp.py \
  --kb-root "$HOME/knowledge" \
  --source-root "$HOME/knowledge-source"
```

See [docs/MCP-CLIENTS.md](docs/MCP-CLIENTS.md) for client configuration.

## FTS-only mode

`zvec-grep` is optional. With no `zg` installed, `kb_search` defaults to
`exact`; maintenance skips zvec automatically. Use:

```bash
KB_ZVEC_ENABLED=0 \
KB_ROOT="$HOME/knowledge" \
KB_SOURCE="$HOME/knowledge-source" \
PYTHONPATH=src/kb_service \
.venv/bin/python src/kb_service/kb_access_check.py --no-zvec
```

## macOS service

```bash
scripts/install-service.sh --with-zvec   # or --no-zvec
scripts/uninstall-service.sh
```

The installer writes `~/Library/LaunchAgents/ai.langhuan.kb.plist` and,
optionally, `ai.langhuan.kb.zvec.plist`. It must be run from a normal Terminal.

## Data boundary

The repository contains code, tests, docs, and synthetic fixtures only. Never
commit business documents, PDFs/DOCX, `raw_*`, `fts_index.db`, `.zvec-grep/`,
`.sync_state.json`, `.env`, credentials, or real source paths.

## Documentation

- [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) — components and data boundary
- [docs/OPERATIONS.en.md](docs/OPERATIONS.en.md) — first run, scheduling, health, recovery
- [docs/ICLOUD-QUICKSTART.md](docs/ICLOUD-QUICKSTART.md) — iCloud-first walkthrough
- [docs/RECALL.md](docs/RECALL.md) — search modes, ranking, locators, evaluation
- [docs/USE-CASES.md](docs/USE-CASES.md) — concrete use cases and non-goals
- [docs/FAQ.md](docs/FAQ.md) — common privacy/iCloud/zvec questions
- [docs/BENCHMARK.md](docs/BENCHMARK.md) — local synthetic retrieval baseline
- [docs/V1-READINESS.md](docs/V1-READINESS.md) — observation-period gates and metrics
- [docs/EVALUATION.md](docs/EVALUATION.md) — real retrieval evaluation protocol
- [docs/FAULT-INJECTION-MATRIX.md](docs/FAULT-INJECTION-MATRIX.md) — fault-injection coverage matrix
- [docs/DIAGNOSTICS.md](docs/DIAGNOSTICS.md) — diagnostic redaction guidance
- [docs/ICLOUD-ACCEPTANCE.md](docs/ICLOUD-ACCEPTANCE.md) — read-only iCloud acceptance record
- [docs/RELEASE-CHECKLIST.md](docs/RELEASE-CHECKLIST.md) — pre-release verification
- [docs/MCP-CLIENTS.md](docs/MCP-CLIENTS.md) — client examples and tool errors
- [docs/UNINSTALL.en.md](docs/UNINSTALL.en.md) — package, client, service, data cleanup
- [docs/MIGRATION.md](docs/MIGRATION.md) — data-root migration notes

## Tests

```bash
env -u KB_ROOT -u HERMES_KB_ROOT \
  PYTHONPATH=src/kb_service \
  .venv/bin/python -m unittest discover -s tests
```

## License

MIT. See [LICENSE](LICENSE).
