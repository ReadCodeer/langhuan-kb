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

Reference run on the maintainer machine (2026-12-27, Apple Silicon, local
Python 3.11 venv, default `KB_EXACT_BACKEND=auto` with trigram index):

```text
docs=1000  init_ms=1240.96
search_exact_ms: p50=83.44  p95=199.47
fetch_line_ms:   p50=59.03  p95=70.65

docs=10000 init_ms=12502.16
search_exact_ms: p50=177.00  p95=177.00
fetch_line_ms:   p50=136.10  p95=136.10
```

The 1000/10000-document targets are met when the trigram index is available.
On old indexes without `documents_trigram`, `auto` falls back to grep; re-run
the script when changing indexing or query code.
