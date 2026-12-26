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
