# iCloud acceptance record

Date: 2026-12-26 (maintainer macOS environment)

This is a read-only acceptance pass against the maintainer's local iCloud
source and data root. It is not a general performance claim and does not
include private paths or document content.

## Environment

- macOS + iCloud Drive local directory
- `KB_ROOT`: local data root (not in repository)
- Optional `zvec-grep` indexes present
- Public code version: v0.2.x before v0.3.0
- No sync rebuild, deletion, or source mutation was performed for this pass

## Results

```text
sync.py --check:
  new=0 modified=0 deleted=0
  scan_incomplete=false
  mass_missing=false
  wall time: 0.33 s

kb_access_check --json:
  ok=true
  FTS documents: 976
  zvec main: 816/816 (100%)
  zvec corpus: 209/209 (100%)
  wall time: 15.04 s

kb_search --mode exact --scope main --limit 5:
  three queries on live corpus: ~3.1 s each

kb_search --mode hybrid --scope main --limit 5:
  one query: 11.57 s (includes optional zvec query path)

kb_fetch text line range:
  locator_verified=true
  source_verified=true
  path_verified=true
```

## Interpretation

- Incremental source checking is fast at this corpus size.
- Exact Chinese search still scans files; measured latency is acceptable for
  personal scale but is not evidence for 10k+ documents.
- Hybrid latency includes the external zvec daemon/model path and varies by
  installation.
- This is a point-in-time local record; re-run the read-only checks after
  changing sync, query, or parser code.

## Follow-up

- Repeat with a synthetic 1k-document corpus using `scripts/bench_search.py`
  when changing query/index code.
- Build a real 100+ query evaluation set before making retrieval-quality
  claims.
- Keep `.icloud` placeholder and fail-closed delete behavior covered by tests.
