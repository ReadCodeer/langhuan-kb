# v1.0 readiness

This document records observation-period gates for `langhuan-kb`. It is not a
promise of a release date.

## Current status (v0.5.9)

| Gate | Current state | Evidence |
|---|---|---|
| Core sync, search, fetch, migration, recovery | Partial | 68 tests; clean-clone CI; fault matrix; no multi-week external soak |
| Real external user validation | 0/3 | No non-author trial feedback recorded yet |
| Retrieval quality | Local baseline collected | 100 local queries: exact Hit@5=0.94/MRR=0.728; hybrid Hit@5=0.99/MRR=0.99; multi-doc special 3/3 with hybrid; local only, not published |
| Performance | 1k target met; 10k mixed | 100-round 1k exact p95=172.75ms; 10k trigram-eligible p50=163.27ms but short-query fallback p95=6036.02ms; target not met across all query shapes |
| Data safety and recovery | Partial | Hash checks, stale rejection, tombstones, `.icloud` placeholder tests; no documented multi-week iCloud soak |
| Release documentation | Mostly complete | Install/upgrade/uninstall/migration/FAQ/use-case docs and release checklist |

The local eval set is private and remains under `~/knowledge/tests/`. The
hybrid result is a local baseline, not an external quality claim.

## Observation metrics

Record per trial or per run:

- first-install success / failure point;
- first `sync.py --init` success / failure point;
- MCP `kb_search` and `kb_fetch` success rate;
- retrieval Hit@1 / Hit@3 / Hit@5 / MRR on a real query set;
- `kb_fetch` failure count and reason, separating normal `STALE_CONTENT`
  rejection from real system failure;
- exact/hybrid search latency at 1k and 10k documents;
- sync duration, scan errors, pending/confirmed deletes, and recovery outcomes.

## Suggested v1.0 gates

1. **Core stability**: no known high-priority bug in sync, search, fetch,
   migration, or recovery.
2. **External validation**: at least three non-author users complete an
   independent trial.
3. **Retrieval quality**: publish a representative real query set with
   Hit@5 and MRR.
4. **Performance**: publish measured 1k/10k results and the test environment;
   performance targets are `1k exact p95 < 1s` and `10k exact p95 < 2s` as
   engineering goals, not current claims.
5. **Data safety**: cover source mutation, index corruption, deletion,
   iCloud placeholders, and restore/recovery scenarios.
6. **Release docs**: install, upgrade, rollback, backup, restore, and known
   limitations are documented.

## Stop rule

During v0.5–v0.9, do not add broad platform features. Fix observed failures,
improve documentation, and collect evidence. A feature request that expands the
surface beyond macOS/iCloud evidence retrieval needs a documented reason and a
separate decision.
