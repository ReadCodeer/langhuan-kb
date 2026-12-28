# Retrieval and fetch benchmark

`scripts/bench_search.py` builds a synthetic local knowledge base and measures
exact retrieval and evidence-fetch latency. It is a reproducible engineering
baseline for this machine and synthetic corpus; it is not a substitute for a
real iCloud soak or a general user performance claim.

## 1. Test environment

Recorded from the benchmark JSON (`environment` object) for both runs:

| Field | Value |
|---|---|
| Python | 3.11.17 |
| macOS | 27.3.1 (`macOS-27.3.1-arm64-arm-64bit`) |
| CPU architecture | arm64 |
| CPU model | unavailable (restricted `sysctl` in the benchmark environment) |
| Physical memory | 25,769,803,776 bytes (24 GiB) |
| FTS backend | `fts5` |
| Trigram state | `available` |
| Zvec state | `not_used` (exact-only benchmark) |
| Query backend policy | `auto` (`KB_EXACT_BACKEND=auto`) |
| Random seed | `20261227` |
| Code commit | `2ad488f6163e39e76edb29229aac19890f9cbf00` |
| 1,000-doc tested at | `2026-12-27T04:06:34.538+00:00` |
| 10,000-doc tested at | `2026-12-27T04:07:20.480+00:00` |

The 1,000-document run took about 42 seconds wall time. The 10,000-document run
took about 30 minutes 53 seconds because three query categories execute the
grep fallback. No production retrieval code was changed to improve the result.

## 2. Dataset information

Both runs generate exactly the requested number of synthetic source documents.
Seven of those documents are fetch fixtures spanning Markdown, TXT, PDF,
small/medium/large sizes, and multiple directories. The remaining documents
are small Markdown records. Search terms are confined to a few synthetic
documents so grep fallback does not create large result lists.

| Field | 1,000 documents | 10,000 documents |
|---|---:|---:|
| Source documents | 1,000 | 10,000 |
| Indexed documents | 1,000 | 10,000 |
| Source total bytes | 299,456 | 929,456 |
| Indexed total bytes | 298,645 | 928,645 |
| Fetch fixture documents | 7 | 7 |
| Index generation | `gen-20261227-120635-0f25a4ff79124f7998802d7169c85984` | `gen-20261227-120725-92d48f95cc0b49f6a418d6f0de1ea34d` |

Fetch fixture sizes are recorded from the generated files: MD small=1,315 B,
MD medium=17,642 B, MD large=111,642 B; TXT small=882 B, TXT medium=13,680 B,
TXT large=83,460 B; PDF=938 B (two text pages). Exact bytes and totals are in
the raw JSON `dataset.fetch_fixtures` array.

## Query execution method

- **Warm search (`warm_search_latency_ms`)** runs in one Python worker after a
  single warm-up pass over all query variants. It calls the actual exact
  retrieval core `query._search(..., force_grep=True)`, which is the path used
  by `kb_search --mode exact` via `query.py --grep`, without spawning a new
  Python process per sample. The query limit is 20, matching `kb_search`'s
  inner exact limit for `--limit 5`.
- **Cold start (`cold_start_end_to_end_ms`)** launches a fresh
  `kb_search.py --mode exact` process for each sample and includes interpreter
  startup, module imports, SQLite access, index reads, and query execution.
  The opt-in `--diagnostics` flag records the actual exact backend without
  adding fields to the default MCP/MCP-facing JSON payload.
