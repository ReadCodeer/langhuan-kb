# Changelog

All notable changes to this project are documented here.

## [0.5.11] - 2026-12-28

### Fixed

- Chunk zvec exclusion globs into bounded brace alternations so large
  denylist/tombstone sets stay within `zg`'s 128-entry and 1024-character
  limits, preventing semantic indexing from remaining stuck in `rebuilding`.
- Escape commas in literal exclusion paths for the installed `zg` glob engine.

### Added

- Make structured Markdown projections under `structured_text/` searchable and
  fetchable: publish them in the FTS/source manifest, return the projection
  path in search results with `source_path` preserved, and map visibility
  policy back to original assets.

## [0.5.10] - 2026-12-28

### Fixed

- Restore `kb_fetch` for classified-directory and `kb_corpus` documents by
  verifying direct published files against manifest source/indexed hashes.
- Keep the source/raw/indexed hash chain mandatory for `raw_text`, `raw_pdf`,
  and `raw_word` copies.

### Added

- Benchmark remediation with category-separated warm/cold search metrics,
  actual-backend recording, multi-format fetch coverage, nearest-rank
  percentiles, JSON schema assertions, and standalone statistics tests.
- Additional real-machine iCloud read-only acceptance records with explicit
  counter semantics.

## [0.5.9] - 2026-12-27

### Fixed

- Use maximum bipartite matching for multi-document expected results; duplicate
  expected identifiers are normalized and ordering cannot cause false misses.
- Add trigram/grep denylist differential test.

## [0.5.8] - 2026-12-27

### Fixed

- Invalidate the zvec state stamp before maintenance; semantic queries reject
  rebuilding, stale generation, stale policy version, and unavailable policy.
- Make classification-policy failures fail closed instead of widening exact
  search.
- Enforce one-to-one expected-document matching for multi-document eval and
  include multi-document completeness in `--strict`.
- Add regression tests for policy failure, zvec state failure, and eval
  matching.

## [0.5.7] - 2026-12-27

### Evaluation

- Add per-query `expected_count`, `matched_expected`, `all_expected`.
- Add aggregate `multi_doc_queries`, `multi_doc_all_expected`, and
  `multi_doc_all_expected_rate` to `kb_eval.py --json`.
- Document multi-document scoring in `docs/EVALUATION.md`.

## [0.5.6] - 2026-12-27

### Fixed

- Restrict exact grep to configured classification directories; do not search
  `logs/` or auxiliary directories.
- Match Chinese multi-term exact queries against filenames when the terms do
  not appear together in body text.

## [0.5.5] - 2026-12-27

### Performance

- Cache visibility snapshot per query process, eliminating repeated state and
  denylist reads during exact search.
- Add optional FTS5 trigram exact backend; default `auto` uses it when
  available and falls back to grep for short or multi-token queries.
- Preserve exact result metadata (`line`, `snippet`, `match_count`) for trigram
  hits.

## [0.5.4] - 2026-12-26

### Added

- Optional zvec generation stamp and fail-closed stale-state handling.
- Diagnostic redaction helper and sharing guidance.
- Regression tests for stale zvec state and redaction.

## [0.5.3] - 2026-12-26

### Tests

- Parameterized publish-crash recovery across `RAW_PUBLISHED`,
  `FTS_PUBLISHED`, and `STATE_COMMITTED`.
- Added end-to-end deletion confirmation and restore/fetch recovery.
- Allow an empty FTS generation when the final source document is deleted.

## [0.5.2] - 2026-12-26

### Tests

- Added publish-crash recovery test that kills after `FTS_PUBLISHED` and
  verifies rollback through `--recover-only`.
- Added concurrent MCP fetch during writer-lock fail-closed test.
- Added hybrid-without-zvec fail-closed test.

## [0.5.1] - 2026-12-26

### Tests

- Added fault-injection coverage for concurrent writers (`KB_BUSY`), corrupted
  FTS databases, and source/raw text tampering.
- Added `docs/FAULT-INJECTION-MATRIX.md` to track remaining crash/zvec/read
  concurrency and log-privacy checks.

## [0.5.0] - 2026-12-26

### Observation baseline

