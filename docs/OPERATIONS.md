# Operations

## Data root and source

- `KB_ROOT` (default `~/knowledge`) contains raw copies, FTS, state, and optional
  zvec indexes. It is never committed.
- `KB_SOURCE` (default `~/knowledge-source`) is the read-only source directory
  scanned by `sync.py`.
- `sync.py` is the single writer. MCP clients and all read-only CLIs must not
  rebuild or edit the data root.

## First run

A fresh `KB_ROOT` needs an explicit initialization before normal sync:

```bash
KB_ROOT="$HOME/knowledge" \
KB_SOURCE="$HOME/knowledge-source" \
PYTHONPATH=src/kb_service \
.venv/bin/python src/kb_service/sync.py --init
```

`--init` refuses a non-empty root, creates the minimal state/denylist and an
empty FTS generation, then performs the first sync from `KB_SOURCE`. After
that, use `sync.py` without `--init`.

The source scanner supports `.txt`, `.sql`, `.csv`, `.xml`, `.md`, `.pdf`, and
`.docx`. It treats `.icloud` placeholders as `SOURCE_FILE_NOT_DOWNLOADED`;
such a scan is incomplete and will not advance delete tombstones. On macOS,
download the file (for example with `brctl download`) before retrying.

Optional `$KB_ROOT/.source_policy.json` can hold `{"exclude_dirs": [...]}`
for installation-specific directory names. Only the generic
`.DocumentRevisions` directory is excluded by default.

Optional `$KB_ROOT/.classification.json` can hold `{"dirs": [...]}` to replace
the bundled legacy classification-directory list used by FTS and poison scans.

## Service installation (macOS)

Use the opt-in installer instead of copying plist examples manually:

```bash
scripts/install-service.sh --with-zvec
# Exact-only installation:
scripts/install-service.sh --no-zvec
# Initialize an empty KB_ROOT first:
scripts/install-service.sh --init
```

The installer uses `KB_ROOT`, `KB_SOURCE`, `KB_PYTHON`, and `KB_ZG_BINARY`.
Run it from a normal Terminal, not from inside the Hermes gateway. It only
registers macOS LaunchAgents; it never deletes data. Linux and Windows are not
supported by the service installer.

Remove the registration with:

```bash
scripts/uninstall-service.sh
```

## Nightly schedule

`scripts/kb_nightly.sh` runs:

```text
sync.py -> kb_poison_scan.py -> kb_zvec_policy.py (optional zvec)
```

macOS LaunchAgent examples:

- `scripts/ai.langhuan.kb.plist.example` — daily 03:00 sync + maintenance.
- `scripts/ai.langhuan.kb.zvec.plist.example` — optional zvec supervisor.

They are **macOS-only**, not required for the Python package itself. The project
targets macOS/iCloud; Linux and Windows service scheduling are out of scope.

Use the project virtual environment in `KB_PYTHON`; do not point it at a
system Python that lacks the locked dependencies.

## Prerequisites for zvec

`semantic` and `hybrid` search require `zg` from `zvec-grep`:

```bash
brew install zvec-grep          # macOS
# or: npm install -g @zvec/zvec-grep
export KB_ZG_BINARY="$(command -v zg)"
```

The local `zg` is a separate Apache-2.0 project. It is not bundled here.
Without it, use `--mode exact`; `kb_access_check.py --no-zvec` reports the
FTS-only health status without requiring zvec indexes.

### FTS-only installations

`zvec-grep` is optional. Set `KB_ZVEC_ENABLED=0` (or omit it when `zg` is not
installed) and run:

```bash
KB_ROOT="$HOME/knowledge" \
KB_SOURCE="$HOME/knowledge-source" \
PYTHONPATH=src/kb_service \
.venv/bin/python src/kb_service/kb_access_check.py --no-zvec
```

`kb_search.py` defaults to `hybrid` when `KB_ZG_BINARY` is executable and to
`exact` otherwise. The maintenance script skips zvec automatically when
`KB_ZVEC_ENABLED=auto` and neither `zg` nor an existing zvec index is present.

For zvec-capable installations, optional variables are `KB_ZVEC_EMBEDDING`,
`KB_ZVEC_EMBEDDING_CONCURRENCY`, `KB_ZVEC_DAEMON_LOG`, and `KB_ZVEC_LOG_DIR`.

### Exact search backend

The default exact backend is `auto`: use the optional FTS5 trigram table when
available, otherwise fall back to compatibility grep. New indexes include the
trigram table for single-token queries of at least three characters:

```bash
KB_EXACT_BACKEND=auto      # default: trigram when available, otherwise grep
KB_EXACT_BACKEND=trigram   # require trigram when eligible
KB_EXACT_BACKEND=grep      # force compatibility path
```

Queries shorter than three characters, queries containing whitespace or `|`,
and old indexes without the trigram table fall back to grep. The exact backend
does not affect `kb_fetch` evidence verification or the single-writer sync
transaction.

The optional zvec maintenance script invalidates `.zvec_state.json` before
rebuilding and only writes `status=ready` after both main and corpus runs
succeed. Semantic queries fail closed on `rebuilding`, stale generation, stale
policy version, or missing state; exact search remains available.

`zvec_supervisor.py` owns `zg server run --listen 127.0.0.1:7999` as a child
process, probes `/healthz` every 30 seconds, and probes the MCP endpoint every
two hours. It restarts only its own child; no external process manager is
required inside the supervisor.

## Health checks

```bash
cd /ABS/PATH/langhuan-kb
KB_ROOT="$HOME/knowledge" \
KB_SOURCE="$HOME/knowledge-source" \
.venv/bin/python src/kb_service/kb_access_check.py --json
```

Expected checks include FTS document count, manifest paths under `KB_ROOT`,
zvec coverage when available, and configured probes.

```bash
KB_ROOT="$HOME/knowledge" .venv/bin/python \
  src/kb_service/zvec_supervisor.py --check
```

## Backup and rollback

- Back up `KB_ROOT` as a data directory; never commit it.
- Stop the writer before a cold copy if you need a consistent snapshot.
- A previous data root can be used as a rollback copy by pointing `KB_ROOT`
  back to it and restarting the MCP client.
- Schema migration notes are in `docs/MIGRATION.md`.

## Failure recovery

If `kb_search` or `kb_fetch` returns `KB_UNAVAILABLE`, check:

1. `KB_ROOT` exists and is writable by the writer;
2. `.sync.lock` is not stale and no sync is running;
3. `.sync_state.json` and `fts_index.db` belong to the same generation;
4. for PDF/DOCX fetching, `pypdf` and `python-docx` are installed in the
   interpreter, or `KB_PARSER_PYTHON` points to one that has them.

`build_fts_index.py --bootstrap` can rebuild a missing FTS generation from raw
files and `.sync_state.json` after a restore; it does not scan `KB_SOURCE`.
