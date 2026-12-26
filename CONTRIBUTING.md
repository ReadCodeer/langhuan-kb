# Contributing

Thanks for considering a contribution.

## Development setup

```bash
uv venv --python 3.11 .venv
uv pip install --python .venv/bin/python -r requirements.lock
```

Run the hermetic test suite:

```bash
env -u KB_ROOT -u HERMES_KB_ROOT \
  PYTHONPATH=src/kb_service \
  .venv/bin/python -m unittest discover -s tests
```

## Scope and boundaries

- Keep code, tests, docs, and synthetic fixtures in this repository.
- Never commit business documents, PDFs/DOCX, `raw_*`, databases, indexes,
  `.env`, credentials, or real source/knowledge paths.
- `sync.py` is the single writer; read paths and MCP tools must stay read-only.
- Add tests for behavior changes, especially path validation, visibility,
  manifest/fetch verification, and locator handling.

## Pull requests

- Keep changes focused and explain the user-visible behavior.
- Include test output and any compatibility impact in the PR description.
- Do not weaken fail-closed checks or add hidden network writes.

By contributing, you agree that your contributions are licensed under the
project's MIT license.
