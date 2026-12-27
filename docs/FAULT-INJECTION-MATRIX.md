# Fault-injection matrix

This is the v0.5 observation matrix for the three core architecture promises:
single writer, read-only access, and verifiable evidence.

| ID | Fault | Expected behavior | Current coverage |
|---|---|---|---|
| F1 | Two sync writers start concurrently | One succeeds; second gets `KB_BUSY`; no mixed publication | Automated: `tests/test_fault_injection.py::test_second_writer_receives_kb_busy` |
| F2 | Writer is killed during `RAW_PUBLISHED` / `FTS_PUBLISHED` / `STATE_COMMITTED` | Next run recovers journal to a complete old or new generation | Automated: `tests/test_publish_crash_recovery.py` loops all three phases |
| F3 | `fts_index.db` is truncated/corrupted | Access/fetch fail closed; no stale content returned | Automated: `test_corrupt_fts_database_is_rejected` |
| F4 | FTS succeeds but optional zvec is stale/missing | Exact search remains usable; hybrid reports missing/stale zvec, never silently returns stale semantic results | Automated: missing/rebuilding/stale/policy-version fail-closed; maintenance failure stamps and policy checks covered by `tests/test_zvec_policy_state.py` and `tests/test_zvec_semantic_state.py` |
| F5 | iCloud file is not downloaded (`.icloud` placeholder) | `SOURCE_FILE_NOT_DOWNLOADED`, scan incomplete, no tombstone/delete | Automated: `tests/test_sync_compare.py` |
| F6 | Source or raw copy changed after sync | `kb_fetch` returns `STALE_CONTENT` | Automated: source/raw tamper tests in `tests/test_kb_fetch_manifest.py` |
| F7 | Source deleted and later restored | `pending_delete` then `confirmed_delete`; restore updates tombstone | Automated end-to-end: `tests/test_deletion_recovery.py` |
| F8 | `kb_fetch` runs while sync publishes | Reader sees one generation only; no mixed old/new data | Automated: `test_fetch_during_writer_lock_fails_closed` |
| F9 | Logs/errors expose paths, filenames, or content | No private path/content in delivered report or public logs | Partial: local `zvec_supervisor.log` includes `KB_ROOT`; `kb_access_check --json` includes root/index paths; no document content observed. `scripts/redact-diagnostics.py` and `docs/DIAGNOSTICS.md` added; raw logs remain unredacted unless piped |

## Interpretation

- Passing unit tests does not prove crash safety or long-running reliability.
- F2, F4, F8, and F9 remain explicit observation-period work before v1.0.
- Do not add a new retrieval/format feature while these safety checks are open.
