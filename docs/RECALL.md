# Content recall and evidence retrieval

`langhuan-kb` has two read-only retrieval primitives: `kb_search` and
`kb_fetch`. The first finds candidates; the second verifies and returns an
exact excerpt.

## `kb_search`

Supported modes:

| Mode | Backend | Use |
|---|---|---|
| `exact` | exact substring / FTS fallback | Chinese text, identifiers, known phrases |
| `semantic` | optional `zvec-grep` | meaning-based recall |
| `hybrid` | exact + semantic RRF | normal agent queries when zvec is installed |

Defaults:

- `hybrid` when `KB_ZG_BINARY` is executable;
- `exact` otherwise.

Scopes:

- `main`: work documents;
- `corpus`: `kb_corpus/`;
- `all`: both.

Optional filters: `domain` and `stability` match frontmatter metadata after scoring.
They are available in the CLI and the MCP `kb_search` schema.

`exact` returns `match_count`, `matched_terms`, and `total_terms` per result where
available, and ranks equal-type matches by higher match count before filename.
Chinese queries use exact substring semantics; ASCII queries try filename and
FTS5 first.

## `kb_fetch`

Every fetch requires one locator:

- `line_start` (optional `line_end`)
- `page` for PDF
- `paragraph`, `table` (optional `row`) for DOCX
- `query` or `anchor`
- `chunk`

Before returning content, the service checks:

1. path visibility and traversal safety;
2. manifest publication and source/raw/indexed hashes;
3. expected content hash if supplied;
4. locator verification.

This is intentionally stricter than fuzzy snippet retrieval: callers get a
verifiable excerpt, not an unverified completion.

## Recall evaluation

`kb_eval.py` computes hit@1/3/5 and MRR from a JSON list of:

```json
{"id": "example", "query": "关键词", "expect": ["filename.txt"]}
```

Use `--eval-file` to supply a data-side evaluation set. A synthetic example is
at `examples/mini_kb/eval_queries.json`.

## Operational boundaries

- No learned reranker is required.
- No query text is sent to a service by this repository.
- Semantic recall requires the separate optional `zvec-grep` binary and model.
- Recall quality depends on `KB_SOURCE` structure and `KB_SOURCE`-specific
  source policy; keep source naming stable.
