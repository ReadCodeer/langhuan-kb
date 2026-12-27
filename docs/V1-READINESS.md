# v1.0 readiness

This document records observation-period gates for `langhuan-kb`. It is not a
promise of a release date. **v0.5.9 remains the current stability-observation
baseline; this work adds verification infrastructure and does not declare V1
ready.**

## Current status (v0.5.9)

| Gate | Current state | Evidence |
|---|---|---|
| Core sync, search, fetch, migration, recovery | Partial | 85 local tests pass on Python 3.11.17 and 3.12.15; GitHub Actions runs 52061925825, 52062199677, and 52062387968 each passed both Python 3.11/3.12 matrix jobs including benchmark smoke and JSON schema assertions; no multi-week external soak |
| Real external user validation | 0/3 | No non-author trial feedback recorded yet |
| Retrieval quality | Local baseline collected | 100 local queries: exact Hit@5=0.94/MRR=0.728; hybrid Hit@5=0.99/MRR=0.99; multi-doc special 3/3 with hybrid; local only, not published |
| Performance | Synthetic baseline measured; 10k not met for all shapes | 2026-12-27 exact benchmark: 1k warm P95 is 0.88 ms for trigram/special and 91.65-92.45 ms for grep fallback; 10k warm P95 is 4.28 ms for trigram and 4.48 ms for special, but 5,622.97-5,637.20 ms for short, multiword, and space-boundary grep fallback |
| Cold start (exploratory) and fetch | Synthetic baseline measured; cold start A02 partial | 1k/10k cold start has 5 exploratory samples per query category, so its P95 is not a stable distribution (10k spans 181.56 ms for trigram to 6,404.95 ms for grep fallback). Fetch covers MD/TXT/PDF, size buckets, ranges, and directories with 100 samples per cache state and scale; all succeeded with 0 timeouts. PDF has only 2 page locators (5 samples per page/cache state/scale), so PDF P95 is fixture observation rather than a general PDF fetch conclusion |
| Data safety and recovery | Partial | Hash checks, stale rejection, tombstones, `.icloud` placeholder tests; `docs/ICLOUD-ACCEPTANCE.md` now has source-verified counter definitions and observation template; no multi-week iCloud soak |
| Release documentation | Mostly complete | Install/upgrade/uninstall/migration/FAQ/use-case docs and release checklist; benchmark and iCloud records updated |

The local eval set is private and remains outside the public repository. The
hybrid result is a local baseline, not an external quality claim.

Release-tag note: the annotated `v0.5.9` tag points to commit `63428e4`.
The commits on `main` after that tag (including `d0ed04e`, `133933c`, and this
remediation's five commits) are not part of the tagged v0.5.9 release; the tag
was not moved.

Acceptance notes for this remediation round:

- **A02 is partial**: warm search has 100 valid samples per category, while
  cold search has only 5 exploratory samples per category. Cold-start P50/P95
  must not be used as a pass/fail performance claim until it is expanded to
  100 valid samples per category.
- **A04 is verified against source and tests**: `force_grep=True` selects the
  grep-family branch in `query._search()`, which tries `_trigram_search()`
  first under `KB_EXACT_BACKEND=auto`; the differential tests assert
  `trigram` for eligible queries and `grep` for short/whitespace queries.
- **A16 is verified by remote GitHub Actions**: runs `52061925825`
  (`1a24a26`), `52062199677` (`e862e14`), and `52062387968` (`09f1db6`) all
  passed both Python 3.11 and 3.12 jobs, including benchmark smoke, JSON schema
  assertions, the full test suite, shell checks, demo, MCP entry-point
  verification, and non-editable package installation. Local CI-equivalent
  runs remain recorded in `docs/BENCHMARK.md` and the final report.

## Performance evidence and validity

The authoritative synthetic benchmark report is `docs/BENCHMARK.md`; raw
artifacts from the 2026-12-27 run are `bench_1000_100_20261227.json` and
`bench_10000_100_20261227.json` (kept outside Git as generated artifacts).

Environment for those numbers: macOS 27.3.1 arm64, 24 GiB RAM, Python 3.11.17,
FTS5 with trigram available, `KB_EXACT_BACKEND=auto`, code commit
`3932768f1bb36da1b7776b58577dc4a43102ffcb`, seed `20261227`. CPU model was
`unavailable`; this was one synthetic local machine, not an iCloud or external
user result.

Key limitations:

- Synthetic corpus only; not a real personal knowledge base or iCloud source.
- Warm search measures the in-process exact retrieval core; cold start measures
  a fresh `kb_search` process end to end.
- Exact mode only; semantic/hybrid and Zvec were not exercised.
- `fresh_process_fetch` resets Python state but does not flush operating-system
  caches and must not be called true cold-disk fetch.
- Three grep-backed query shapes are slow at 10,000 documents under the current
  implementation. This is reported as observed behavior, not hidden by changing
  production retrieval logic.

## Observation metrics

Record per trial or per benchmark run:

- first-install success / failure point;
- first `sync.py --init` success / failure point;
- MCP `kb_search` and `kb_fetch` success rate;
- retrieval Hit@1 / Hit@3 / Hit@5 / MRR on a real query set;
- `kb_fetch` failure count and reason, separating normal `STALE_CONTENT`
  rejection from real system failure;
- search latency by query category, actual backend, cold-start vs warm phase,
  with P50/P95/max, successful sample count, failure count, timeout count, and
  timeout rate;
- fetch latency by file type, size bucket, read range, and fresh-process vs warm
  cache state, with the same failure/timeout accounting;
- sync duration, scan errors, pending/confirmed deletes, and recovery outcomes
  using the read-only template in `docs/ICLOUD-ACCEPTANCE.md`.

Do not collapse different query types into one total P95. Keep raw samples and
environment metadata so every report value can be traced back to a run.

## Suggested v1.0 gates

1. **Core stability**: no known high-priority bug in sync, search, fetch,
   migration, or recovery.
2. **External validation**: at least three non-author users complete an
   independent trial.
3. **Retrieval quality**: publish a representative real query set with
   Hit@5 and MRR.
4. **Performance**: publish measured 1k/10k results and the test environment
   per query category and backend. Current engineering goals are `1k exact P95
   < 1s` and `10k exact P95 < 2s`; the 10k goal is **not** currently met for
   grep-backed shapes.
5. **Data safety**: cover source mutation, index corruption, deletion,
   iCloud placeholders, and restore/recovery scenarios, including continuous
   macOS/iCloud observation.
6. **Release docs**: install, upgrade, rollback, backup, restore, and known
   limitations are documented.

## Stop rule

During v0.5–v0.9, do not add broad platform features. Fix observed failures,
improve documentation, and collect evidence. A feature request that expands the
surface beyond macOS/iCloud evidence retrieval needs a documented reason and a
separate decision. Passing CI or synthetic benchmarks alone is not sufficient
to declare V1 ready.
