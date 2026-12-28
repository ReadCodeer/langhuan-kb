# iCloud acceptance and observation record

This file keeps the maintainer's historical read-only checks, the source-verified
meaning of sync counters, and a template for continuous observation. Private
paths and document content are intentionally omitted.

## Metric definitions (source verified)

The definitions below were checked against `sync.compare()` and `sync.scan()`
in `src/kb_service/sync.py`. Counters describe one scan against the current
local state; they are not all-time lifetime totals.

| Field | Source-verified meaning |
|---|---|
| `new` | Source files present in the current scan but absent from `state["files"]`. |
| `modified` | Existing scanned sources whose recorded hash/mtime differs, are marked `retry_pending`, or are explicitly selected for reconciliation. |
| `deleted` | Current missing source files whose tombstone is **not** `confirmed_delete` (so this includes `pending_delete` files). |
| `confirmed_missing` | Current missing files whose tombstone status is `confirmed_delete`; this is the confirmed subset of current missing files. |
| `pending_delete` | All stored tombstones currently in `pending_delete` status. |
| `confirmed_delete` | All stored tombstones currently in `confirmed_delete` status. A restored file changes to `restored` and is no longer counted here. |
| `scan_incomplete` | `bool(errors)` from the source scan, including unreadable sources, `.icloud` placeholders, unsafe symlinks, missing source root, or scan timeout. |
| `mass_missing` | `actionable_missing >= 10` and `actionable_missing * 5 >= len(files)`, where actionable missing excludes `confirmed_delete` tombstones. |

Deletion lifecycle:

1. A complete scan that does not trigger `mass_missing` turns a newly missing
   file into `pending_delete` during a normal **write** sync.
2. A later normal write sync confirms it as `confirmed_delete` after the
   one-hour `DELETE_INTERVAL` window.
3. If the source appears again, the tombstone becomes `restored`.
4. `sync.py --check` is read-only: it does not write tombstones or advance
   `last_seen`. It returns exit code `2` when `scan_incomplete` or
   `mass_missing` is true, and `0` otherwise.

### Why `deleted=0`, `confirmed_missing=28`, `confirmed_delete=28` can coexist

In the 2026-12-27 record, the same 28 historical files were still absent and
already confirmed. `confirmed_missing=28` says those 28 current gaps are
already confirmed. `confirmed_delete=28` says there are 28 stored confirmed
tombstones. `deleted=0` says there are no **actionable** missing files left
because confirmed historical tombstones are deliberately excluded from that
counter and from the `mass_missing` guard.

A read-only state inspection at review time found 28 tombstones, all with
status `confirmed_delete`, and no live `.kb_transaction` journal. Thus no
publication transaction was pending and no `pending_delete` lifecycle record
was present. Repeating `--check` with unchanged source and state does not
rewrite or re-confirm those tombstones: it recomputes the same counts each
time. A restored source would stop being missing; on the next normal write
sync its tombstone would become `restored`.

## Maintainer read-only acceptance — 2026-12-27

Environment: macOS, maintainer local iCloud source, local `KB_ROOT`,
optional `zvec-grep` indexes present, code version v0.5.9. No sync rebuild,
deletion, source mutation, or iCloud file move was performed.

```text
sync.py --check:
  new=0 modified=0 deleted=0
  confirmed_missing=28 confirmed_delete=28
  scan_incomplete=false mass_missing=false
  wall time: 0.39 s

iCloud placeholders:
  .icloud count: 0

kb_access_check --json:
  ok=true
  FTS documents: 975
  zvec main: 816/816 (100%)
  zvec corpus: 209/209 (100%)
  zvec state status: ready

kb_search --mode exact --scope main --limit 5:
  three real queries: median 0.09 s (one fallback query 0.81 s)

kb_search --mode hybrid --scope main --limit 5:
  three real queries: median 1.52 s

kb_fetch --page 1:
  locator_verified=true
  source_verified=true
  path_verified=true
  verification=pdf_page
```

The recorded run had no new, modified, or actionable deleted sources, and
neither `scan_incomplete` nor `mass_missing` was set. That supports a
point-in-time read-only health check; it does not by itself prove recovery
from an interrupted sync or a real iCloud deletion race.

## Continuous observation template

Add one row per read-only check. Use local date/time, include the tested Git
commit and exit code, and never include private paths or document names.

| Date (local) | Tested commit | Command | Exit | new | modified | deleted | pending_delete | confirmed_missing | confirmed_delete | scan_incomplete | mass_missing | Result / notes |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---|---|---|
| 2026-12-27 | v0.5.9 | `sync.py --check` | 0 | 0 | 0 | 0 | 0 (state inspection) | 28 | 28 | false | false | Stable read-only check; 28 historical confirmed tombstones, no live transaction |
| 2026-12-27 13:23 CST | `8b8e08c4` | `sync.py --check` | 0 | 0 | 0 | 0 | 0 | 28 | 28 | false | false | 0.401s; `.icloud` placeholders=0; no live `.kb_transaction`; matching historical confirmed count |
|  |  | `sync.py --check` |  |  |  |  |  |  |  |  |  |  |

The `Tested commit` column is the workspace code version present when the
read-only check ran. The 2026-12-27 13:23 CST check ran on `8b8e08c4`; the
result was subsequently recorded in commit `31bf7a01`. `sync.py` did not change
between those two commits (or from the tagged v0.5.9 code).

Observation rules:

- Run only read-only checks unless a separately approved recovery action is
  required; do not delete, move, or rebuild the real knowledge base as part of
  this template.
- Record the check time, Git commit, exit code, counters, and any anomaly or
  recovery action.
- Treat `scan_incomplete=true`, `mass_missing=true`, or a non-zero exit as an
  investigation item before interpreting deletion counters.
- Do not paste raw paths, document content, or unsanitized diagnostics into
  this public document.

## What is verified and what remains unverified

**Verified so far**

- Source-verified counter semantics in `sync.compare()` / `sync.scan()`.
- One maintainer macOS/iCloud point-in-time read-only acceptance pass
  (2026-12-27) with no placeholders, no scan errors, and no mass-missing
  signal.
- A second live read-only `sync.py --check` at 2026-12-27 13:23 CST: exit 0,
  `new=0 modified=0 deleted=0 pending_delete=0 confirmed_missing=28
  confirmed_delete=28 scan_incomplete=false mass_missing=false`, 0 `.icloud`
  placeholders, and no live `.kb_transaction` journal.
- Automated synthetic tests for pending/confirmed/restored deletion lifecycle,
  `.icloud` placeholders blocking deletion, and historical tombstones not
  triggering `mass_missing`.

**Not yet verified**

- Continuous multi-week observation on macOS/iCloud.
- Recovery after a real interrupted sync or interrupted publication transaction.
- Recovery when many iCloud placeholders appear at once.
- Complete deletion lifecycle behavior in a real iCloud environment (synthetic
  tests cover the state machine, not iCloud itself).
- Long-term consistency across multiple devices and external user validation.

## Historical v0.2.x record — 2026-12-26

Date: 2026-12-26 (maintainer macOS environment)

This was a read-only acceptance pass against the maintainer's local iCloud
source and data root. It is not a general performance claim and does not
include private paths or document content.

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

Interpretation of that historical point-in-time pass: incremental checking was
fast at that corpus size, exact Chinese search scanned files, and hybrid
latency varied with the optional `zvec-grep` path. It was not evidence for
10k+ documents or full iCloud fault-recovery behavior.
