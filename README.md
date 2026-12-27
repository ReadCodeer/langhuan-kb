# langhuan-kb

**Langhuan / 琅嬛** — 本地优先、只读、可共享的知识服务（KB service）。

[English](README.en.md) | 中文

`langhuan-kb` keeps documents, indexes, and state outside the repository, exposes a small MCP surface (`kb_search` / `kb_fetch`), and uses one writer (`sync.py`) plus strictly read-only clients. It is designed for people who want a small, inspectable local knowledge service instead of a hosted RAG platform.

> 本仓库只包含代码、测试、运维脚本和文档；业务文档、PDF/Word、索引、凭据和真实路径永远不进入 Git。

**支持平台：macOS（围绕 iCloud 使用场景设计）。** Linux/Windows 的服务调度不在支持范围内。

## 为什么不是又一个 RAG？

很多 MCP/文件工具只返回相似片段。Langhuan 的重点是**可核验证据**：

- `sync.py` 是唯一写者，事务发布，读路径 fail-closed；
- `kb_fetch` 返回前校验 manifest、source hash、raw hash、indexed hash 和 locator；
- 支持行号、PDF 页码、DOCX 段落/表格/行、query、chunk 和内容哈希；
- 保持轻量：SQLite FTS5 + 可选 `zvec-grep`，不需要服务器、Docker、Redis 或云账号。

它是面向个人/小团队场景的专用工具，不是通用 RAG 平台或多用户服务。

## Features

- **Local first**: default data root `~/knowledge`, configurable with `KB_ROOT`.
- **Read-only MCP**: `kb_search` and `kb_fetch` over stdio; all clients share the same service.
- **Fail-closed reads**: visibility checks, tombstones, path validation, and locator/hash verification before returning content.
- **Single writer**: `sync.py` publishes raw copies, FTS index, and state as one transaction.
- **Retrieval**: SQLite FTS5 exact search plus optional `zvec-grep` semantic/hybrid search.
- **Locators**: line ranges, PDF pages, DOCX paragraphs/tables/rows, query matches, chunks, and expected content hashes.
- **Portable parsing**: `pypdf` and `python-docx`; no proprietary parser runtime required.
- **No hosted dependencies**: no database server, Redis, Docker, or cloud account required.

## Requirements

- Python **3.11+**
- Optional: `zvec-grep` (`zg`) for `semantic` / `hybrid` search. FTS exact search works without it.
  - macOS: `brew install zvec-grep`, or install the npm package `@zvec/zvec-grep`.
  - The `zg` binary defaults to `/opt/homebrew/bin/zg`; override with `KB_ZG_BINARY`.
  - First use may download the embedding model into `KB_MODEL_CACHE` (default `~/.zvec-grep/models`).
- Optional: `uv` for the reproducible local virtual environment.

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

The package exposes `langhuan-mcp`:

```bash
langhuan-mcp --help
```

Direct script execution from `src/kb_service/` remains supported.

## Quickstart

Run the synthetic demo (no private data required):

```bash
bash scripts/demo.sh
```

For a real source directory:

```bash
export KB_ROOT="$HOME/knowledge"
export KB_SOURCE="$HOME/knowledge-source"   # any local directory; iCloud/Dropbox paths also work

# first run: create a new KB_ROOT and build the initial generation
PYTHONPATH=src/kb_service .venv/bin/python src/kb_service/sync.py --init

# subsequent refresh
PYTHONPATH=src/kb_service .venv/bin/python src/kb_service/sync.py

# exact FTS search (works without zvec)
PYTHONPATH=src/kb_service .venv/bin/python src/kb_service/kb_search.py \
  --query "keyword" --mode exact --scope main --limit 5 --json

# hybrid/semantic search (requires zg)
PYTHONPATH=src/kb_service .venv/bin/python src/kb_service/kb_search.py \
  --query "keyword" --mode hybrid --scope main --limit 5 --json
```

If `zg` is not installed, use `--mode exact`; `hybrid` and `semantic` return an error rather than silently falling back. `kb_search.py` defaults to `hybrid` when `KB_ZG_BINARY` is executable and to `exact` otherwise. For an FTS-only installation set `KB_ZVEC_ENABLED=0` and use `kb_access_check.py --no-zvec`.

## MCP server

```bash
.venv/bin/python src/kb_service/kb_mcp.py \
  --kb-root "$HOME/knowledge" \
  --source-root "$HOME/knowledge-source"
```

`--kb-root` and `--source-root` default to `KB_ROOT` / `KB_SOURCE`, or
`~/knowledge` / `~/knowledge-source`. `--cli-dir` defaults to the installed
package directory, so the source checkout is not required after installation.

Client configuration examples for Claude Desktop, Codex, Cursor, and Hermes are in [`docs/MCP-CLIENTS.md`](docs/MCP-CLIENTS.md).

## Configuration

Environment variables are the runtime interface:

