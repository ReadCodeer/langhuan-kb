# Retrieval evaluation protocol

The two-query synthetic example is a smoke test, not a quality benchmark.
For v1.0, build a real evaluation set from a representative corpus without
publishing private content.

## Eval file format

`kb_eval.py --eval-file` accepts a JSON list:

```json
[
  {
    "id": "q001",
    "query": "中文问题或精确标识符",
    "expect": ["expected-filename-or-path-fragment"]
  }
]
```

The `expect` strings are matched against returned filename and path. Use
stable, non-sensitive filename fragments.

## Minimum coverage for a real set

- 100+ queries if possible; at least 30 before claiming an early signal.
- Natural-language Chinese questions.
- Exact Chinese phrases and business terms.
- SQL table/column identifiers and product/document numbers.
- Multi-document and cross-reference questions.
- Conflict/version/date questions where `asof` or `stability` matters.
- Queries where the right answer is “not found” (abstain cases).

Current `kb_eval.py` reports a query as a hit when any `expect` fragment
matches a top-K result. It does not yet measure all expected documents for a
true multi-document question; treat `cross_doc` cases as an initial signal
until a multi-document metric is added. `abstain` cases are kept in a separate
local file and checked for `count=0`/`abstained=true`, not mixed into
Hit/MRR denominators.

Local observation set on 2026-12-27 (not committed):

```text
eval_queries_v2_20261227.json       100 queries
eval_special_cases_20261227.json     13 queries
eval_abstain_20261227.json            4 queries
```

The local set is intentionally kept under `~/knowledge/tests/`; only synthetic
examples belong in the public repository.

## Metrics to record

```text
Hit@1
Hit@3
Hit@5
MRR
mode (exact / semantic / hybrid)
scope (main / corpus / all)
corpus size and commit/tag
```

`kb_eval.py --json` also reports:

```text
multi_doc_queries
multi_doc_all_expected
multi_doc_all_expected_rate
```

A query counts as `multi_doc_all_expected` only when every `expect` fragment
appears in the returned top-K set and the matches use distinct result rows.
Matching is maximum bipartite matching, so expected ordering does not cause
false misses; duplicate expected identifiers are normalized before scoring.
Use `--topk 10` or higher for cross-document checks; Hit@K still credits any
one expected document.

Run exact first (dependency-free), then hybrid when zvec is available. Do not
mix synthetic and real-query results into one unlabeled chart.

## Example

```bash
KB_ROOT="$HOME/knowledge" PYTHONPATH=src/kb_service \
.venv/bin/python src/kb_service/kb_eval.py \
  --eval-file /path/to/real_eval.json --mode exact --json
```

Keep private eval files in the data root or another private location; do not
commit them to the public repository.
