# Diagnostics and redaction

Local diagnostic output can contain absolute paths, usernames, and source
directories. Do not paste raw diagnostics into a public issue.

Use the redactor when sharing logs or reports:

```bash
scripts/redact-diagnostics.py ~/knowledge/logs/launchd-kb.out.log
# or pipe:
cat /tmp/diagnostic.txt | scripts/redact-diagnostics.py
```

The script replaces `KB_ROOT`, `KB_SOURCE`, `$HOME`, and generic
`/Users/<name>` prefixes. It does not remove document text if a caller has
already printed it; keep document content out of diagnostics in the first
place.

Typical diagnostics that still contain local paths when used unredacted:

- `kb_access_check.py --json` (`roots`, `path` fields)
- `zvec_supervisor.log` (startup root path)
- `sync.py` errors involving local filesystem paths

Always include the release tag, commit, error code, and redacted output when
reporting an issue.
