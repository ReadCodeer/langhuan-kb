# Operations (English)

## Data root and source

- `KB_ROOT` (default `~/knowledge`) contains raw copies, FTS, state, and optional zvec indexes. Never commit it.
- `KB_SOURCE` (default `~/knowledge-source`) is the read-only source directory scanned by `sync.py`.
- `sync.py` is the single writer. MCP clients and read-only CLIs must not edit or rebuild the data root.

## First run

```bash
KB_ROOT="$HOME/knowledge" \
KB_SOURCE="$HOME/knowledge-source" \
PYTHONPATH=src/kb_service \
.venv/bin/python src/kb_service/sync.py --init
```

`--init` refuses a non-empty root, creates the minimal state/denylist and an empty FTS generation, then performs the first sync. Use `sync.py` without `--init` afterwards.

Supported source extensions are `.txt`, `.sql`, `.csv`, `.xml`, `.md`, `.pdf`, and `.docx`. `.icloud` placeholders are reported as `SOURCE_FILE_NOT_DOWNLOADED`; such a scan is incomplete and cannot advance delete tombstones. On macOS, download the file (for example with `brctl download`) before retrying.

Optional `$KB_ROOT/.source_policy.json`:

```json
{"exclude_dirs": [".DocumentRevisions"]}
```

Optional `$KB_ROOT/.classification.json` replaces the bundled legacy classification-directory list used by FTS and poison scans.

## Service installation (macOS)

```bash
scripts/install-service.sh --with-zvec   # or --no-zvec
scripts/install-service.sh --init        # initialize an empty KB_ROOT first
scripts/uninstall-service.sh
```

The installer uses `KB_ROOT`, `KB_SOURCE`, `KB_PYTHON`, and `KB_ZG_BINARY`. Run it from a normal Terminal, not from inside the Hermes gateway. It registers macOS LaunchAgents only and never deletes data. Linux and Windows service scheduling are out of scope.

## zvec and FTS-only mode

`zvec-grep` (`zg`) is optional. Without it, `kb_search` defaults to `exact`, and maintenance skips zvec automatically when `KB_ZVEC_ENABLED=auto` and neither `zg` nor a zvec index exists.

For FTS-only health checks:

```bash
KB_ROOT="$HOME/knowledge" \
KB_SOURCE="$HOME/knowledge-source" \
PYTHONPATH=src/kb_service \
.venv/bin/python src/kb_service/kb_access_check.py --no-zvec
```

Optional zvec variables: `KB_ZVEC_EMBEDDING` (default `local/qwen3-embedding-0.6b`), `KB_ZVEC_EMBEDDING_CONCURRENCY`, `KB_ZVEC_DAEMON_LOG`, and `KB_ZVEC_LOG_DIR`.

`zvec_supervisor.py` owns `zg server run --listen 127.0.0.1:7999` as a child process and probes `/healthz` and the MCP endpoint.

## Health checks

```bash
KB_ROOT="$HOME/knowledge" \
KB_SOURCE="$HOME/knowledge-source" \
.venv/bin/python src/kb_service/kb_access_check.py --json
```

```bash
KB_ROOT="$HOME/knowledge" .venv/bin/python \
  src/kb_service/zvec_supervisor.py --check
```

## Backup and recovery

- Back up `KB_ROOT`; never commit it.
- Stop the writer before a cold copy for a consistent snapshot.
- To roll back, point `KB_ROOT` back to a previous copy and restart the MCP client.
- Schema migration notes are in `docs/MIGRATION.md`.

If `kb_search` or `kb_fetch` returns `KB_UNAVAILABLE`, check the data root, `.sync.lock`, `.sync_state.json`, FTS generation, and parser dependencies (`pypdf`/`python-docx` or `KB_PARSER_PYTHON`).

`build_fts_index.py --bootstrap` rebuilds a missing FTS generation from raw files and `.sync_state.json` after a restore; it does not scan `KB_SOURCE`.