- **Actual backend** is taken directly from `_search()` for warm samples and
  from `kb_search --diagnostics` (`diagnostics.exact_backend`) for cold
  samples. `fallback_used=true` means the actual backend was `grep` while
  `KB_EXACT_BACKEND` was not explicitly set to `grep`. The benchmark does not
  infer the backend from query length.

  **Why `force_grep=True` still records `actual_backend=trigram`:** the
  parameter name is historical and does not mean "unconditionally run grep".
  Verified from the source call chain: `kb_search._exact()` invokes
  `query.py --grep`; `query.py:main` maps `--grep` to `force_grep=True`;
  `query.py:_search()` treats `force_grep or _has_chinese(query)` as the
  grep-family branch, and within that branch it tries `_trigram_search()`
  first when `KB_EXACT_BACKEND` is `auto` or `trigram`. It returns
  `mode="trigram"` when `_trigram_search()` returns a result list (even an
  empty list), and calls `_grep_search()` only when trigram is unavailable or
  the query is ineligible. Thus this is the actual `kb_search --mode exact`
  path, and the `trigram` samples are not a mislabeled grep run. The
  differential tests assert `search_forced_mode=="trigram"` for eligible
  queries and `"grep"` for short/whitespace queries.
- Queries are grouped into five categories: `trigram_eligible`,
  `short_fallback`, `chinese_multiword`, `special_chars`, and `case_boundary`.
  Each category has multiple query variants. Category order is shuffled in
  deterministic batches using the recorded seed, query variants rotate within a
  category, and raw sample order is preserved.
- A failed or timed-out warm/cold attempt remains in the raw samples and counts
  toward attempts. Additional attempts are made until the target number of
  successful samples is reached or the configured attempt cap is reached. With
  `--rounds 100`, the default warm cap is 200 attempts per category; with
  `--cold-rounds 5`, the default cold cap is 10 attempts per category.

### Statistics

- Percentiles use nearest-rank: `rank = ceil(p * n)` and
  `P = sorted_samples[rank - 1]` for p=0.50 or p=0.95.
- P50, P95, and max are computed over successful samples only. No successful
  sample produces `null`, never 0.
- Total, success, failure, timeout counts and rates retain all attempts.
- Raw samples store `latency_ns` as an integer and `latency_ms` as an unrounded
  float. Formatting to two decimal places happens only in reports like this
  one.
- Successful query categories are summarized independently. There is no mixed
  single-P95 value across categories.

## Command used

```bash
python scripts/bench_search.py \
  --docs 1000 --rounds 100 --cold-rounds 5 --fetch-rounds 5 \
  --timeout 120 --mode all --seed 20261227 \
  --output /path/to/bench_1000_100_20261227.json

python scripts/bench_search.py \
  --docs 10000 --rounds 100 --cold-rounds 5 --fetch-rounds 5 \
  --timeout 120 --mode all --seed 20261227 \
  --output /path/to/bench_10000_100_20261227.json
```

`--mode all` runs search and fetch. `--mode search` (or the compatibility alias
`--mode exact`) runs search only; `--mode fetch` runs fetch only. The old
`--docs`, `--rounds`, and `--timeout` options remain accepted. Schema version 2
replaces the old mixed `search_exact_ms` summary with category-separated
results; use the new `search` and `fetch` sections.

## 3. Search cold start results

Cold start launches a fresh `kb_search` process for every sample. Five samples
per category were recorded. These are **exploratory** cold-start observations
(A02 is partial for cold start), not a stable P95 estimate and not a
performance-pass/fail basis. A full A02 cold-start claim would require at
least 100 valid samples per category; the implementation supports that via
`--cold-rounds 100` if the additional runtime is acceptable.