| Variable | Default | Purpose |
|---|---|---|
| `KB_ROOT` | `~/knowledge` | Data root: raw copies, FTS, zvec manifests, state |
| `KB_SOURCE` | `~/knowledge-source` | Read-only source directory scanned by `sync.py` |
| `KB_ZG_BINARY` | `/opt/homebrew/bin/zg` | Optional `zvec-grep` binary |
| `KB_ZVEC_ENABLED` | `auto` | `0` disables zvec maintenance/checks; `1` requires it |
| `KB_ZVEC_EMBEDDING` | `local/qwen3-embedding-0.6b` | Embedding model passed to `zg index` |
| `KB_ZVEC_EMBEDDING_CONCURRENCY` | `1` | Embedding concurrency passed to `zg index` |
| `KB_ZVEC_DAEMON_LOG` | `~/.zvec-grep/daemon/logs/server.log` | Optional daemon log rotation path |
| `KB_ZVEC_LOG_DIR` | `/tmp` | Directory for `zg index` run logs |
| `KB_MODEL_CACHE` | `~/.zvec-grep/models` | Embedding model cache |
| `KB_PARSER_PYTHON` | current interpreter | Optional parser fallback interpreter if `pypdf`/`python-docx` are missing |
| `KB_POISON_HEARTBEAT` | `$KB_ROOT/logs/kb_poison_last.txt` | Poison-scan heartbeat |
| `HERMES_KB_ROOT` / `HERMES_KB_SOURCE` | — | Legacy migration fallback; prefer `KB_*` names |

Data-side policy files (not shipped in this repo):

- `$KB_ROOT/.zvec_policy.json` — installation-specific zvec exclusions
- `$KB_ROOT/.kb_access_probes.json` — health-check probes
- `$KB_ROOT/.source_policy.json` — optional `exclude_dirs` for source scanning
- `$KB_ROOT/.classification.json` — optional `dirs` list for pre-classified directories

Supported source extensions are `.txt`, `.sql`, `.csv`, `.xml`, `.md`, `.pdf`,
and `.docx`. Unloaded iCloud placeholders (`.icloud`) are reported as
`SOURCE_FILE_NOT_DOWNLOADED`; a scan containing them is incomplete and cannot
trigger deletion.

## Repository layout

```text
src/kb_service/   service modules and read-only CLI tools
scripts/          demo, nightly wrapper, launchd plist examples
tests/            hermetic synthetic tests
docs/             architecture, migration notes, MCP client examples
.github/workflows CI (Python 3.11/3.12)
```

## Operations

- `scripts/kb_nightly.sh` runs `sync.py` followed by maintenance.
- `scripts/ai.langhuan.kb.plist.example` and `scripts/ai.langhuan.kb.zvec.plist.example` are optional macOS LaunchAgent examples.
- `scripts/install-service.sh` installs the nightly service and, when available, the optional zvec supervisor as macOS LaunchAgents.
- `scripts/uninstall-service.sh` removes only the service registration, not data.
- The installer uses `launchctl` and must be run from a normal Terminal.
- `src/kb_service/zvec_supervisor.py` owns the optional `zg server run` child and probes `/healthz` plus MCP.
- `docs/OPERATIONS.md` covers scheduling, health checks, recovery, and backup boundaries.
- `docs/UNINSTALL.md` covers package, MCP client, LaunchAgent, and data cleanup.
- `docs/ICLOUD-QUICKSTART.md` is the iCloud-first walkthrough.
- `docs/RECALL.md` explains search modes, result ranking, locators, and evaluation.
- `docs/USE-CASES.md` covers content recall, evidence Q&A, sharing, and non-goals.
- `docs/FAQ.md` answers privacy, iCloud, zvec, and verification questions.
- `docs/BENCHMARK.md` describes the local synthetic retrieval baseline.
- `docs/V1-READINESS.md` records the observation-period gates and metrics.
- `docs/EVALUATION.md` defines the real retrieval evaluation protocol.
- `docs/FAULT-INJECTION-MATRIX.md` tracks concurrency, crash, corruption, iCloud, and restore tests.
- `docs/DIAGNOSTICS.md` explains diagnostic redaction before sharing logs.
- `docs/ICLOUD-ACCEPTANCE.md` records the read-only iCloud acceptance baseline.
- `docs/RELEASE-CHECKLIST.md` is the pre-release verification checklist.
- `docs/ARCHITECTURE.md` documents the data boundary and component map.

## Tests

```bash
env -u KB_ROOT -u HERMES_KB_ROOT \
  PYTHONPATH=src/kb_service \
  .venv/bin/python -m unittest discover -s tests
```

Optional retrieval evaluation uses the same `KB_ROOT`:

```bash
KB_ROOT="$HOME/knowledge" PYTHONPATH=src/kb_service \
  .venv/bin/python src/kb_service/kb_eval.py \
  --eval-file examples/mini_kb/eval_queries.json --mode exact --json
```

CI runs the same synthetic suite on Python 3.11 and 3.12, plus an install/entry-point smoke check.

## License

MIT. See [`LICENSE`](LICENSE).
