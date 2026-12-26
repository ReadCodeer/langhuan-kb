## Summary

## Tests

- [ ] `env -u KB_ROOT -u HERMES_KB_ROOT PYTHONPATH=src/kb_service .venv/bin/python -m unittest discover -s tests`
- [ ] `bash scripts/demo.sh >/dev/null`
- [ ] `bash -n scripts/*.sh src/kb_service/*.sh`
- [ ] `bash scripts/test-install-service.sh` (when installer changes)

## Boundaries

- [ ] No business documents, indexes, credentials, or real iCloud paths added
- [ ] No new required service/database/network dependency without discussion
- [ ] Public API / error behavior documented when changed