| Scale | Category | Valid | Failures | Timeouts | Timeout rate | P50 ms | P95 ms | Max ms |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| 1,000 | trigram_eligible | 5 | 0 | 0 | 0.00% | 83.55 | 85.81 | 85.81 |
| 1,000 | short_fallback | 5 | 0 | 0 | 0.00% | 166.31 | 173.54 | 173.54 |
| 1,000 | chinese_multiword | 5 | 0 | 0 | 0.00% | 172.34 | 175.76 | 175.76 |
| 1,000 | special_chars | 5 | 0 | 0 | 0.00% | 81.58 | 85.03 | 85.03 |
| 1,000 | case_boundary | 5 | 0 | 0 | 0.00% | 176.60 | 182.11 | 182.11 |
| 10,000 | trigram_eligible | 5 | 0 | 0 | 0.00% | 166.63 | 181.56 | 181.56 |
| 10,000 | short_fallback | 5 | 0 | 0 | 0.00% | 5,834.91 | 6,209.71 | 6,209.71 |
| 10,000 | chinese_multiword | 5 | 0 | 0 | 0.00% | 6,017.18 | 6,131.70 | 6,131.70 |
| 10,000 | special_chars | 5 | 0 | 0 | 0.00% | 166.48 | 169.25 | 169.25 |
| 10,000 | case_boundary | 5 | 0 | 0 | 0.00% | 5,735.09 | 6,404.95 | 6,404.95 |

## 4. Search warm results

Each warm category has 100 successful samples per scale. All queries were
measured in the same worker process after warm-up; process startup is excluded.

| Scale | Category | Valid | Failures | Timeouts | Timeout rate | P50 ms | P95 ms | Max ms |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| 1,000 | trigram_eligible | 100 | 0 | 0 | 0.00% | 0.77 | 0.88 | 0.94 |
| 1,000 | short_fallback | 100 | 0 | 0 | 0.00% | 89.90 | 91.65 | 92.64 |
| 1,000 | chinese_multiword | 100 | 0 | 0 | 0.00% | 90.64 | 92.45 | 113.25 |
| 1,000 | special_chars | 100 | 0 | 0 | 0.00% | 0.76 | 0.88 | 0.95 |
| 1,000 | case_boundary | 100 | 0 | 0 | 0.00% | 90.83 | 92.18 | 97.50 |
| 10,000 | trigram_eligible | 100 | 0 | 0 | 0.00% | 2.71 | 4.28 | 6.26 |
| 10,000 | short_fallback | 100 | 0 | 0 | 0.00% | 5,565.13 | 5,624.07 | 5,644.07 |
| 10,000 | chinese_multiword | 100 | 0 | 0 | 0.00% | 5,566.25 | 5,637.20 | 5,667.37 |
| 10,000 | special_chars | 100 | 0 | 0 | 0.00% | 2.80 | 4.48 | 6.34 |
| 10,000 | case_boundary | 100 | 0 | 0 | 0.00% | 5,570.56 | 5,622.97 | 5,666.29 |

## 5. Search backend distribution

Both scales have the same 100-sample warm distribution per category:

| Category | Actual backend | Fallback used | Warm samples | Cold samples (per scale) |
|---|---|---|---:|---:|
| trigram_eligible | trigram | false | 100 | 5 |
| short_fallback | grep | true | 100 | 5 |
| chinese_multiword | grep | true | 100 | 5 |
| special_chars | trigram | false | 100 | 5 |
| case_boundary | grep | true | 100 | 5 |

Important interpretation:

- `trigram_eligible` strings are Chinese, at least three characters, and use
  the trigram backend.
- 1-2 character Chinese queries and Chinese queries containing whitespace
  cannot use trigram and fall back to grep.
- `special_chars` queries (`A+B`, `C++`, `T+1`) are ASCII with exact three-byte
  substrings. Because `kb_search --mode exact` passes `--grep` to `query.py`,
  the actual path enters the trigram branch and the FTS5 trigram index answers
  them; this was verified, not assumed from query length.
- `case_boundary` queries contain spaces (`API Gateway`, `REST API`,
  `api gateway`), so the trigram path rejects them and grep handles them.
- If `KB_EXACT_BACKEND=grep` is set, grep is the explicitly selected policy;
  `fallback_used` is then false. Raw samples always retain the actual backend.

## 6. Trigram eligible query results

| Scale | Samples | Backend | P50 ms | P95 ms | Max ms | Failures | Timeouts | Timeout rate |
|---|---:|---|---:|---:|---:|---:|---:|---:|
| 1,000 | 100 | trigram | 0.77 | 0.88 | 0.94 | 0 | 0 | 0.00% |
| 10,000 | 100 | trigram | 2.71 | 4.28 | 6.26 | 0 | 0 | 0.00% |

