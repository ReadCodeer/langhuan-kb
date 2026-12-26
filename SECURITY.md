# Security policy

`langhuan-kb` is a local-first, read-only knowledge service. It is not designed
to be exposed to an untrusted network.

## Reporting a vulnerability

Please use GitHub's private vulnerability reporting for this repository rather
than opening a public issue. Include:

- affected version/commit;
- reproduction steps or a minimal fixture;
- impact assessment;
- whether the issue requires access to a local data root.

## Supported versions

Security fixes target the current `main` branch and the latest `0.1.x` release.

## Security model and boundaries

- MCP clients are read-only; only `sync.py` writes the data root.
- `kb_fetch` rejects traversal/hidden paths and verifies manifest, source hash,
  and locator before returning content.
- Do not expose an MCP server or data root to untrusted clients.
- Do not commit credentials, personal paths, business documents, or indexes.
- `zvec-grep` is an optional external binary; install it from its own trusted
  release channel and verify `KB_ZG_BINARY`.
