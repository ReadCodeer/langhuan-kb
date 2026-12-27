# Retrieval benchmark

`scripts/bench_search.py` builds a synthetic local KB and measures:

- initial sync time
- `kb_search --mode exact` latency
- `kb_fetch` line range latency

This is a regression baseline, not a claim about any particular real corpus.

## Run

```bash
PYTHONPATH=src/kb_service \
.venv/bin/python scripts/bench_search.py --docs 1000 --rounds 10
```

## Reported fields

```text
docs          number of generated source documents
rounds        number of measured search/fetch calls
init_ms       first sync including FTS initialization
search_exact_ms  min / p50 / p95 / max
fetch_line_ms    min / p50 / p95 / max
```

The benchmark uses exact search because it is dependency-free; hybrid latency
depends on the optional `zvec-grep` model and machine configuration.

Reference run on the maintainer machine (2026-12-27, Apple Silicon,
Python 3.11.17, default `KB_EXACT_BACKEND=auto`, 100 rounds each):

```text
docs=1000  init_ms=1114.25
search_exact_ms: p50=75.18  p95=172.75  max=180.47
fetch_line_ms:   p50=48.95  p95=51.03

docs=10000 init_ms=11463.40
search_exact_ms: p50=163.27  p95=6036.02  max=6107.48
fetch_line_ms:   p50=125.86  p95=128.35
```

The benchmark now includes raw `search_exact_samples_ms` and
`fetch_line_samples_ms` plus environment metadata in its JSON output.

The 10k P95 is dominated by the short two-character query `计息`, which
cannot use trigram and falls back to grep; a single-token three-character
query (`纾困贷`) completed in 177 ms in the earlier one-round check. Thus the
10k target is met for trigram-eligible queries but **not** for all query
shapes. Do not use the 1k/10k P95 pair as evidence that all 10k queries are
under two seconds.

On old indexes without `documents_trigram`, `auto` falls back to grep; re-run
the script when changing indexing or query code.
