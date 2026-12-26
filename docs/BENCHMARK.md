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

Reference run on the maintainer machine (2026-12-26, Apple Silicon, local
Python 3.11 venv):

```text
docs=1000  init_ms=1115.86
search_exact_ms: p50=2462.39  p95=2518.75
fetch_line_ms:   p50=47.51   p95=49.53
```

This is a regression reference, not a claim about arbitrary corpora or
machines. Re-run the script when changing indexing or query code.

A 10,000-document run on the same machine (one round, `--timeout 30`) produced:

```text
init_ms=11198.73
search_exact_ms: timeouts=1 (no result within 30 s)
fetch_line_ms: p50=127.87
```

The current implementation is therefore not yet at the suggested 10k search
target; this is recorded as an observation-period issue rather than hidden by
a benchmark timeout.