- Added `docs/V1-READINESS.md` and `docs/EVALUATION.md`.
- Benchmark now records search/fetch timeouts instead of aborting.
- Recorded 10,000-document exact-search timeout on the maintainer machine; no
  performance target is claimed until optimization is measured and justified.
- No new product features added; entering v0.5 observation period.

## [0.4.0] - 2026-12-26

### Added

- Use-case and FAQ documentation for external readers.
- GitHub bug report / feature request issue templates and pull request checklist.

## [0.3.0] - 2026-12-26

### Added

- `scripts/migrate-kb-root.py` for preview/apply migration of absolute paths in
  `fts_index.db`, with an automatic backup.
- Read-only iCloud acceptance record (`docs/ICLOUD-ACCEPTANCE.md`).
- Source-policy exclusion, missing-source, and `.icloud` placeholder regression
  coverage.

## [0.2.0] - 2026-12-26

### Added

- Exact search metadata filters (`domain`, `stability`) and match-count fields.
- Synthetic retrieval benchmark (`scripts/bench_search.py`) and benchmark note.
- Real filter/ranking regression tests for exact search.

### Measured baseline

On the maintainer machine, 1000 synthetic documents produced an exact-search
p50 around 2.46 seconds and line-fetch p50 around 47 ms; this is a local
baseline, not a general performance claim.

## [0.1.2] - 2026-12-26

### Fixed

- `kb_fetch` now verifies normal text/markdown against the same
  source/raw/indexed hash chain as PDF/DOCX. A changed source, changed raw
  copy, or stale generation now fails closed instead of returning unverified
  content.

### Tests

- Added tampered-raw-content coverage for text fetches.

## [0.1.1] - 2026-12-26

### Fixed

- Preserve lexical `KB_ROOT`/`KB_SOURCE` paths in `kb_mcp.py` so symlinked
  temporary or user paths do not cause `DOCUMENT_NOT_PUBLISHED` manifest misses.

### Tests and documentation

- MCP stdio integration now covers both `kb_search` and `kb_fetch`.
- Added `scripts/test-install-service.sh` and CI coverage for the macOS
  LaunchAgent installer.
- Added `docs/RELEASE-CHECKLIST.md`.

## [0.1.0] - 2026-12-26

### Added

- Local-first FTS5 knowledge service with single-writer `sync.py`.
- Read-only MCP server exposing `kb_search` and `kb_fetch`.
- Visibility, tombstone, manifest, hash, and locator verification on reads.
- PDF/DOCX evidence locators using `pypdf` and `python-docx`.
- Optional `zvec-grep` semantic/hybrid search and supervisor.
- FTS-only mode works without `zg`; maintenance, health checks, and default
  search mode adapt to the installed capabilities.
- `kb_eval.py` accepts `--eval-file`; a synthetic eval example is provided at
  `examples/mini_kb/eval_queries.json`.
- Hermetic synthetic test suite and GitHub Actions CI.
- Synthetic demo (`scripts/demo.sh`), MCP client examples, and operations docs.
- `langhuan-mcp` defaults `--cli-dir` to the installed package and `KB_ROOT`/`KB_SOURCE` to environment defaults; standard `pip` and `uv` install paths documented.
- `sync.py --init` creates a fresh `KB_ROOT` and initial FTS generation; source policy and `.icloud` placeholder guards make first-run sync safer on other machines.
- Optional data-root `.classification.json` replaces the bundled classification-directory list used by FTS and poison scans.
- Exact grep results include match counts/term coverage and rank equal-type matches by frequency; optional domain/stability filters added; recall and iCloud quickstart docs added.
- MCP stdio integration test covers initialize, list_tools, and kb_search; English operations/uninstall docs and shell syntax CI added.
- Uninstall guide covers package, MCP client, LaunchAgents, data, and optional zvec cleanup.
- Opt-in `scripts/install-service.sh` and `scripts/uninstall-service.sh` support macOS LaunchAgent scheduling.
- English README added for non-Chinese readers.
- MIT license.

### Migration notes

- `KB_ROOT` / `KB_SOURCE` are the canonical environment names.
- `HERMES_KB_ROOT` / `HERMES_KB_SOURCE` remain a temporary compatibility
  fallback for existing deployments.
- Data and indexes are never stored in this repository.