## 7. Short fallback query results

| Scale | Samples | Backend | P50 ms | P95 ms | Max ms | Failures | Timeouts | Timeout rate |
|---|---:|---|---:|---:|---:|---:|---:|---:|
| 1,000 | 100 | grep | 89.90 | 91.65 | 92.64 | 0 | 0 | 0.00% |
| 10,000 | 100 | grep | 5,565.13 | 5,624.07 | 5,644.07 | 0 | 0 | 0.00% |

## 8. Chinese multiword query results

| Scale | Samples | Backend | P50 ms | P95 ms | Max ms | Failures | Timeouts | Timeout rate |
|---|---:|---|---:|---:|---:|---:|---:|---:|
| 1,000 | 100 | grep | 90.64 | 92.45 | 113.25 | 0 | 0 | 0.00% |
| 10,000 | 100 | grep | 5,566.25 | 5,637.20 | 5,667.37 | 0 | 0 | 0.00% |

## 9. Special character query results

| Scale | Samples | Backend | P50 ms | P95 ms | Max ms | Failures | Timeouts | Timeout rate |
|---|---:|---|---:|---:|---:|---:|---:|---:|
| 1,000 | 100 | trigram | 0.76 | 0.88 | 0.95 | 0 | 0 | 0.00% |
| 10,000 | 100 | trigram | 2.80 | 4.48 | 6.34 | 0 | 0 | 0.00% |

## 10. Case boundary query results

| Scale | Samples | Backend | P50 ms | P95 ms | Max ms | Failures | Timeouts | Timeout rate |
|---|---:|---|---:|---:|---:|---:|---:|---:|
| 1,000 | 100 | grep | 90.83 | 92.18 | 97.50 | 0 | 0 | 0.00% |
| 10,000 | 100 | grep | 5,570.56 | 5,622.97 | 5,666.29 | 0 | 0 | 0.00% |

## 11. Fetch results

Fetch uses 20 locators over seven different synthetic documents: head, middle,
and tail ranges for six Markdown/TXT documents plus pages 1 and 2 of the PDF.
With `--fetch-rounds 5`, each cache state has 100 samples per scale.

- `fresh_process_fetch`: each sample launches a fresh `kb_fetch.py` process.
  This resets Python/module state but **does not flush the operating-system
  file cache**, so it is not a true disk-cold measurement.
- `warm_fetch`: one persistent Python worker pre-warms every locator once, then
  reads the shuffled locators repeatedly. Operating-system cache may also be
  warm; the name describes the measured workload, not an assertion that every
  cache layer was controlled.

### Overall fetch metrics

Every fetch sample verified path, content, locator, and source hashes.

Sample-size caveat: Markdown and TXT each have 45 samples per cache state per
scale, while PDF has only 2 page locators (10 samples per cache state per
scale, 5 per page). PDF P95 values are useful for observing this fixture and
should not be generalized into a PDF-wide performance claim.

| Scale | Cache state | Samples | Success | Failure | Timeout | Timeout rate | P50 ms | P95 ms | Max ms |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|
| 1,000 | fresh_process_fetch | 100 | 100 | 0 | 0 | 0.00% | 57.05 | 93.99 | 97.48 |
| 1,000 | warm_fetch | 100 | 100 | 0 | 0 | 0.00% | 19.47 | 21.02 | 22.44 |
| 10,000 | fresh_process_fetch | 100 | 100 | 0 | 0 | 0.00% | 141.82 | 239.69 | 262.43 |
| 10,000 | warm_fetch | 100 | 100 | 0 | 0 | 0.00% | 101.21 | 158.94 | 160.58 |

### 1,000-document fetch breakdown

| Grouping | Value | Fresh P50 ms | Fresh P95 ms | Fresh max ms | Warm P50 ms | Warm P95 ms | Warm max ms | Samples per state |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| File type | markdown | 57.06 | 58.91 | 59.69 | 19.54 | 21.03 | 22.44 | 45 |
| File type | txt | 56.48 | 58.79 | 59.17 | 19.69 | 20.96 | 21.19 | 45 |
| File type | pdf | 93.99 | 97.48 | 97.48 | 17.26 | 18.12 | 18.12 | 10 |
| Size bucket | small | 57.05 | 96.05 | 97.48 | 19.14 | 20.92 | 22.44 | 40 |
| Size bucket | medium | 56.88 | 58.91 | 59.40 | 19.76 | 20.96 | 21.06 | 30 |
| Size bucket | large | 57.02 | 59.07 | 59.69 | 19.72 | 21.19 | 21.47 | 30 |
| Read range | head | 57.05 | 58.78 | 58.79 | 19.63 | 20.70 | 22.44 | 30 |
| Read range | middle | 56.32 | 58.91 | 59.69 | 19.47 | 21.19 | 21.47 | 30 |
| Read range | tail | 56.19 | 59.17 | 59.40 | 19.66 | 20.96 | 21.03 | 30 |
| Read range | page_1 | 95.05 | 97.13 | 97.13 | 17.26 | 18.00 | 18.00 | 5 |
| Read range | page_2 | 93.99 | 97.48 | 97.48 | 17.66 | 18.12 | 18.12 | 5 |

### 10,000-document fetch breakdown

| Grouping | Value | Fresh P50 ms | Fresh P95 ms | Fresh max ms | Warm P50 ms | Warm P95 ms | Warm max ms | Samples per state |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| File type | markdown | 141.80 | 144.82 | 146.48 | 100.95 | 103.15 | 104.54 | 45 |
| File type | txt | 141.43 | 145.08 | 177.38 | 101.19 | 103.39 | 123.04 | 45 |
| File type | pdf | 239.69 | 262.43 | 262.43 | 158.94 | 160.58 | 160.58 | 10 |
| Size bucket | small | 141.82 | 241.36 | 262.43 | 101.74 | 159.94 | 160.58 | 40 |
| Size bucket | medium | 141.72 | 144.82 | 146.48 | 100.42 | 102.57 | 103.28 | 30 |
| Size bucket | large | 141.92 | 145.38 | 177.38 | 101.53 | 104.05 | 104.54 | 30 |
| Read range | head | 141.80 | 145.08 | 146.48 | 100.87 | 103.17 | 104.05 | 30 |
| Read range | middle | 141.07 | 145.38 | 177.38 | 100.95 | 103.28 | 104.54 | 30 |
| Read range | tail | 141.74 | 144.82 | 145.21 | 100.72 | 103.39 | 123.04 | 30 |
| Read range | page_1 | 240.25 | 241.93 | 241.93 | 157.98 | 159.63 | 159.63 | 5 |
| Read range | page_2 | 239.69 | 262.43 | 262.43 | 159.94 | 160.58 | 160.58 | 5 |

Both raw JSON files also include per-document fetch breakdowns. All raw fetch
samples retain `document_id`,
`file_type`, `size_bucket`, `size_bytes`, `read_range`, `locator_id`, and
`cache_state`, without source paths or snippet content.

## 12. Failure and timeout statistics

| Phase | Scale | Total | Success | Failure | Timeout | Success rate | Timeout rate |
|---|---:|---:|---:|---:|---:|---:|---:|
| Search cold start | 1,000 | 25 | 25 | 0 | 0 | 100.00% | 0.00% |
| Search warm | 1,000 | 500 | 500 | 0 | 0 | 100.00% | 0.00% |
| Fetch fresh_process | 1,000 | 100 | 100 | 0 | 0 | 100.00% | 0.00% |
| Fetch warm | 1,000 | 100 | 100 | 0 | 0 | 100.00% | 0.00% |
| Search cold start | 10,000 | 25 | 25 | 0 | 0 | 100.00% | 0.00% |
| Search warm | 10,000 | 500 | 500 | 0 | 0 | 100.00% | 0.00% |
| Fetch fresh_process | 10,000 | 100 | 100 | 0 | 0 | 100.00% | 0.00% |
| Fetch warm | 10,000 | 100 | 100 | 0 | 0 | 100.00% | 0.00% |

No retries were needed. Timeout and retry accounting is still covered by unit
tests: one test verifies timeout separation and rates, another verifies that a
query category that reaches its attempt cap reports `target_met=false` rather
than disappearing, and the timer test verifies interruption and cleanup.

## 13. Raw sample data

The delivered raw artifacts are:

- `bench_1000_100_20261227.json` — 567 KB
- `bench_10000_100_20261227.json` — 570 KB

Each file contains 25 cold-search samples, 500 warm-search samples, 100
fresh-process fetch samples, and 100 warm-fetch samples. They are kept outside
Git because they are generated test artifacts. Every search sample carries:

```text
sample_id, sequence, attempt_index, phase, query_id, query_category, query,
started_at, relative_start_ms, latency_ns, latency_ms, success, timeout, error,
actual_backend, fallback_used, requested_backend_policy, index_generation,
docs_count
```

Each fetch sample carries the cache state, document metadata, locator range,
file type, size bucket, byte size, latency, success/timeout/error, generation,
and document count. No snippet, file content, absolute path, home directory, or
temporary path is present in either artifact.

## 14. Limitations

- Results are from one Apple Silicon maintainer machine with a synthetic local
  corpus. They do **not** represent real iCloud latency, external users, or all
  real-world query distributions.
- The warm-search measurement covers the exact retrieval core in one process,
  not the `kb_search` process boundary, JSON serialization, or MCP transport.
  Cold search includes the fresh `kb_search` process end to end.
- The benchmark is exact-only. `semantic`/`hybrid` and Zvec are not exercised;
  Zvec is explicitly recorded as `not_used`.
- `fresh_process_fetch` resets Python state but cannot flush operating-system
  file caches. It must not be called true cold-disk fetch.
- Cold start has only five samples per category. It is not sufficient to claim
  a stable cold-start tail distribution.
- The 10,000-document grep fallback is an observed property of the current
  implementation on this machine: warm p95 is about 5.6 seconds for short,
  multiword, and space-boundary query shapes. The benchmark did not change
  production retrieval logic to make that number look better.
- `cpu_model` is `unavailable` because the benchmark environment could not read
  the macOS `sysctl` value; every required field is either recorded or marked
  unavailable.
- The synthetic corpus is small in bytes per document and therefore is an
  optimistic disk-size case; raw byte totals are reported so this is traceable.

## 15. Conclusions

1. At 1,000 documents, all five warm search categories have P95 below 1 second:
   trigram-backed queries are under 1 ms, while grep-backed queries are around
   92 ms. This is true only for the recorded environment and synthetic corpus.
2. At 10,000 documents, trigram-eligible and special-character queries remain
   fast (P95 4.28 ms and 4.48 ms), but short fallback, Chinese multiword, and
   case/space-boundary queries fall back to grep with P95 between 5.62 and
   5.64 seconds. A blanket claim that "10,000-document search meets a 2-second
   target" is false.
3. Cold start shows the same split: 10,000-document trigram cold starts are
   about 167-182 ms, while grep-fallback cold starts are about 5.7-6.4 seconds.
4. Fetch succeeds on all synthetic document types, size buckets, read ranges,
   and directories. At 10,000 documents, fresh-process fetch P95 is 239.69 ms
   and warm fetch P95 is 158.94 ms in this environment.
5. The evidence supports a repeatable, traceable benchmark baseline for this
   machine and corpus. It does not establish V1 readiness, real iCloud
   reliability, or external-user performance.
